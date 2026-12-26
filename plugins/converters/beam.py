#!/usr/bin/env python3
"""Memory-bounded streaming GMES converter plugin for BEAM (1M to 10M token scale)."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Iterable, Iterator

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from gmes import PROTOCOL_VERSION, sha256_bytes, sha256_json, stream_sha256, write_json
from gmes.cohort import is_abstention_row, load_exclusion_sources, parse_iso_date
from plugins.converters._dates import max_turn_datetime, normalize_utc_iso, resolve_causal_query_date

_VALID_ROLES = frozenset({"user", "assistant", "system", "tool"})
_DECODE_CHUNK = 65536


def _iter_json_array_stream(path: Path) -> Iterator[dict[str, Any]]:
    """Stream top-level JSON array items incrementally with strict EOF, comma, and trailing-byte checks."""
    decoder = json.JSONDecoder()
    buf = ""
    state = "start"  # start -> item_or_end -> comma_or_end -> item -> closed
    with path.open("r", encoding="utf-8-sig") as fh:
        while True:
            chunk = fh.read(_DECODE_CHUNK)
            eof = not chunk
            buf += chunk
            pos = 0
            while True:
                while pos < len(buf) and buf[pos] in " \t\r\n":
                    pos += 1
                if pos >= len(buf):
                    break
                if state == "closed":
                    raise ValueError(f"{path.name}: trailing data after JSON root")
                if state == "start":
                    if buf[pos] == "{":
                        full = buf[pos:] + fh.read()
                        obj, end_idx = decoder.raw_decode(full, 0)
                        if full[end_idx:].strip():
                            raise ValueError(f"{path.name}: trailing data after JSON object")
                        if not isinstance(obj, dict):
                            raise ValueError(f"{path.name}: expected JSON object")
                        yield obj
                        return
                    if buf[pos] != "[":
                        raise ValueError(f"{path.name}: expected top-level JSON array '[' or object '{{'")
                    state = "item_or_end"
                    pos += 1
                    continue
                if state == "item_or_end" and buf[pos] == "]":
                    state = "closed"
                    pos += 1
                    continue
                if state == "comma_or_end":
                    if buf[pos] == ",":
                        state = "item"
                        pos += 1
                        continue
                    if buf[pos] == "]":
                        state = "closed"
                        pos += 1
                        continue
                    raise ValueError(f"{path.name}: expected ',' or ']' in JSON array")
                try:
                    obj, end_pos = decoder.raw_decode(buf, pos)
                except json.JSONDecodeError:
                    if eof:
                        raise
                    break
                if not isinstance(obj, dict):
                    raise ValueError(f"{path.name}: each BEAM record must be a JSON object")
                yield obj
                pos = end_pos
                state = "comma_or_end"
            buf = buf[pos:]
            if eof:
                if state != "closed":
                    raise ValueError(f"{path.name}: truncated or unclosed JSON array (state={state})")
                return


def _iter_beam_records(source_path: Path) -> Iterator[dict[str, Any]]:
    """Yield raw BEAM records one at a time from JSONL, streaming JSON array, or directory."""
    if source_path.is_dir():
        files = sorted(p for p in source_path.iterdir() if p.is_file() and p.suffix.lower() in (".jsonl", ".json"))
        if not files:
            raise ValueError(f"Directory {source_path} contains no .json or .jsonl files")
        for fp in files:
            yield from _iter_beam_records(fp)
        return
    if source_path.suffix.lower() == ".jsonl":
        with source_path.open("r", encoding="utf-8-sig") as fh:
            for ln in fh:
                if ln.strip():
                    obj = json.loads(ln)
                    if not isinstance(obj, dict):
                        raise ValueError(f"{source_path.name}: JSONL lines must be objects")
                    yield obj
        return
    yield from _iter_json_array_stream(source_path)


def _hash_source(source_path: Path) -> str:
    if source_path.is_file():
        return stream_sha256(source_path)[0]
    digest = hashlib.sha256()
    for fp in sorted(p for p in source_path.iterdir() if p.is_file() and p.suffix.lower() in (".jsonl", ".json")):
        digest.update(fp.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(stream_sha256(fp)[0].encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _extract_beam_turns(rec: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Convert BEAM multi-session histories (unbounded s000..s9999+ IDs) into canonical turns."""
    turns: list[dict[str, Any]] = []
    sid_map: dict[str, str] = {}

    raw_sessions = rec.get("chat_history") or rec.get("sessions") or rec.get("haystack_sessions")
    if isinstance(raw_sessions, list) and raw_sessions:
        sids = rec.get("haystack_session_ids") or [None] * len(raw_sessions)
        sdates = rec.get("haystack_dates") or [None] * len(raw_sessions)
        for i, sess in enumerate(raw_sessions):
            alias = f"s{i:03d}"
            if isinstance(sess, dict):
                orig_sid = str(sess.get("session_id") or sess.get("id") or f"sess_{i}")
                raw_dt = str(sess.get("date") or sess.get("timestamp") or sdates[i] or "")
                msgs = sess.get("turns") if isinstance(sess.get("turns"), list) else (sess.get("messages") or sess.get("dialog") or [])
            elif isinstance(sess, list):
                orig_sid = str(sids[i] or f"sess_{i}")
                raw_dt = str(sdates[i] or "")
                msgs = sess
            else:
                continue
            sid_map[orig_sid] = alias
            sess_iso = normalize_utc_iso(raw_dt, parser=parse_iso_date)
            for j, msg in enumerate(msgs):
                if not isinstance(msg, dict):
                    continue
                role = str(msg.get("role") or msg.get("speaker") or "user").lower()
                role = role if role in _VALID_ROLES else "user"
                t_raw = str(msg.get("date") or msg.get("timestamp") or raw_dt or "")
                turns.append({
                    "turn_id": f"{alias}t{j:03d}",
                    "session": alias,
                    "date": normalize_utc_iso(t_raw, parser=parse_iso_date) if t_raw else sess_iso,
                    "date_raw": t_raw or raw_dt,
                    "role": role,
                    "text": str(msg.get("content", msg.get("text", ""))),
                })
    elif isinstance(rec.get("turns"), list) and rec["turns"]:
        sess_order: dict[str, str] = {}
        turn_counts: dict[str, int] = {}
        for msg in rec["turns"]:
            if not isinstance(msg, dict):
                continue
            orig_sid = str(msg.get("session_id") or msg.get("session") or "s000")
            if orig_sid not in sess_order:
                sess_order[orig_sid] = f"s{len(sess_order):03d}"
                turn_counts[orig_sid] = 0
            alias = sess_order[orig_sid]
            j = turn_counts[orig_sid]
            turn_counts[orig_sid] += 1
            sid_map[orig_sid] = alias
            role = str(msg.get("role") or "user").lower()
            role = role if role in _VALID_ROLES else "user"
            t_raw = str(msg.get("date") or msg.get("timestamp") or "")
            turns.append({
                "turn_id": f"{alias}t{j:03d}",
                "session": alias,
                "date": normalize_utc_iso(t_raw, parser=parse_iso_date),
                "date_raw": t_raw,
                "role": role,
                "text": str(msg.get("content", msg.get("text", ""))),
            })
    if not turns:
        raise ValueError(f"BEAM record {rec.get('chat_id') or rec.get('question_id') or '?'} has zero turns")
    return turns, sid_map


