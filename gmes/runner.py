"""Isolated two-stage JSONL adapter runner, streaming ingest, Track 2 active loop, and receipts."""

from __future__ import annotations

from collections import deque
import json
import math
import os
from pathlib import Path
import platform
import shlex
import sqlite3
import statistics
import subprocess
import threading
import time
from typing import Any

from . import DISPOSITIONS, EXTRACTOR_TIERS, PROTOCOL_VERSION, TRACKS, runner_sha256, sha256_bytes, sha256_json, stream_sha256, write_json
from .budget import (
    BudgetViolationError, DEFAULT_MAX_ACTIVE_BYTES, DEFAULT_MAX_BYTES, DEFAULT_MAX_TOOL_CALLS,
    DEFAULT_MAX_TURNS, DEFAULT_TRACK1A_K, ToolViolationError, pack_items, pack_track1a, raw_items_bytes,
)
from .readers import (
    TRACK2_PROMPT_VERSION, build_track2_prompt, call_reader_prompt, classify_reader_exc,
    make_reader_profile, mock_track2_turn, parse_track2_action, validate_backend,
)


def measure_calibration_anchor(docs: int = 120, repeats: int = 3) -> float:
    """Deterministic stdlib SQLite FTS5 BM25 micro-benchmark on the exact machine (ms)."""
    corpus = [f"doc {i} alpha{i % 17} beta{i % 11} memory benchmark calibration {i * 7}" for i in range(docs)]
    samples: list[float] = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(body)")
        conn.executemany("INSERT INTO t(body) VALUES (?)", ((c,) for c in corpus))
        for query in ("alpha3", "beta5", "calibration"):
            conn.execute("SELECT body FROM t WHERE t MATCH ? ORDER BY bm25(t) LIMIT 10", (query,)).fetchall()
        conn.close()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return round(statistics.median(samples), 3)


def _num(obj: dict[str, Any], key: str, default: float = 0.0) -> float:
    val = obj.get(key, default)
    if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or val < 0:
        raise BudgetViolationError(f"Invalid numeric field '{key}'")
    return float(val)


def _int(obj: dict[str, Any], key: str, default: int = 0) -> int:
    val = obj.get(key, default)
    if not isinstance(val, int) or isinstance(val, bool) or val < 0:
        raise BudgetViolationError(f"Invalid integer field '{key}'")
    return int(val)


def _split_cmd(adapter_cmd: str) -> list[str]:
    if os.name != "nt":
        return shlex.split(adapter_cmd, posix=True)
    return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"') else t for t in shlex.split(adapter_cmd, posix=False)]


def _rpc(proc: subprocess.Popen[str], payload: dict[str, Any], err_tail: deque[str]) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError(f"Adapter closed stdout: {''.join(err_tail)[-300:]}")
    data = json.loads(line)
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(f"Adapter error: {data}")
    return data


