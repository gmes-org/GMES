"""Isolated two-stage JSONL adapter runner, hardware calibration, and receipt builder."""
from __future__ import annotations
import json, math, os, platform, shlex, sqlite3, statistics, subprocess, threading, time
from pathlib import Path
from typing import Any
from . import DISPOSITIONS, EXTRACTOR_TIERS, PROTOCOL_VERSION, TRACKS, runner_sha256, sha256_bytes
from .budget import (
    BudgetViolationError, DEFAULT_MAX_ACTIVE_BYTES, DEFAULT_MAX_BYTES, DEFAULT_MAX_TOOL_CALLS,
    DEFAULT_MAX_TURNS, DEFAULT_TRACK1A_K, ToolViolationError, pack_items, pack_track1a,
)


def measure_calibration_anchor(docs: int = 120, repeats: int = 3) -> float:
    """Deterministic stdlib SQLite FTS5 micro-benchmark on the exact submission machine (ms)."""
    corpus = [f"doc {i} alpha{i % 17} beta{i % 11} memory benchmark calibration {i * 7}" for i in range(docs)]
    samples: list[float] = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(body)")
        conn.executemany("INSERT INTO t(body) VALUES (?)", ((c,) for c in corpus))
        for q in ("alpha3", "beta5", "calibration"):
            conn.execute("SELECT body FROM t WHERE t MATCH ? LIMIT 10", (q,)).fetchall()
        conn.close()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return round(statistics.median(samples), 3)


def _num(obj: dict[str, Any], key: str, default: float = 0.0) -> float:
    v = obj.get(key, default)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0:
        raise BudgetViolationError(f"Invalid numeric field '{key}'")
    return float(v)


def _int(obj: dict[str, Any], key: str, default: int = 0) -> int:
    v = obj.get(key, default)
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise BudgetViolationError(f"Invalid integer field '{key}'")
    return int(v)


def _rpc(proc: subprocess.Popen[str], payload: dict[str, Any]) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError(f"Adapter closed stdout: {(proc.stderr.read() if proc.stderr else '')[-300:]}")
    data = json.loads(line)
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(f"Adapter error: {data}")
    return data


def _active_queries(question: str) -> list[str]:
    toks = [w for w in question.replace("?", " ").split() if len(w) > 3]
    return [question, " ".join(toks[:3])] if len(toks) >= 3 else [question]


