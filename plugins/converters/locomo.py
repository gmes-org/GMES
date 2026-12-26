#!/usr/bin/env python3
"""User-space GMES converter plugin for LoCoMo (multi-session conversational memory)."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from gmes import PROTOCOL_VERSION, sha256_bytes, sha256_json, stream_sha256, write_json
from gmes.cohort import load_exclusion_sources, parse_iso_date, select_cohort
from plugins.converters._dates import max_turn_datetime, normalize_utc_iso, resolve_causal_query_date

_LOCOMO_DATE_RE = re.compile(
    r"(\d{1,2}):(\d{2})\s*(am|pm)\s+on\s+(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})",
    re.I,
)
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_CATEGORY_NAMES = {
    1: "single-hop", 2: "temporal", 3: "open-domain", 4: "multi-hop", 5: "adversarial",
}
_SESSION_KEY_RE = re.compile(r"^session_(\d+)$")
_EVIDENCE_SESS_RE = re.compile(r"^[A-Za-z]*(\d+):")


def parse_locomo_date(raw: str) -> str:
    """Normalize LoCoMo timestamps like '1:56 pm on 8 May, 2023' into UTC ISO-8601."""
    text = (raw or "").strip()
    if m := _LOCOMO_DATE_RE.search(text):
        hh, mm, ampm, day, mon_s, year = m.groups()
        month = _MONTHS.get(mon_s.lower())
        if month is None:
            raise ValueError(f"Unknown month name in LoCoMo date: {raw!r}")
        hour = int(hh) % 12 + (12 if ampm.lower() == "pm" else 0)
        dt = datetime(int(year), month, int(day), hour, int(mm), 0, tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return parse_iso_date(text)


def _extract_sessions(conv: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[int, str], tuple[datetime, str]]:
    """Flatten numerically ordered LoCoMo sessions into blind canonical turns."""
    speaker_a = str(conv.get("speaker_a") or "").strip().casefold()
    numbered = sorted(
        ((int(m.group(1)), k) for k in conv if (m := _SESSION_KEY_RE.match(k)) and isinstance(conv[k], list)),
        key=lambda x: x[0],
    )
    if not numbered:
        raise ValueError("LoCoMo conversation contains no session_<N> turn lists")

    turns: list[dict[str, Any]] = []
    orig_to_alias: dict[int, str] = {}
    for idx, (snum, skey) in enumerate(numbered):
        alias = f"s{idx:03d}"
        orig_to_alias[snum] = alias
        raw_dt = str(conv.get(f"{skey}_date_time") or conv.get(f"{skey}_date") or "")
        iso_dt = normalize_utc_iso(raw_dt, parser=parse_locomo_date)
        for j, msg in enumerate(conv[skey]):
            if not isinstance(msg, dict):
                continue
            speaker = str(msg.get("speaker") or msg.get("role") or "user").strip()
            body = str(msg.get("text") or msg.get("content") or "").strip()
            caption = str(msg.get("blip_caption") or "").strip()
            if caption:
                body = f"{body} [image: {caption}]".strip()
            role = "user" if (not speaker_a or speaker.casefold() == speaker_a) else "assistant"
            turns.append({
                "turn_id": f"{alias}t{j:03d}",
                "session": alias,
                "date": iso_dt,
                "date_raw": raw_dt,
                "role": role,
                "text": f"{speaker}: {body}" if speaker else body,
            })
    if not turns:
        raise ValueError("LoCoMo conversation yielded zero turns")
    return turns, orig_to_alias, max_turn_datetime(turns)


def convert_locomo(
    source_path: Path,
    out_jsonl: Path,
    *,
    cohort_id: str,
    n: int | None = None,
    abs_quota: int = 0,
    seed: str = "gmes-v1-cohort",
    exclude_paths: Iterable[Path] = (),
) -> dict[str, Any]:
    """Convert LoCoMo JSON into GMES v1.0 blind JSONL, private gold key, and cryptographic manifest."""
    if not 2 <= len(cohort_id) <= 64:
        raise ValueError("cohort_id length must be between 2 and 64")
    dataset_sha, _ = stream_sha256(source_path)
    excluded, sources = load_exclusion_sources(exclude_paths)
    raw_records = json.loads(source_path.read_text(encoding="utf-8"))
    if isinstance(raw_records, dict):
        raw_records = [raw_records]
    if not isinstance(raw_records, list) or not raw_records:
        raise ValueError("LoCoMo source must be a non-empty JSON list of conversations")

    rows: list[dict[str, Any]] = []
    for c_idx, rec in enumerate(raw_records):
        sample_id = str(rec.get("sample_id") or f"conv_{c_idx:03d}")
        conv = rec.get("conversation")
        if not isinstance(conv, dict):
            raise ValueError(f"Record {sample_id}: missing 'conversation' object")
        turns, orig_to_alias, max_turn = _extract_sessions(conv)
        qas = rec.get("qa") or []
        if not isinstance(qas, list):
            raise ValueError(f"Record {sample_id}: 'qa' must be a list")
        for q_idx, qa in enumerate(qas):
            cat_raw = qa.get("category")
            cat_num = int(cat_raw) if isinstance(cat_raw, int) or (isinstance(cat_raw, str) and cat_raw.isdigit()) else None
            is_abs = bool(qa.get("is_abstention")) or cat_num == 5 or ("adversarial_answer" in qa and "answer" not in qa)
            cat_name = _CATEGORY_NAMES.get(cat_num, str(cat_raw or "default"))
            qid = str(qa.get("question_id") or f"locomo_{sample_id}_q{q_idx:04d}{'_abs' if is_abs else ''}")
            q_raw = str(qa.get("question_date") or qa.get("query_date") or "")
            gold_sess: set[str] = set()
            for ev in qa.get("evidence") or []:
                if m := _EVIDENCE_SESS_RE.match(str(ev).strip()):
                    if (snum := int(m.group(1))) in orig_to_alias:
                        gold_sess.add(orig_to_alias[snum])
            reference = "Unknown (adversarial / unanswerable)" if is_abs else str(qa.get("answer", ""))
            rows.append({
                "question_id": qid,
                "question_type": cat_name,
                "question": str(qa["question"]),
                "query_date_raw": q_raw,
                "max_turn": max_turn,
                "reference": reference,
                "is_abstention": is_abs,
                "gold_sessions": sorted(gold_sess),
                "turns": turns,
            })

    if abs_quota < 0:
        raise ValueError("abs_quota must be non-negative")
    qids = [r["question_id"] for r in rows]
    if len(set(qids)) != len(qids):
        raise ValueError("Duplicate question_id in LoCoMo source dataset")
    if n is not None:
        picked = select_cohort(rows, n=n, abs_quota=abs_quota, seed=seed, excluded_ids=excluded)
    else:
        picked = [r for r in rows if r["question_id"] not in excluded]
        picked.sort(key=lambda r: sha256_bytes(f"{seed}:{r['question_id']}".encode("utf-8")))
        if not picked:
            raise ValueError("Zero eligible LoCoMo cases remain after exclusions")
        if sum(1 for r in picked if r["is_abstention"]) < abs_quota:
            raise ValueError(f"Insufficient eligible LoCoMo abstention rows for abs_quota={abs_quota}")

    envelopes: list[dict[str, Any]] = []
    golds: list[dict[str, Any]] = []
    case_ids: list[str] = []
    cat_counter: Counter[str] = Counter()
    for row in picked:
        qid = row["question_id"]
        q_iso, q_raw_out = resolve_causal_query_date(
            row["query_date_raw"], row["turns"], parser=parse_locomo_date,
            default_offset_days=1, case_label=qid, max_turn=row["max_turn"],
        )
        cid = f"case_{sha256_bytes(f'{cohort_id}:{qid}'.encode('utf-8'))[:16]}"
        case_ids.append(cid)
        cat_counter[row["question_type"]] += 1
        envelopes.append({
            "schema_version": "gmes.envelope.v1",
            "case_id": cid,
            "cohort_id": cohort_id,
            "question": row["question"],
            "query_date": q_iso,
            "query_date_raw": q_raw_out,
            "turns": row["turns"],
        })
        golds.append({
            "case_id": cid,
            "source_question_id": row["question_id"],
            "category": row["question_type"],
            "reference": row["reference"],
            "is_abstention": row["is_abstention"],
            "gold_sessions": row["gold_sessions"],
        })

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8", newline="\n") as fh:
        for env in envelopes:
            fh.write(json.dumps(env, ensure_ascii=False) + "\n")

    write_json(out_jsonl.with_suffix(".gold.private.json"), golds, ensure_ascii=False)
    n_abs = sum(1 for g in golds if g["is_abstention"])
    cohort_sha, _ = stream_sha256(out_jsonl)
    manifest: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "suite_converter": "locomo",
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
        "cohort_sha256": cohort_sha,
        "case_ids": case_ids,
    }
    manifest["manifest_sha256"] = sha256_json(manifest)
    write_json(out_jsonl.with_suffix(".manifest.json"), manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Convert LoCoMo dataset to GMES v1.0 JSONL")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--cohort", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--n", type=int, default=None)
    p.add_argument("--abs-quota", type=int, default=0)
    p.add_argument("--seed", default="gmes-v1-cohort")
    p.add_argument("--exclude", "--exclude-file", dest="exclude", type=Path, nargs="+", action="extend", default=[])
    a = p.parse_args(argv)
    m = convert_locomo(a.source, a.out, cohort_id=a.cohort, n=a.n, abs_quota=a.abs_quota, seed=a.seed, exclude_paths=a.exclude)
    print(json.dumps({"converter": "locomo", "cohort_id": m["cohort_id"], "n": m["n_assigned"], "abs": m["abs_quota"], "manifest_sha256": m["manifest_sha256"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