def _stage1_ingest(
    proc: subprocess.Popen[str], track: str, turns: list[dict[str, Any]], err_tail: deque[str], *, ingest_batch_size: int = 0
) -> dict[str, Any]:
    """Execute Stage 1 (single-shot or streaming batched ingest) with zero query/case_id visibility."""
    if not turns:
        raise BudgetViolationError("Envelope has zero turns")
    if ingest_batch_size <= 0:
        r1 = _rpc(proc, {"op": "ingest", "track": track, "turns": turns}, err_tail)
        ver = str(r1.get("version") or "").strip()
        if not ver:
            raise BudgetViolationError("Missing non-empty 'version' in ingest ack")
        return {
            "version": ver, "ingest_batches": 1, "ingest_ms": round(_num(r1, "ingest_ms"), 3),
            "ingest_llm_tokens": _int(r1, "ingest_llm_tokens"),
            "ingest_embedding_calls": _int(r1, "ingest_embedding_calls"), "ingest_usd": round(_num(r1, "ingest_usd"), 6),
        }
    total_ms = total_usd = 0.0
    total_tok = total_emb = batches = 0
    for idx in range(0, len(turns), ingest_batch_size):
        rb = _rpc(proc, {"op": "ingest_batch", "track": track, "batch_index": batches, "turns": turns[idx : idx + ingest_batch_size]}, err_tail)
        total_ms += _num(rb, "ingest_ms")
        total_tok += _int(rb, "ingest_llm_tokens")
        total_emb += _int(rb, "ingest_embedding_calls")
        total_usd += _num(rb, "ingest_usd")
        batches += 1
    rd = _rpc(proc, {"op": "ingest_done", "track": track, "total_batches": batches, "total_turns": len(turns)}, err_tail)
    ver = str(rd.get("version") or "").strip()
    if not ver:
        raise BudgetViolationError("Missing non-empty 'version' in ingest_done ack")
    return {
        "version": ver, "ingest_batches": batches, "ingest_ms": round(total_ms + _num(rd, "ingest_ms"), 3),
        "ingest_llm_tokens": total_tok + _int(rd, "ingest_llm_tokens"),
        "ingest_embedding_calls": total_emb + _int(rd, "ingest_embedding_calls"),
        "ingest_usd": round(total_usd + _num(rd, "ingest_usd"), 6),
    }


def _validate_tools(tools: Any) -> tuple[list[dict[str, Any]], set[str]]:
    if not isinstance(tools, list) or not tools:
        raise ToolViolationError("Track 2 adapter must declare at least one read-only tool")
    if len(tools) > 16 or len(json.dumps(tools, ensure_ascii=False).encode("utf-8")) > 4096:
        raise BudgetViolationError("Track 2 list_tools catalog exceeds 16 tools or 4,096 UTF-8 bytes")
    clean, names = [], set()
    for t in tools:
        if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"].strip() or t["name"] != t["name"].strip():
            raise ToolViolationError("Track 2 declared tools must be objects with clean non-empty string 'name'")
        if "read_only" in t and t["read_only"] is not True:
            raise ToolViolationError(f"Track 2 tool '{t['name']}' is not read-only")
        name = t["name"]
        if name in names:
            raise ToolViolationError(f"Duplicate Track 2 tool name '{name}'")
        names.add(name)
        clean.append(t)
    return clean, names


