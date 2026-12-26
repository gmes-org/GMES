"""Isolated two-stage JSONL adapter runner, hardware calibration, and receipt builder."""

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

from . import DISPOSITIONS, EXTRACTOR_TIERS, PROTOCOL_VERSION, TRACKS, runner_sha256, sha256_bytes
from .budget import (
    BudgetViolationError,
    DEFAULT_MAX_ACTIVE_BYTES,
    DEFAULT_MAX_BYTES,
    DEFAULT_MAX_TOOL_CALLS,
    DEFAULT_MAX_TURNS,
    DEFAULT_TRACK1A_K,
    ToolViolationError,
    pack_items,
    pack_track1a,
    raw_items_bytes,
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
    out: list[str] = []
    for tok in shlex.split(adapter_cmd, posix=False):
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"'):
            tok = tok[1:-1]
        out.append(tok)
    return out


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


def _active_queries(question: str) -> list[str]:
    toks = [w for w in question.replace("?", " ").split() if len(w) > 3]
    return [question, " ".join(toks[:3])] if len(toks) >= 3 else [question]


def run_adapter_case(
    cmd: list[str],
    envelope: dict[str, Any],
    *,
    track: str,
    timeout_s: float = 300.0,
    max_items: int = DEFAULT_TRACK1A_K,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_turns: int = DEFAULT_MAX_TURNS,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_active_bytes: int = DEFAULT_MAX_ACTIVE_BYTES,
) -> dict[str, Any]:
    """Execute one isolated case with physical two-stage JSONL causal isolation."""
    if track not in TRACKS or min(max_items, max_bytes, max_turns, max_tool_calls, max_active_bytes) < 1:
        raise ValueError("Invalid track or non-positive budget ceiling")

    rec: dict[str, Any] = {
        "case_id": envelope["case_id"], "track": track, "status": "ok", "error": None, "version": "unknown",
        "ingest_ms": 0.0, "search_ms": 0.0, "ingest_llm_tokens": 0, "search_llm_tokens": 0,
        "ingest_embedding_calls": 0, "ingest_usd": 0.0, "search_usd": 0.0,
        "context": "", "context_bytes": 0, "budget_truncated_bytes": 0, "tool_calls": 0,
    }
    timed_out = threading.Event()
    err_tail: deque[str] = deque(maxlen=64)
    child_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env,
    )

    def _drain_stderr() -> None:
        if proc.stderr is not None:
            for line in proc.stderr:
                err_tail.append(line)

    def _on_timeout() -> None:
        timed_out.set()
        try:
            proc.kill()
        except OSError:
            pass

    drainer = threading.Thread(target=_drain_stderr, daemon=True)
    drainer.start()
    timer = threading.Timer(timeout_s, _on_timeout)
    timer.start()
    try:
        # Stage 1: ONLY turns and track; physically zero access to question, query_date, or case_id.
        r1 = _rpc(proc, {"op": "ingest", "track": track, "turns": envelope["turns"]}, err_tail)
        ver = str(r1.get("version") or "").strip()
        if not ver:
            raise BudgetViolationError("Missing non-empty 'version' in ingest ack")
        rec.update(
            version=ver,
            ingest_ms=round(_num(r1, "ingest_ms"), 3),
            ingest_llm_tokens=_int(r1, "ingest_llm_tokens"),
            ingest_embedding_calls=_int(r1, "ingest_embedding_calls"),
            ingest_usd=round(_num(r1, "ingest_usd"), 6),
        )

        if track in ("1A", "1B"):
            query_msg = {
                "op": "query",
                "question": envelope["question"],
                "query_date": envelope["query_date"],
                "query_date_raw": envelope.get("query_date_raw", ""),
                "max_items": max_items,
                "max_bytes": max_bytes,
            }
            r2 = _rpc(proc, query_msg, err_tail)
            rec.update(
                search_ms=round(_num(r2, "search_ms"), 3),
                search_llm_tokens=_int(r2, "search_llm_tokens"),
                search_usd=round(_num(r2, "search_usd"), 6),
            )
            if track == "1A":
                ctx, cbytes, trunc = pack_track1a(
                    envelope["turns"], r2.get("ranked_turn_ids"), max_items=max_items, max_bytes=max_bytes
                )
                rec["ranked_turn_ids"] = r2["ranked_turn_ids"]
            else:
                ctx, cbytes, trunc = pack_items(r2.get("items"), max_bytes=max_bytes)
                rec["items"] = r2["items"]
            rec.update(context=ctx, context_bytes=cbytes, budget_truncated_bytes=trunc)
        else:
            tools = _rpc(proc, {"op": "list_tools"}, err_tail).get("tools")
            if not isinstance(tools, list) or not tools:
                raise ToolViolationError("Track 2 adapter must declare at least one read-only tool")
            allowed = {str(t["name"]) for t in tools if isinstance(t, dict) and t.get("name")}
            if not allowed:
                raise ToolViolationError("Track 2 declared tools lack valid names")
            primary = "search" if "search" in allowed else sorted(allowed)[0]
            trace: list[dict[str, Any]] = []
            collected: list[dict[str, Any]] = []
            total_ms, total_tok, total_usd, cum_bytes = 0.0, 0, 0.0, 0
            for t_idx, q_str in enumerate(_active_queries(envelope["question"])[:max_turns], start=1):
                if len(trace) >= max_tool_calls:
                    raise ToolViolationError(f"Exceeded max_tool_calls={max_tool_calls}")
                args = {"query": q_str, "limit": 5}
                res = _rpc(
                    proc,
                    {"op": "tool_call", "tool": primary, "arguments": args, "query_date": envelope["query_date"]},
                    err_tail,
                )
                t_items = res.get("items", [])
                raw_len = raw_items_bytes(t_items)
                if cum_bytes + raw_len > max_active_bytes:
                    raise BudgetViolationError(
                        f"Track 2 cumulative raw bytes {cum_bytes + raw_len} > {max_active_bytes}"
                    )
                cum_bytes += raw_len
                tms = round(_num(res, "tool_ms"), 3)
                total_ms += tms
                total_tok += _int(res, "tool_llm_tokens")
                total_usd += _num(res, "tool_usd")
                collected.extend(t_items)
                trace.append({"turn": t_idx, "tool": primary, "arguments": args, "bytes": raw_len, "tool_ms": tms})
            ctx, cbytes, trunc = pack_items(collected, max_bytes=max_active_bytes)
            rec.update(
                search_ms=round(total_ms, 3), search_llm_tokens=total_tok, search_usd=round(total_usd, 6),
                items=collected, context=ctx, context_bytes=cbytes, budget_truncated_bytes=trunc,
                tool_calls=len(trace), tool_trace=trace,
            )

        try:
            assert proc.stdin is not None
            proc.stdin.write('{"op":"close"}\n')
            proc.stdin.flush()
            proc.stdin.close()
        except OSError:
            pass
        rc = proc.wait(timeout=5)
        if rc != 0:
            raise RuntimeError(f"Adapter exited with non-zero code {rc}")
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
        drainer.join(timeout=1.0)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
    return rec


def _adapter_digest(cmd: list[str]) -> str:
    tokens = cmd[1:] if len(cmd) > 1 else cmd
    for tok in tokens:
        if tok.startswith("-"):
            continue
        path = Path(tok)
        try:
            if path.is_file():
                return sha256_bytes(path.read_bytes())
        except OSError:
            continue
    return sha256_bytes(" ".join(cmd).encode("utf-8"))


def run_cohort(
    cohort_path: Path,
    adapter_cmd: str,
    out_dir: Path,
    *,
    track: str,
    system_name: str = "reference-system",
    extractor_tier: str = "zero_llm",
    ingest_llm: str = "none",
    embeddings: str = "none",
    reranker: str = "none",
    prior_exposure_declared: bool = False,
    cost_metered: bool = True,
    timeout_s: float = 300.0,
    max_items: int = DEFAULT_TRACK1A_K,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_turns: int = DEFAULT_MAX_TURNS,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_active_bytes: int | None = None,
) -> dict[str, Any]:
    """Run an adapter across all cohort envelopes and emit `outputs.jsonl` + `receipt.json`."""
    if max_active_bytes is not None:
        eff_active = max_active_bytes
    elif track == "2" and max_bytes != DEFAULT_MAX_BYTES:
        eff_active = max_bytes
    else:
        eff_active = DEFAULT_MAX_ACTIVE_BYTES

    if extractor_tier not in EXTRACTOR_TIERS or min(max_items, max_bytes, max_turns, max_tool_calls, eff_active) < 1:
        raise ValueError("Invalid extractor_tier or non-positive ceiling")

    cmd = _split_cmd(adapter_cmd)
    raw_cohort = cohort_path.read_bytes()
    envelopes = [json.loads(ln) for ln in raw_cohort.decode("utf-8").splitlines() if ln.strip()]
    if not envelopes:
        raise ValueError("Empty cohort")

    mpath = cohort_path.with_suffix(".manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.is_file() else {}
    if manifest.get("cohort_sha256") and manifest["cohort_sha256"] != sha256_bytes(raw_cohort):
        raise ValueError("cohort.jsonl SHA-256 mismatch with manifest.json")

    cal_ms = measure_calibration_anchor()
    records = [
        run_adapter_case(
            cmd, env, track=track, timeout_s=timeout_s, max_items=max_items, max_bytes=max_bytes,
            max_turns=max_turns, max_tool_calls=max_tool_calls, max_active_bytes=eff_active,
        )
        for env in envelopes
    ]
    versions = sorted({r["version"] for r in records if r["status"] == "ok"})
    if len(versions) > 1:
        raise ValueError(f"Mixed adapter versions across cases: {versions}")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "outputs.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8", newline="\n"
    )
    disp = {k: 0 for k in DISPOSITIONS}
    for r in records:
        disp["pending_grade" if r["status"] == "ok" else r["status"]] += 1

    ing = [r["ingest_ms"] for r in records]
    srch = [r["search_ms"] for r in records]
    ingest_usd = round(sum(r["ingest_usd"] + r["search_usd"] for r in records), 6)
    receipt = {
        "schema_version": "gmes.receipt.v1",
        "protocol_version": PROTOCOL_VERSION,
        "track": track,
        "cohort_id": envelopes[0]["cohort_id"],
        "n_assigned": len(records),
        "dataset_sha256": manifest.get("dataset_sha256", sha256_bytes(raw_cohort)),
        "manifest_sha256": manifest.get("manifest_sha256", sha256_bytes(raw_cohort)),
        "runner_sha256": runner_sha256(),
        "adapter_sha256": _adapter_digest(cmd),
        "reader_profile_sha256": None,
        "system": {
            "name": system_name, "version": versions[0] if versions else "unknown",
            "extractor_tier": extractor_tier, "ingest_llm": ingest_llm,
            "embeddings": embeddings, "reranker": reranker,
            "reproducible_command": adapter_cmd, "prior_exposure_declared": prior_exposure_declared,
        },
        "hardware": {
            "platform": platform.system(), "machine": platform.machine(),
            "python": platform.python_version(), "jobs": 1, "calibration_anchor_ms": cal_ms,
        },
        "cost": {
            "ingest_usd": ingest_usd, "read_usd": 0.0, "total_usd": ingest_usd, "cost_metered": cost_metered,
            "ingest_llm_tokens": sum(r["ingest_llm_tokens"] for r in records),
            "search_llm_tokens": sum(r["search_llm_tokens"] for r in records),
            "reader_prompt_tokens": 0, "reader_output_tokens": 0,
        },
        "latency": {
            "median_ingest_ms": round(statistics.median(ing), 3),
            "median_search_ms": round(statistics.median(srch), 3),
            "median_e2e_ms": round(statistics.median(a + b for a, b in zip(ing, srch)), 3),
        },
        "budget": {
            "max_bytes": eff_active if track == "2" else max_bytes,
            "mean_context_bytes": round(statistics.mean(r["context_bytes"] for r in records), 2),
            "truncated_cases": sum(1 for r in records if r["budget_truncated_bytes"] > 0),
            "mean_tool_calls": round(statistics.mean(r["tool_calls"] for r in records), 2),
        },
        "dispositions": disp,
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    return receipt