def run_adapter_case(
    cmd: list[str], envelope: dict[str, Any], *, track: str, timeout_s: float = 300.0,
    max_items: int = DEFAULT_TRACK1A_K, max_bytes: int = DEFAULT_MAX_BYTES,
    max_turns: int = DEFAULT_MAX_TURNS, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
) -> dict[str, Any]:
    """Execute one isolated case with physical two-stage JSONL causal isolation."""
    if track not in TRACKS:
        raise ValueError(f"Unsupported track: {track}")
    rec: dict[str, Any] = {
        "case_id": envelope["case_id"], "track": track, "status": "ok", "error": None, "version": "unknown",
        "ingest_ms": 0.0, "search_ms": 0.0, "ingest_llm_tokens": 0, "search_llm_tokens": 0,
        "ingest_embedding_calls": 0, "ingest_usd": 0.0, "search_usd": 0.0,
        "context": "", "context_bytes": 0, "budget_truncated_bytes": 0, "tool_calls": 0,
    }
    timed_out = threading.Event()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    timer = threading.Timer(timeout_s, lambda: (timed_out.set(), proc.kill()))
    timer.start()
    try:
        # Stage 1: ONLY turns and track; physically zero access to question, query_date, or case_id.
        r1 = _rpc(proc, {"op": "ingest", "track": track, "turns": envelope["turns"]})
        ver = str(r1.get("version") or "").strip()
        if not ver:
            raise BudgetViolationError("Missing non-empty 'version' in ingest ack")
        rec.update(version=ver, ingest_ms=round(_num(r1, "ingest_ms"), 3), ingest_llm_tokens=_int(r1, "ingest_llm_tokens"),
                   ingest_embedding_calls=_int(r1, "ingest_embedding_calls"), ingest_usd=round(_num(r1, "ingest_usd"), 6))
        if track in ("1A", "1B"):
            r2 = _rpc(proc, {"op": "query", "question": envelope["question"], "query_date": envelope["query_date"],
                             "query_date_raw": envelope.get("query_date_raw", ""), "max_items": max_items, "max_bytes": max_bytes})
            rec.update(search_ms=round(_num(r2, "search_ms"), 3), search_llm_tokens=_int(r2, "search_llm_tokens"),
                       search_usd=round(_num(r2, "search_usd"), 6))
            if track == "1A":
                ctx, cb, tr = pack_track1a(envelope["turns"], r2.get("ranked_turn_ids"), max_items=max_items, max_bytes=max_bytes)
                rec["ranked_turn_ids"] = r2["ranked_turn_ids"]
            else:
                ctx, cb, tr = pack_items(r2.get("items"), max_bytes=max_bytes)
                rec["items"] = r2["items"]
            rec.update(context=ctx, context_bytes=cb, budget_truncated_bytes=tr)
        else:
            tools = _rpc(proc, {"op": "list_tools"}).get("tools")
            if not isinstance(tools, list) or not tools:
                raise ToolViolationError("Track 2 adapter must declare at least one read-only tool")
            allowed = {str(t["name"]) for t in tools if isinstance(t, dict) and t.get("name")}
            if not allowed:
                raise ToolViolationError("Track 2 declared tools lack valid names")
            primary = "search" if "search" in allowed else sorted(allowed)[0]
            trace, collected, t_ms_sum, t_tok_sum, t_usd_sum, cum_b = [], [], 0.0, 0, 0.0, 0
            for t_idx, q_str in enumerate(_active_queries(envelope["question"])[:max_turns], start=1):
                if len(trace) >= max_tool_calls:
                    raise ToolViolationError(f"Exceeded max_tool_calls={max_tool_calls}")
                args = {"query": q_str, "limit": 5}
                res = _rpc(proc, {"op": "tool_call", "tool": primary, "arguments": args, "query_date": envelope["query_date"]})
                t_items = res.get("items", [])
                _, b_len, _ = pack_items(t_items, max_bytes=max_active_bytes + 1)
                if cum_b + b_len > max_active_bytes:
                    raise BudgetViolationError(f"Track 2 cumulative bytes {cum_b + b_len} > {max_active_bytes}")
                cum_b += b_len
                tms = round(_num(res, "tool_ms"), 3)
                t_ms_sum += tms
                t_tok_sum += _int(res, "tool_llm_tokens")
                t_usd_sum += _num(res, "tool_usd")
                collected.extend(t_items)
                trace.append({"turn": t_idx, "tool": primary, "arguments": args, "bytes": b_len, "tool_ms": tms})
            ctx, cb, tr = pack_items(collected, max_bytes=max_active_bytes)
            rec.update(search_ms=round(t_ms_sum, 3), search_llm_tokens=t_tok_sum, search_usd=round(t_usd_sum, 6),
                       items=collected, context=ctx, context_bytes=cb, budget_truncated_bytes=tr,
                       tool_calls=len(trace), tool_trace=trace)
        try:
            assert proc.stdin is not None
            proc.stdin.write('{"op":"close"}\n')
            proc.stdin.flush()
            proc.stdin.close()
        except OSError:
            pass
        proc.wait(timeout=5)
    except BudgetViolationError as exc:
        rec.update(status="budget_violation", error=str(exc))
    except ToolViolationError as exc:
        rec.update(status="tool_violation", error=str(exc))
    except Exception as exc:
        rec.update(status="timeout" if timed_out.is_set() else "transport_error", error=str(exc)[:300])
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
    return rec


