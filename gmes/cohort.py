"""Deterministic cohort selection, multi-lab prior-exposure union, and blind envelopes."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Iterable

from . import PROTOCOL_VERSION, sha256_bytes, sha256_json, stream_sha256, write_json

_LME_DATE_RE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})(?:\s*\([^)]*\))?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?")


def parse_iso_date(raw: str) -> str:
    """Normalize common benchmark date strings into UTC ISO-8601."""
    text = (raw or "").strip()
    if not text:
        return "1970-01-01T00:00:00Z"
    if match := _LME_DATE_RE.search(text):
        y, mo, d, hh, mm, ss = (int(x or 0) for x in match.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}T{hh:02d}:{mm:02d}:{ss:02d}Z"
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        if len(text) < 10:
            raise ValueError(f"Unparseable short date string: {raw!r}") from exc
        return text


def _clean_ids(items: list[Any], label: str) -> list[str]:
    if any(not isinstance(x, str) for x in items):
        raise ValueError(f"{label}: exclusion IDs must be strings")
    return [s for x in items if (s := x.strip())]


def load_exclusion_sources(paths: Iterable[Path]) -> tuple[set[str], list[dict[str, Any]]]:
    """Load and merge multi-lab prior-exposure lists into an order-invariant union + audit trail."""
    union_ids, raw_sources = set(), []
    for path in paths:
        raw_bytes = path.read_bytes()
        file_sha, raw = sha256_bytes(raw_bytes), raw_bytes.decode("utf-8-sig").strip()
        lab, ids = path.stem.strip(), set()
        if path.suffix.lower() == ".json":
            data = json.loads(raw)
            if isinstance(data, list):
                ids.update(_clean_ids(data, path.name))
            elif isinstance(data, dict):
                if "lab" in data:
                    if not isinstance(data["lab"], str) or not data["lab"].strip():
                        raise ValueError(f"{path.name}: 'lab' must be a non-empty string")
                    lab = data["lab"].strip()
                present = [k for k in ("excluded_ids", "question_ids", "ids") if k in data]
                if not present or any(not isinstance(data[k], list) for k in present):
                    raise ValueError(f"{path.name}: JSON object missing valid exclusion list key")
                for key in present:
                    ids.update(_clean_ids(data[key], path.name))
            else:
                raise ValueError(f"{path.name}: exclusion JSON must be a list or object")
        elif raw:
            ids.update(t for ln in raw.splitlines() if (t := ln.strip()) and not t.startswith("#"))
        if not lab:
            raise ValueError(f"{path.name}: exclusion source requires a non-empty lab identifier")
        union_ids.update(ids)
        raw_sources.append({"lab": lab, "file": path.name, "count": len(ids), "file_sha256": file_sha, "ids_sha256": sha256_json(sorted(ids))})
    raw_sources.sort(key=lambda s: (s["file_sha256"], s["ids_sha256"], s["lab"].casefold(), s["file"]))
    sources, seen_keys = [], set()
    for src in raw_sources:
        key = (src["file_sha256"], src["lab"].casefold())
        if key not in seen_keys:
            seen_keys.add(key)
            sources.append(src)
    return union_ids, sources


def load_exclusions(paths: Iterable[Path]) -> set[str]:
    """Return the union of all prior-exposure IDs declared across participating labs."""
    return load_exclusion_sources(paths)[0]


def is_abstention_row(row: dict[str, Any]) -> bool:
    return row["is_abstention"] if isinstance(row.get("is_abstention"), bool) else str(row.get("question_id", "")).endswith("_abs")


def select_cohort(
    rows: list[dict[str, Any]], *, n: int, abs_quota: int = 0,
    seed: str = "gmes-v1-cohort", excluded_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically select stratified answerable cases plus exact `_abs` quota."""
    if n <= 0 or abs_quota < 0 or abs_quota > n:
        raise ValueError("Invalid n or abs_quota")
    qids = [str(r["question_id"]) for r in rows]
    if len(set(qids)) != len(qids):
        raise ValueError("Duplicate question_id in source dataset")
    excl = excluded_ids or set()
    eligible = [r for r in rows if str(r["question_id"]) not in excl]

    def _key(row: dict[str, Any]) -> str:
        return sha256_bytes(f"{seed}:{row['question_id']}".encode("utf-8"))

    abs_pool = sorted((r for r in eligible if is_abstention_row(r)), key=_key)
    ans_pool = [r for r in eligible if not is_abstention_row(r)]
    ans_need = n - abs_quota
    if len(abs_pool) < abs_quota or len(ans_pool) < ans_need:
        raise ValueError(f"Insufficient eligible rows after exclusions (ans={len(ans_pool)}, abs={len(abs_pool)})")

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ans_pool:
        buckets[str(row.get("question_type") or "default")].append(row)
    for cat in buckets:
        buckets[cat].sort(key=_key)

    picked, categories = [], sorted(buckets)
    cursors = {c: 0 for c in categories}
    while len(picked) < ans_need:
        for cat in categories:
            if len(picked) < ans_need and cursors[cat] < len(buckets[cat]):
                picked.append(buckets[cat][cursors[cat]])
                cursors[cat] += 1
    return sorted(picked + abs_pool[:abs_quota], key=_key)