def _expand_beam_questions(rec: dict[str, Any], rec_idx: int) -> list[dict[str, Any]]:
    chat_id = str(rec.get("chat_id") or rec.get("conversation_id") or rec.get("id") or f"beam_{rec_idx:04d}")
    qlist = rec.get("probing_questions") or rec.get("questions")
    if isinstance(qlist, list) and qlist:
        out = []
        for q_idx, q in enumerate(qlist):
            if not isinstance(q, dict):
                continue
            out.append({
                "question_id": str(q.get("question_id") or q.get("id") or f"{chat_id}_q{q_idx:04d}"),
                "question": str(q["question"]),
                "answer": str(q.get("answer", q.get("reference", ""))),
                "question_type": str(q.get("question_type") or q.get("category") or q.get("ability") or "beam"),
                "question_date": str(q.get("question_date") or q.get("query_date") or rec.get("question_date") or ""),
                "is_abstention": is_abstention_row(q),
                "answer_session_ids": list(q.get("answer_session_ids") or []),
            })
        return out
    return [{
        "question_id": str(rec.get("question_id") or f"{chat_id}_q0000"),
        "question": str(rec["question"]),
        "answer": str(rec.get("answer", rec.get("reference", ""))),
        "question_type": str(rec.get("question_type") or rec.get("category") or rec.get("ability") or "beam"),
        "question_date": str(rec.get("question_date") or rec.get("query_date") or ""),
        "is_abstention": is_abstention_row(rec),
        "answer_session_ids": list(rec.get("answer_session_ids") or []),
    }]