def _stage2_active(
    proc: subprocess.Popen[str], envelope: dict[str, Any], err_tail: deque[str], timed_out: threading.Event, *,
    max_turns: int, max_tool_calls: int, max_active_bytes: int,
    reader_profile: dict[str, Any] | None, agy_path: str, answer_out: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute Track 2 bounded active memory (interactive reader loop or deterministic probe)."""
    tools, allowed = _validate_tools(_rpc(proc, {"op": "list_tools"}, err_tail).get("tools"))
    trace, collected, obs_chunks = [], [], []
    total_ms = total_usd = r_usd = 0.0
    total_tok = cum_bytes = r_ptok = r_otok = r_turns = 0

    def _call_one(turn: int, tool: str, args: dict[str, Any]) -> list[dict[str, Any]]:
        nonlocal total_ms, total_tok, total_usd, cum_bytes
        if len(trace) >= max_tool_calls:
            raise ToolViolationError(f"Exceeded max_tool_calls={max_tool_calls}")
        res = _rpc(proc, {"op": "tool_call", "tool": tool, "arguments": args, "query_date": envelope["query_date"]}, err_tail)
        t_items = res.get("items", [])
        raw_len = raw_items_bytes(t_items)
        if cum_bytes + raw_len > max_active_bytes:
            raise BudgetViolationError(f"Track 2 cumulative raw bytes {cum_bytes + raw_len} > {max_active_bytes}")
        cum_bytes += raw_len
        tms, ttok, tusd = round(_num(res, "tool_ms"), 3), _int(res, "tool_llm_tokens"), round(_num(res, "tool_usd"), 6)
        total_ms += tms
        total_tok += ttok
        total_usd += tusd
        collected.extend(t_items)
        trace.append({"turn": turn, "tool": tool, "arguments": args, "bytes": raw_len, "tool_ms": tms, "tool_llm_tokens": ttok, "tool_usd": tusd})
        return t_items

    def _finish(status: str = "ok", error: str | None = None, answer: str | None = None, stop: str | None = None) -> dict[str, Any]:
        ctx, cbytes, trunc = pack_items(collected, max_bytes=max_active_bytes)
        out: dict[str, Any] = {
            "status": status, "error": error, "search_ms": round(total_ms, 3), "search_llm_tokens": total_tok,
            "search_usd": round(total_usd, 6), "items": collected, "context": ctx, "context_bytes": cbytes,
            "budget_truncated_bytes": trunc, "tool_calls": len(trace), "tool_trace": trace,
        }
        if reader_profile is not None:
            out.update(reader_turns=r_turns, reader_prompt_tokens=r_ptok, reader_output_tokens=r_otok, read_usd=round(r_usd, 6))
            if answer_out is not None:
                answer_out.update(answer=answer, stop_reason=stop)
        return out

    try:
        if reader_profile is None:
            primary = "search" if "search" in allowed else sorted(allowed)[0]
            toks = [w for w in envelope["question"].replace("?", " ").split() if len(w) > 3]
            queries = [envelope["question"], " ".join(toks[:3])] if len(toks) >= 3 else [envelope["question"]]
            for t_idx, q_str in enumerate(queries[: min(max_turns, max_tool_calls)], start=1):
                _call_one(t_idx, primary, {"query": q_str, "limit": 5})
            return _finish()

        backend = reader_profile["backend"]
        for turn in range(1, max_turns + 1):
            r_turns = turn
            obs_log = "\n".join(obs_chunks)
            prompt = build_track2_prompt(
                envelope, tools, obs_log, turn=turn, max_turns=max_turns,
                calls_used=len(trace), max_calls=max_tool_calls, bytes_used=cum_bytes, max_bytes=max_active_bytes,
            )
            res = mock_track2_turn(envelope, tools, obs_log, prompt, turn=turn, max_turns=max_turns) if backend == "mock" else call_reader_prompt(prompt, reader_profile, agy_path)
            r_ptok += res["prompt_tokens"]
            r_otok += res["output_tokens"]
            r_usd += res["read_usd"]
            if res["stop_reason"] == "length":
                return _finish("truncated_max_tokens", "Reader hit max_tokens during Track 2 loop", None, "length")
            act = parse_track2_action(res["answer"], allowed)
            if act["action"] == "answer":
                return _finish("ok", None, act["answer"], res["stop_reason"])
            if turn >= max_turns:
                raise ToolViolationError(f"Track 2 reader requested tool_call on final turn {turn}/{max_turns}")
            if len(trace) + len(act["calls"]) > max_tool_calls:
                raise ToolViolationError(f"Exceeded max_tool_calls={max_tool_calls}")
            for call in act["calls"]:
                t_items = _call_one(turn, call["tool"], call["arguments"])
                packed, _, _ = pack_items(t_items, max_bytes=max_active_bytes)
                obs_chunks.append(f"Turn {turn} {call['tool']}({json.dumps(call['arguments'], ensure_ascii=False)}):\n{packed or '(no matches)'}")
        raise ToolViolationError(f"Track 2 loop ended after {max_turns} turns without a final answer")
    except BudgetViolationError as exc:
        return _finish("budget_violation", str(exc)[:300])
    except Exception as exc:
        return _finish("timeout" if timed_out.is_set() else classify_reader_exc(exc), str(exc)[:300])


def run_adapter_case(
    cmd: list[str], envelope: dict[str, Any], *, track: str, timeout_s: float = 300.0,
    max_items: int = DEFAULT_TRACK1A_K, max_bytes: int = DEFAULT_MAX_BYTES,
    max_turns: int = DEFAULT_MAX_TURNS, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES, ingest_batch_size: int = 0,
    reader_profile: dict[str, Any] | None = None, agy_path: str = "", answer_out: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one isolated case with physical two-stage JSONL causal isolation."""
    if track not in TRACKS or min(max_items, max_bytes, max_turns, max_tool_calls, max_active_bytes) < 1 or ingest_batch_size < 0:
        raise ValueError("Invalid track, negative batch size, or non-positive budget ceiling")

    rec: dict[str, Any] = {
        "case_id": envelope["case_id"], "track": track, "status": "ok", "error": None, "version": "unknown",
        "ingest_ms": 0.0, "search_ms": 0.0, "ingest_llm_tokens": 0, "search_llm_tokens": 0,
        "ingest_embedding_calls": 0, "ingest_usd": 0.0, "search_usd": 0.0,
        "context": "", "context_bytes": 0, "budget_truncated_bytes": 0, "tool_calls": 0,
    }
    timed_out, err_tail = threading.Event(), deque(maxlen=64)
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )

    def _drain() -> None:
        if proc.stderr is not None:
            for line in proc.stderr:
                err_tail.append(line)

    def _kill() -> None:
        timed_out.set()
        try:
            proc.kill()
        except OSError:
            pass

    drainer = threading.Thread(target=_drain, daemon=True)
    drainer.start()
    timer = threading.Timer(timeout_s, _kill)
    timer.start()
    try:
        rec.update(_stage1_ingest(proc, track, envelope["turns"], err_tail, ingest_batch_size=ingest_batch_size))
        if track in ("1A", "1B"):
            r2 = _rpc(proc, {
                "op": "query", "question": envelope["question"], "query_date": envelope["query_date"],
                "query_date_raw": envelope.get("query_date_raw", ""), "max_items": max_items, "max_bytes": max_bytes,
            }, err_tail)
            rec.update(search_ms=round(_num(r2, "search_ms"), 3), search_llm_tokens=_int(r2, "search_llm_tokens"), search_usd=round(_num(r2, "search_usd"), 6))
            if track == "1A":
                ctx, cbytes, trunc = pack_track1a(envelope["turns"], r2.get("ranked_turn_ids"), max_items=max_items, max_bytes=max_bytes)
                rec["ranked_turn_ids"] = r2["ranked_turn_ids"]
            else:
                ctx, cbytes, trunc = pack_items(r2.get("items"), max_bytes=max_bytes)
                rec["items"] = r2["items"]
            rec.update(context=ctx, context_bytes=cbytes, budget_truncated_bytes=trunc)
        else:
            rec.update(_stage2_active(
                proc, envelope, err_tail, timed_out, max_turns=max_turns, max_tool_calls=max_tool_calls,
                max_active_bytes=max_active_bytes, reader_profile=reader_profile, agy_path=agy_path, answer_out=answer_out,
            ))

        if rec["status"] == "ok":
            try:
                assert proc.stdin is not None
                proc.stdin.write('{"op":"close"}\n')
                proc.stdin.flush()
                proc.stdin.close()
            except OSError:
                pass
            if (rc := proc.wait(timeout=5)) != 0:
                raise RuntimeError(f"Adapter exited with non-zero code {rc}")
    except BudgetViolationError as exc:
        rec.update(status="budget_violation", error=str(exc))
    except Exception as exc:
        st = "timeout" if timed_out.is_set() else classify_reader_exc(exc)
        rec.update(status=st, error=str(exc)[:300])
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        drainer.join(timeout=1.0)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
    return rec