def _adapter_digest(cmd: list[str]) -> str:
    for tok in reversed(cmd):
        if Path(tok).is_file():
            return sha256_bytes(Path(tok).read_bytes())
    return sha256_bytes(" ".join(cmd).encode("utf-8"))


def run_cohort(
    cohort_path: Path, adapter_cmd: str, out_dir: Path, *, track: str, system_name: str = "reference-system",
    extractor_tier: str = "zero_llm", ingest_llm: str = "none", embeddings: str = "none", reranker: str = "none",
    prior_exposure_declared: bool = False, cost_metered: bool = True, timeout_s: float = 300.0, max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any]:
    if extractor_tier not in EXTRACTOR_TIERS:
        raise ValueError(f"Invalid extractor_tier: {extractor_tier}")
    cmd = [c.strip('"').strip("'") for c in shlex.split(adapter_cmd, posix=(os.name != "nt"))]
    envelopes = [json.loads(l) for l in cohort_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not envelopes:
        raise ValueError("Empty cohort")
    mpath = cohort_path.with_suffix(".manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.is_file() else {}
    cal_ms = measure_calibration_anchor()
    records = [run_adapter_case(cmd, env, track=track, timeout_s=timeout_s, max_bytes=max_bytes) for env in envelopes]
    versions = sorted({r["version"] for r in records if r["status"] == "ok"})
    if len(versions) > 1:
        raise ValueError(f"Mixed adapter versions across cases: {versions}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "outputs.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
    disp = {k: 0 for k in DISPOSITIONS}
    for r in records:
        disp["pending_grade" if r["status"] == "ok" else r["status"]] += 1
    ing, srch = [r["ingest_ms"] for r in records], [r["search_ms"] for r in records]
    ingest_usd = round(sum(r["ingest_usd"] + r["search_usd"] for r in records), 6)
    receipt = {
        "schema_version": "gmes.receipt.v1", "protocol_version": PROTOCOL_VERSION, "track": track,
        "cohort_id": envelopes[0]["cohort_id"], "n_assigned": len(records),
        "dataset_sha256": manifest.get("dataset_sha256", sha256_bytes(cohort_path.read_bytes())),
        "manifest_sha256": manifest.get("manifest_sha256", sha256_bytes(cohort_path.read_bytes())),
        "runner_sha256": runner_sha256(), "adapter_sha256": _adapter_digest(cmd), "reader_profile_sha256": None,
        "system": {
            "name": system_name, "version": versions[0] if versions else "unknown", "extractor_tier": extractor_tier,
            "ingest_llm": ingest_llm, "embeddings": embeddings, "reranker": reranker,
            "reproducible_command": adapter_cmd, "prior_exposure_declared": prior_exposure_declared,
        },
        "hardware": {"platform": platform.system(), "machine": platform.machine(), "python": platform.python_version(), "jobs": 1, "calibration_anchor_ms": cal_ms},
        "cost": {"ingest_usd": ingest_usd, "read_usd": 0.0, "total_usd": ingest_usd, "cost_metered": cost_metered,
                 "ingest_llm_tokens": sum(r["ingest_llm_tokens"] for r in records), "search_llm_tokens": sum(r["search_llm_tokens"] for r in records),
                 "reader_prompt_tokens": 0, "reader_output_tokens": 0},
        "latency": {"median_ingest_ms": round(statistics.median(ing), 3), "median_search_ms": round(statistics.median(srch), 3),
                    "median_e2e_ms": round(statistics.median(a + b for a, b in zip(ing, srch)), 3)},
        "budget": {"max_bytes": DEFAULT_MAX_ACTIVE_BYTES if track == "2" else max_bytes,
                   "mean_context_bytes": round(statistics.mean(r["context_bytes"] for r in records), 2),
                   "truncated_cases": sum(1 for r in records if r["budget_truncated_bytes"] > 0),
                   "mean_tool_calls": round(statistics.mean(r["tool_calls"] for r in records), 2)},
        "dispositions": disp,
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt
