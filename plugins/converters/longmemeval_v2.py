#!/usr/bin/env python3
"""User-space GMES converter plugin for LongMemEval-V2 (agent execution trajectories)."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from typing import Any, Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from gmes import PROTOCOL_VERSION, sha256_bytes, sha256_json, stream_sha256, write_json
from gmes.cohort import is_abstention_row, load_exclusion_sources, parse_iso_date, select_cohort
from plugins.converters._dates import normalize_utc_iso, resolve_causal_query_date

_VALID_ROLES = frozenset({"user", "assistant", "system", "tool"})


def _format_turn_text(msg: dict[str, Any]) -> str:
    """Serialize agent trajectory messages (including structured tool calls/outputs) into plain UTF-8 text."""
    parts: list[str] = []
    if tool_name := msg.get("tool_name") or msg.get("name"):
        parts.append(f"[tool:{tool_name}]")
    for tc_key in ("tool_call", "tool_calls"):
        if msg.get(tc_key) is not None:
            tc = msg[tc_key]
            parts.append(tc if isinstance(tc, str) else json.dumps(tc, sort_keys=True, ensure_ascii=False))
    if msg.get("arguments") is not None:
        args = msg["arguments"]
        parts.append(f"args={args if isinstance(args, str) else json.dumps(args, sort_keys=True, ensure_ascii=False)}")
    body = None
    for key in ("content", "text", "tool_output", "output"):
        val = msg.get(key)
        if val is not None and (not isinstance(val, str) or val.strip()):
            body = val
            break
    if body is not None:
        parts.append(body if isinstance(body, str) else json.dumps(body, sort_keys=True, ensure_ascii=False))
    return " ".join(p for p in parts if p).strip()


def _extract_trajectory_turns(row: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Support both LongMemEval haystack_* arrays and trajectory sessions[] lists with 4 roles."""
    ans_sids = set(row.get("answer_session_ids") or [])
    turns: list[dict[str, Any]] = []
    gold_sessions: list[str] = []

    if "haystack_sessions" in row:
        sids = row.get("haystack_session_ids") or [f"orig_{i}" for i in range(len(row["haystack_sessions"]))]
        dates = row.get("haystack_dates") or ["" for _ in row["haystack_sessions"]]
        iter_sessions = list(zip(sids, dates, row["haystack_sessions"], strict=True))
    elif isinstance(row.get("sessions"), list):
        iter_sessions = [
            (
                str(s.get("session_id") or f"orig_{i}"),
                str(s.get("date") or s.get("timestamp") or ""),
                s.get("turns") if isinstance(s.get("turns"), list) else (s.get("messages") or []),
            )
            for i, s in enumerate(row["sessions"])
        ]
    elif isinstance(row.get("trajectory"), list):
        iter_sessions = [("traj_0", str(row.get("trajectory_date") or row.get("question_date") or ""), row["trajectory"])]
    else:
        raise ValueError(f"Case {row.get('question_id')}: missing haystack_sessions, sessions, or trajectory")

    for i, (sid, date_raw, msgs) in enumerate(iter_sessions):
        alias = f"s{i:03d}"
        if sid in ans_sids:
            gold_sessions.append(alias)
        sess_iso = normalize_utc_iso(str(date_raw), parser=parse_iso_date)
        for j, msg in enumerate(msgs):
            if not isinstance(msg, dict):
                continue
            raw_role = str(msg.get("role") or ("tool" if ("tool_output" in msg or "tool_name" in msg) else "user")).lower()
            role = raw_role if raw_role in _VALID_ROLES else "user"
            t_raw = str(msg.get("date") or msg.get("timestamp") or date_raw or "")
            t_iso = normalize_utc_iso(t_raw, parser=parse_iso_date) if t_raw else sess_iso
            turns.append({
                "turn_id": f"{alias}t{j:03d}",
                "session": alias,
                "date": t_iso,
                "date_raw": t_raw or str(date_raw),
                "role": role,
                "text": _format_turn_text(msg),
            })
    if not turns:
        raise ValueError(f"Case {row.get('question_id')} has zero trajectory turns")
    return turns, sorted(set(gold_sessions))