def convert_beam(
    source_path: Path,
    out_jsonl: Path,
    *,
    cohort_id: str,
    n: int | None = None,
    abs_quota: int = 0,
    seed: str = "gmes-v1-cohort",
    exclude_paths: Iterable[Path] = (),
    recommended_batch_size: int = 250,
) -> dict[str, Any]:
    """Stream BEAM (1M to 10M) records directly into canonical GMES JSONL with bounded RAM."""
    if not 2 <= len(cohort_id) <= 64:
        raise ValueError("cohort_id length must be between 2 and 64")
    if abs_quota < 0 or (n is not None and (n <= 0 or abs_quota > n)):
        raise ValueError("Invalid n or abs_quota")

    dataset_sha = _hash_source(source_path)
    excluded, sources = load_exclusion_sources(exclude_paths)

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    cohort_hasher = hashlib.sha256()
    golds: list[dict[str, Any]] = []
    case_ids: list[str] = []
    seen_qids: set[str] = set()
    cat_counter: Counter[str] = Counter()
    ans_written = abs_written = total_turns = max_turns_case = 0
    ans_limit = None if n is None else (n - abs_quota)

    try:
        with out_jsonl.open("wb") as out_fh:
            for rec_idx, rec in enumerate(_iter_beam_records(source_path)):
                if n is not None and (ans_written + abs_written) >= n:
                    break
                q_items = _expand_beam_questions(rec, rec_idx)
                eligible_qs = []
                for q in q_items:
                    qid = q["question_id"]
                    if qid in seen_qids:
                        raise ValueError(f"Duplicate BEAM question_id: {qid}")
                    seen_qids.add(qid)
                    if qid in excluded:
                        continue
                    if n is not None:
                        if q["is_abstention"]:
                            if abs_written >= abs_quota:
                                continue
                        elif ans_limit is not None and ans_written >= ans_limit:
                            continue
                    eligible_qs.append(q)
                if not eligible_qs:
                    continue

                turns, sid_map = _extract_beam_turns(rec)
                max_turn = max_turn_datetime(turns)
                for q in eligible_qs:
                    if n is not None:
                        if q["is_abstention"]:
                            if abs_written >= abs_quota:
                                continue
                            abs_written += 1
                        else:
                            if ans_limit is not None and ans_written >= ans_limit:
                                continue
                            ans_written += 1
                    else:
                        if q["is_abstention"]:
                            abs_written += 1
                        else:
                            ans_written += 1

                    qid = q["question_id"]
                    cid = f"case_{sha256_bytes(f'{cohort_id}:{qid}'.encode('utf-8'))[:16]}"
                    q_iso, q_raw_out = resolve_causal_query_date(
                        q["question_date"], turns, parser=parse_iso_date,
                        default_offset_days=0, case_label=qid, max_turn=max_turn,
                    )
                    env = {
                        "schema_version": "gmes.envelope.v1",
                        "case_id": cid,
                        "cohort_id": cohort_id,
                        "question": q["question"],
                        "query_date": q_iso,
                        "query_date_raw": q_raw_out,
                        "turns": turns,
                    }
                    raw_line = (json.dumps(env, ensure_ascii=False) + "\n").encode("utf-8")
                    out_fh.write(raw_line)
                    cohort_hasher.update(raw_line)

                    case_ids.append(cid)
                    cat_counter[q["question_type"]] += 1
                    total_turns += len(turns)
                    max_turns_case = max(max_turns_case, len(turns))
                    gold_sess = sorted({sid_map[s] for s in q["answer_session_ids"] if s in sid_map})
                    golds.append({
                        "case_id": cid,
                        "source_question_id": q["question_id"],
                        "category": q["question_type"],
                        "reference": q["answer"],
                        "is_abstention": q["is_abstention"],
                        "gold_sessions": gold_sess,
                    })
    except Exception:
        out_jsonl.unlink(missing_ok=True)
        raise

    if not case_ids:
        out_jsonl.unlink(missing_ok=True)
        raise ValueError("Zero eligible BEAM cases written after exclusions")
    if abs_written < abs_quota or (n is not None and len(case_ids) < n):
        out_jsonl.unlink(missing_ok=True)
        raise ValueError(f"Insufficient eligible BEAM rows (written={len(case_ids)}, target={n}, abs={abs_written}/{abs_quota})")

    write_json(out_jsonl.with_suffix(".gold.private.json"), golds, ensure_ascii=False)
    manifest: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "suite_converter": "beam-streaming",
        "cohort_id": cohort_id,
        "seed": seed,
        "n_assigned": len(case_ids),
        "abs_quota": abs_written,
        "confirmatory_eligible": len(case_ids) >= 200 and abs_written > 0,
        "dataset_sha256": dataset_sha,
        "exclusions_count": len(excluded),
        "exclusions_sha256": sha256_json(sorted(excluded)),
        "exclusion_sources": sources,
        "category_counts": dict(sorted(cat_counter.items())),
        "total_turns": total_turns,
        "max_turns_per_case": max_turns_case,
        "recommended_ingest_batch_size": recommended_batch_size,
        "cohort_sha256": cohort_hasher.hexdigest(),
        "case_ids": case_ids,
    }
    manifest["manifest_sha256"] = sha256_json(manifest)
    write_json(out_jsonl.with_suffix(".manifest.json"), manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Stream-convert BEAM (1M to 10M) datasets to GMES v1.0 JSONL")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--cohort", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--n", type=int, default=None)
    p.add_argument("--abs-quota", type=int, default=0)
    p.add_argument("--seed", default="gmes-v1-cohort")
    p.add_argument("--exclude", "--exclude-file", dest="exclude", type=Path, nargs="+", action="extend", default=[])
    p.add_argument("--batch-size", type=int, default=250)
    a = p.parse_args(argv)
    m = convert_beam(
        a.source, a.out, cohort_id=a.cohort, n=a.n, abs_quota=a.abs_quota,
        seed=a.seed, exclude_paths=a.exclude, recommended_batch_size=a.batch_size,
    )
    print(json.dumps({
        "converter": "beam-streaming", "cohort_id": m["cohort_id"], "n": m["n_assigned"],
        "max_turns_per_case": m["max_turns_per_case"], "manifest_sha256": m["manifest_sha256"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