def build_blind_envelope(row: dict[str, Any], cohort_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Strip dataset/answer markers and emit a schema-valid blind envelope + private gold record."""
    if not 2 <= len(cohort_id) <= 64:
        raise ValueError("cohort_id length must be between 2 and 64")
    qid = str(row["question_id"])
    case_id = f"case_{sha256_bytes(f'{cohort_id}:{qid}'.encode('utf-8'))[:16]}"
    ans_sids = set(row.get("answer_session_ids") or [])
    turns, gold_sessions = [], []
    for i, (sid, date_raw, msgs) in enumerate(zip(row["haystack_session_ids"], row["haystack_dates"], row["haystack_sessions"], strict=True)):
        alias, iso_date = f"s{i:03d}", parse_iso_date(str(date_raw))
        if sid in ans_sids:
            gold_sessions.append(alias)
        for j, msg in enumerate(msgs):
            role = str(msg.get("role") or "user").lower()
            role = role if role in ("user", "assistant", "system", "tool") else "user"
            turns.append({
                "turn_id": f"{alias}t{j:03d}", "session": alias, "date": iso_date,
                "date_raw": str(date_raw), "role": role, "text": str(msg.get("content", msg.get("text", ""))),
            })
    if not turns:
        raise ValueError(f"Case {qid} has zero turns")
    q_raw = str(row.get("question_date") or "")
    envelope = {
        "schema_version": "gmes.envelope.v1", "case_id": case_id, "cohort_id": cohort_id,
        "question": str(row["question"]), "query_date": parse_iso_date(q_raw), "query_date_raw": q_raw, "turns": turns,
    }
    gold = {
        "case_id": case_id, "source_question_id": qid, "category": str(row.get("question_type") or "default"),
        "reference": str(row.get("answer", "")), "is_abstention": is_abstention_row(row), "gold_sessions": sorted(set(gold_sessions)),
    }
    return envelope, gold


def export_cohort(
    source_path: Path, out_jsonl: Path, *, cohort_id: str | None = None, n: int | None = None,
    abs_quota: int | None = None, seed: str | None = None,
    exclude_paths: Iterable[Path] = (), suite_path: Path | None = None,
) -> dict[str, Any]:
    """Export blind JSONL cohort, cryptographic public manifest, and private gold key."""
    suite, suite_sha = None, None
    if suite_path is not None:
        s_raw = suite_path.read_bytes()
        suite, suite_sha = json.loads(s_raw.decode("utf-8")), sha256_bytes(s_raw)
        cohort_id = cohort_id or suite.get("suite_id")
        n = suite.get("n_target") if n is None else n
        abs_quota = suite.get("abs_quota", 0) if abs_quota is None else abs_quota
        seed = seed or suite.get("seed", "gmes-v1-cohort")
    if not cohort_id or n is None:
        raise ValueError("cohort_id and n are required (or supply --suite)")
    abs_quota = 0 if abs_quota is None else abs_quota
    seed = seed or "gmes-v1-cohort"

    dataset_sha, _ = stream_sha256(source_path)
    excluded, sources = load_exclusion_sources(exclude_paths)
    distinct_excl_labs = sorted({s["lab"].casefold() for s in sources})
    if suite is not None:
        if suite.get("source_sha256") and dataset_sha != suite["source_sha256"]:
            raise ValueError(f"Source dataset SHA-256 mismatch with suite {suite.get('suite_id')}")
        if suite.get("prior_exposure_exclusion_required"):
            need_labs = int(suite.get("min_exclusion_labs", 2))
            if len(distinct_excl_labs) < need_labs:
                raise ValueError(f"Suite requires prior-exposure exclusion lists from >= {need_labs} distinct labs")
        if suite.get("confirmatory"):
            if n < int(suite.get("n_target", 200)) or abs_quota < int(suite.get("abs_quota", 1)):
                raise ValueError("Confirmatory suite requires n >= n_target and abs_quota >= suite abs_quota")
            if suite.get("seed") and seed != suite["seed"]:
                raise ValueError("Confirmatory suite forbids overriding pinned seed")

    rows = json.loads(source_path.read_text(encoding="utf-8"))
    picked = select_cohort(rows, n=n, abs_quota=abs_quota, seed=seed, excluded_ids=excluded)
    pairs = [build_blind_envelope(row, cohort_id) for row in picked]
    envelopes, golds = [p[0] for p in pairs], [p[1] for p in pairs]

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    out_jsonl.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in envelopes) + "\n", encoding="utf-8", newline="\n")
    write_json(out_jsonl.with_suffix(".gold.private.json"), golds, ensure_ascii=False)
    n_abs = sum(1 for g in golds if g["is_abstention"])
    cat_counts = dict(sorted(Counter(g["category"] for g in golds).items()))
    manifest: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION, "cohort_id": cohort_id, "seed": seed,
        "n_assigned": len(envelopes), "abs_quota": n_abs,
        "confirmatory_eligible": len(envelopes) >= 200 and n_abs > 0 and (suite is None or bool(suite.get("confirmatory", True))),
        "dataset_sha256": dataset_sha, "exclusions_count": len(excluded),
        "exclusions_sha256": sha256_json(sorted(excluded)), "exclusion_sources": sources,
        "category_counts": cat_counts, "cohort_sha256": sha256_bytes(out_jsonl.read_bytes()),
        "case_ids": [e["case_id"] for e in envelopes],
        **({"suite_id": suite.get("suite_id"), "suite_sha256": suite_sha} if suite is not None else {}),
    }
    manifest["manifest_sha256"] = sha256_json(manifest)
    write_json(out_jsonl.with_suffix(".manifest.json"), manifest)
    return manifest