def _adapter_digest(cmd: list[str]) -> str:
    for tok in (cmd[1:] if len(cmd) > 1 else cmd):
        if tok.startswith("-"):
            continue
        try:
            if Path(tok).is_file():
                return sha256_bytes(Path(tok).read_bytes())
        except OSError:
            continue
    return sha256_bytes(" ".join(cmd).encode("utf-8"))


def run_cohort(
    cohort_path: Path, adapter_cmd: str, out_dir: Path, *, track: str, system_name: str = "reference-system",
    extractor_tier: str = "zero_llm", ingest_llm: str = "none", embeddings: str = "none", reranker: str = "none",
    prior_exposure_declared: bool = False, cost_metered: bool = True, timeout_s: float = 300.0,
    max_items: int = DEFAULT_TRACK1A_K, max_bytes: int = DEFAULT_MAX_BYTES,
    max_turns: int = DEFAULT_MAX_TURNS, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_active_bytes: int | None = None, ingest_batch_size: int = 0,
    reader_backend: str | None = None, reader_model: str = "mock-grounded-v1",
    reader_provider: str | None = None, reader_max_tokens: int = 1024, reader_reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Run an adapter across all cohort envelopes (streaming line-by-line) and emit `outputs.jsonl` + `receipt.json`."""
    eff_active = max_active_bytes if max_active_bytes is not None else (max_bytes if track == "2" and max_bytes != DEFAULT_MAX_BYTES else DEFAULT_MAX_ACTIVE_BYTES)
    if extractor_tier not in EXTRACTOR_TIERS or min(max_items, max_bytes, max_turns, max_tool_calls, eff_active) < 1 or ingest_batch_size < 0:
        raise ValueError("Invalid extractor_tier, negative batch size, or non-positive ceiling")
    if reader_backend is not None and track != "2":
        raise ValueError("--reader-backend is only valid for Track 2 interactive runs; use 'gmes read' for Track 1A/1B")

    reader_profile, agy_path = None, ""
    if reader_backend is not None:
        agy_path = validate_backend(reader_backend)
        reader_profile = make_reader_profile(
            reader_backend, reader_model, max_tokens=reader_max_tokens, provider=reader_provider,
            reasoning_effort=reader_reasoning_effort, prompt_version=TRACK2_PROMPT_VERSION,
            track2_limits={"max_turns": max_turns, "max_tool_calls": max_tool_calls, "max_active_bytes": eff_active},
        )

    cmd = _split_cmd(adapter_cmd)
    cohort_sha, _ = stream_sha256(cohort_path)
    mpath = cohort_path.with_suffix(".manifest.json")
    manifest: dict[str, Any] = {}
    if mpath.is_file():
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("cohort_sha256") != cohort_sha:
            raise ValueError("cohort.jsonl SHA-256 mismatch with manifest.json")
        if manifest.get("manifest_sha256") != sha256_json({k: v for k, v in manifest.items() if k != "manifest_sha256"}):
            raise ValueError("manifest.json failed manifest_sha256 integrity check")

    cal_ms = measure_calibration_anchor()
    out_dir.mkdir(parents=True, exist_ok=True)
    versions, disp, answers = set(), {k: 0 for k in DISPOSITIONS}, []
    ing, srch, ctx_b, t_calls, r_turns = [], [], [], [], []
    ing_tok = srch_tok = r_ptok = r_otok = trunc_cases = n_cases = 0
    ingest_usd = read_usd = 0.0
    cohort_id = ""

    with cohort_path.open("r", encoding="utf-8") as in_fh, (out_dir / "outputs.jsonl").open("w", encoding="utf-8", newline="\n") as out_fh:
        for line in in_fh:
            if not line.strip():
                continue
            env = json.loads(line)
            cohort_id = cohort_id or env["cohort_id"]
            ans_box: dict[str, Any] = {}
            rec = run_adapter_case(
                cmd, env, track=track, timeout_s=timeout_s, max_items=max_items, max_bytes=max_bytes,
                max_turns=max_turns, max_tool_calls=max_tool_calls, max_active_bytes=eff_active,
                ingest_batch_size=ingest_batch_size, reader_profile=reader_profile, agy_path=agy_path,
                answer_out=ans_box if reader_profile is not None else None,
            )
            ans_text, stop_r = ans_box.get("answer"), ans_box.get("stop_reason")
            out_fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n_cases += 1
            if rec["status"] == "ok":
                versions.add(rec["version"])
            case_disp = "pending_grade" if rec["status"] == "ok" else rec["status"]
            disp[case_disp] += 1
            ing.append(rec["ingest_ms"])
            srch.append(rec["search_ms"])
            ctx_b.append(rec["context_bytes"])
            t_calls.append(rec["tool_calls"])
            if "reader_turns" in rec:
                r_turns.append(rec["reader_turns"])
            ing_tok += rec["ingest_llm_tokens"]
            srch_tok += rec["search_llm_tokens"]
            r_ptok += rec.get("reader_prompt_tokens", 0)
            r_otok += rec.get("reader_output_tokens", 0)
            ingest_usd += rec["ingest_usd"] + rec["search_usd"]
            read_usd += rec.get("read_usd", 0.0)
            trunc_cases += int(rec["budget_truncated_bytes"] > 0)
            if reader_profile is not None:
                answers.append({
                    "case_id": rec["case_id"], "answer": ans_text if rec["status"] == "ok" else None,
                    "stop_reason": stop_r if rec["status"] == "ok" else case_disp,
                    "prompt_tokens": rec.get("reader_prompt_tokens", 0), "output_tokens": rec.get("reader_output_tokens", 0),
                    "context_bytes": rec["context_bytes"], "read_usd": round(rec.get("read_usd", 0.0), 6), "disposition": case_disp,
                })

    if n_cases == 0:
        raise ValueError("Empty cohort")
    if len(versions) > 1:
        raise ValueError(f"Mixed adapter versions across cases: {sorted(versions)}")

    ingest_usd, read_usd = round(ingest_usd, 6), round(read_usd, 6)
    budget_obj: dict[str, Any] = {
        "max_bytes": eff_active if track == "2" else max_bytes,
        "mean_context_bytes": round(statistics.mean(ctx_b), 2),
        "truncated_cases": trunc_cases, "mean_tool_calls": round(statistics.mean(t_calls), 2),
        **({"mean_reader_turns": round(statistics.mean(r_turns), 2)} if r_turns else {}),
    }
    receipt = {
        "schema_version": "gmes.receipt.v1", "protocol_version": PROTOCOL_VERSION, "track": track,
        "cohort_id": cohort_id, "n_assigned": n_cases,
        "dataset_sha256": manifest.get("dataset_sha256", cohort_sha),
        "manifest_sha256": manifest.get("manifest_sha256", cohort_sha),
        "runner_sha256": runner_sha256(), "adapter_sha256": _adapter_digest(cmd),
        "reader_profile_sha256": sha256_json(reader_profile) if reader_profile is not None else None,
        "system": {
            "name": system_name, "version": next(iter(versions)) if versions else "unknown",
            "extractor_tier": extractor_tier, "ingest_llm": ingest_llm, "embeddings": embeddings,
            "reranker": reranker, "reproducible_command": adapter_cmd, "prior_exposure_declared": prior_exposure_declared,
        },
        "hardware": {"platform": platform.system(), "machine": platform.machine(), "python": platform.python_version(), "jobs": 1, "calibration_anchor_ms": cal_ms},
        "cost": {
            "ingest_usd": ingest_usd, "read_usd": read_usd, "total_usd": round(ingest_usd + read_usd, 6),
            "cost_metered": cost_metered, "ingest_llm_tokens": ing_tok, "search_llm_tokens": srch_tok,
            "reader_prompt_tokens": r_ptok, "reader_output_tokens": r_otok,
        },
        "latency": {
            "median_ingest_ms": round(statistics.median(ing), 3), "median_search_ms": round(statistics.median(srch), 3),
            "median_e2e_ms": round(statistics.median(a + b for a, b in zip(ing, srch)), 3),
        },
        "budget": budget_obj, "dispositions": disp,
    }
    if reader_profile is not None:
        write_json(out_dir / "reader_profile.json", reader_profile)
        write_json(out_dir / "answers.json", answers, ensure_ascii=False)
    write_json(out_dir / "receipt.json", receipt)
    return receipt