def _load_records(source_path: Path) -> list[dict[str, Any]]:
    if source_path.suffix.lower() == ".jsonl":
        return [json.loads(ln) for ln in source_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    data = json.loads(source_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("LongMemEval-V2 JSON source must be a list of trajectory records")
    return data


def _format_reference(row: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    ver = row.get("verification")
    if isinstance(ver, dict) and ver.get("mode"):
        return json.dumps(ver, sort_keys=True, ensure_ascii=False), ver
    ans = row.get("answer", row.get("expected_state", ""))
    if isinstance(ans, (dict, list)):
        spec = {"mode": "json_state", "expected": ans}
        return json.dumps(spec, sort_keys=True, ensure_ascii=False), spec
    return str(ans), None


def convert_longmemeval_v2(
    source_path: Path,
    out_jsonl: Path,
    *,
    cohort_id: str,
    n: int | None = None,
    abs_quota: int = 0,
    seed: str = "gmes-v1-cohort",
    exclude_paths: Iterable[Path] = (),
) -> dict[str, Any]:
    """Convert LongMemEval-V2 agent trajectories to GMES v1.0 JSONL, gold key, and manifest."""
    if not 2 <= len(cohort_id) <= 64:
        raise ValueError("cohort_id length must be between 2 and 64")
    dataset_sha, _ = stream_sha256(source_path)
    excluded, sources = load_exclusion_sources(exclude_paths)
    raw_rows = _load_records(source_path)
    if not raw_rows:
        raise ValueError("Empty LongMemEval-V2 source dataset")

    if abs_quota < 0:
        raise ValueError("abs_quota must be non-negative")
    for i, r in enumerate(raw_rows):
        if "question_id" not in r:
            r["question_id"] = str(r.get("case_id") or r.get("id") or f"lmev2_{i:05d}")
    qids = [str(r["question_id"]) for r in raw_rows]
    if len(set(qids)) != len(qids):
        raise ValueError("Duplicate question_id in LongMemEval-V2 source dataset")

    if n is not None:
        picked = select_cohort(raw_rows, n=n, abs_quota=abs_quota, seed=seed, excluded_ids=excluded)
    else:
        picked = [r for r in raw_rows if str(r["question_id"]) not in excluded]
        picked.sort(key=lambda r: sha256_bytes(f"{seed}:{r['question_id']}".encode("utf-8")))
        if not picked:
            raise ValueError("Zero eligible LongMemEval-V2 rows remain after exclusions")
        if sum(1 for r in picked if is_abstention_row(r)) < abs_quota:
            raise ValueError(f"Insufficient eligible LongMemEval-V2 abstention rows for abs_quota={abs_quota}")

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    envelopes: list[dict[str, Any]] = []
    golds: list[dict[str, Any]] = []
    case_ids: list[str] = []
    cat_counter: Counter[str] = Counter()
    role_counter: Counter[str] = Counter()

    for row in picked:
        qid = str(row["question_id"])
        cid = f"case_{sha256_bytes(f'{cohort_id}:{qid}'.encode('utf-8'))[:16]}"
        turns, gold_sessions = _extract_trajectory_turns(row)
        for t in turns:
            role_counter[t["role"]] += 1
        q_raw = str(row.get("question_date") or row.get("query_date") or "")
        q_iso, q_raw_out = resolve_causal_query_date(
            q_raw, turns, parser=parse_iso_date, default_offset_days=0, case_label=qid,
        )
        envelopes.append({
            "schema_version": "gmes.envelope.v1",
            "case_id": cid,
            "cohort_id": cohort_id,
            "question": str(row["question"]),
            "query_date": q_iso,
            "query_date_raw": q_raw_out,
            "turns": turns,
        })
        case_ids.append(cid)
        cat = str(row.get("question_type") or row.get("category") or "agent-trajectory")
        cat_counter[cat] += 1
        ref_str, ver_spec = _format_reference(row)
        gold_row: dict[str, Any] = {
            "case_id": cid,
            "source_question_id": qid,
            "category": cat,
            "reference": ref_str,
            "is_abstention": is_abstention_row(row),
            "gold_sessions": gold_sessions,
        }
        if ver_spec is not None:
            gold_row["verification"] = ver_spec
        golds.append(gold_row)

    with out_jsonl.open("w", encoding="utf-8", newline="\n") as fh:
        for env in envelopes:
            fh.write(json.dumps(env, ensure_ascii=False) + "\n")

    write_json(out_jsonl.with_suffix(".gold.private.json"), golds, ensure_ascii=False)
    n_abs = sum(1 for g in golds if g["is_abstention"])
    cohort_sha, _ = stream_sha256(out_jsonl)
    manifest: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "suite_converter": "longmemeval-v2",
        "cohort_id": cohort_id,
        "seed": seed,
        "n_assigned": len(case_ids),
        "abs_quota": n_abs,
        "confirmatory_eligible": len(case_ids) >= 200 and n_abs > 0,
        "dataset_sha256": dataset_sha,
        "exclusions_count": len(excluded),
        "exclusions_sha256": sha256_json(sorted(excluded)),
        "exclusion_sources": sources,
        "category_counts": dict(sorted(cat_counter.items())),
        "turn_role_counts": dict(sorted(role_counter.items())),
        "cohort_sha256": cohort_sha,
        "case_ids": case_ids,
    }
    manifest["manifest_sha256"] = sha256_json(manifest)
    write_json(out_jsonl.with_suffix(".manifest.json"), manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Convert LongMemEval-V2 agent trajectories to GMES v1.0 JSONL")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--cohort", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--n", type=int, default=None)
    p.add_argument("--abs-quota", type=int, default=0)
    p.add_argument("--seed", default="gmes-v1-cohort")
    p.add_argument("--exclude", "--exclude-file", dest="exclude", type=Path, nargs="+", action="extend", default=[])
    a = p.parse_args(argv)
    m = convert_longmemeval_v2(a.source, a.out, cohort_id=a.cohort, n=a.n, abs_quota=a.abs_quota, seed=a.seed, exclude_paths=a.exclude)
    print(json.dumps({"converter": "longmemeval-v2", "cohort_id": m["cohort_id"], "n": m["n_assigned"], "roles": m["turn_role_counts"], "manifest_sha256": m["manifest_sha256"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
