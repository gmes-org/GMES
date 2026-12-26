"""Deterministic cohort selection, prior-exposure union exclusion, and blind envelopes."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Iterable

from . import PROTOCOL_VERSION, sha256_bytes, sha256_json

_LME_DATE_RE = re.compile(
    r"(\d{4})/(\d{1,2})/(\d{1,2})(?:\s*\([^)]*\))?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?"
)


def parse_iso_date(raw: str) -> str:
    """Normalize common benchmark date strings into UTC ISO-8601."""
    text = (raw or "").strip()
    if not text:
        return "1970-01-01T00:00:00Z"
    match = _LME_DATE_RE.search(text)
    if match:
        y, mo, d, hh, mm, ss = (int(x or 0) for x in match.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}T{hh:02d}:{mm:02d}:{ss:02d}Z"
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        if len(text) < 10:
            raise ValueError(f"Unparseable short date string: {raw!r}") from exc
        return text


def load_exclusions(paths: Iterable[Path]) -> set[str]:
    """Return the union of all prior-exposure IDs declared across participating labs."""
    excluded: set[str] = set()
    for path in paths:
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        if path.suffix.lower() == ".json":
            data = json.loads(raw)
            if isinstance(data, list):
                excluded.update(str(x) for x in data if x)
            elif isinstance(data, dict):
                keys = [
                    k
                    for k in ("excluded_ids", "question_ids", "ids")
                    if isinstance(data.get(k), list)
                ]
                if not keys:
                    raise ValueError(f"{path.name}: JSON object missing recognized exclusion list key")
                for key in keys:
                    excluded.update(str(x) for x in data[key] if x)
            else:
                raise ValueError(f"{path.name}: exclusion JSON must be a list or object")
        else:
            for line in raw.splitlines():
                token = line.strip()
                if token and not token.startswith("#"):
                    excluded.add(token)
    return excluded


def is_abstention_row(row: dict[str, Any]) -> bool:
    if isinstance(row.get("is_abstention"), bool):
        return row["is_abstention"]
    return str(row.get("question_id", "")).endswith("_abs")


def select_cohort(
    rows: list[dict[str, Any]],
    *,
    n: int,
    abs_quota: int = 0,
    seed: str = "gmes-v1-cohort",
    excluded_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically select stratified answerable cases plus exact `_abs` quota."""
    if n <= 0 or abs_quota < 0 or abs_quota > n:
        raise ValueError("Invalid n or abs_quota")
    qids = [str(r["question_id"]) for r in rows]
    if len(set(qids)) != len(qids):
        raise ValueError("Duplicate question_id in source dataset")

    excl = excluded_ids or set()
    eligible = [r for r in rows if str(r["question_id"]) not in excl]

    def _sort_key(row: dict[str, Any]) -> str:
        return sha256_bytes(f"{seed}:{row['question_id']}".encode("utf-8"))

    abs_pool = sorted((r for r in eligible if is_abstention_row(r)), key=_sort_key)
    ans_pool = [r for r in eligible if not is_abstention_row(r)]
    ans_need = n - abs_quota
    if len(abs_pool) < abs_quota or len(ans_pool) < ans_need:
        raise ValueError(
            f"Insufficient eligible rows after exclusions (ans={len(ans_pool)}, abs={len(abs_pool)})"
        )

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ans_pool:
        buckets[str(row.get("question_type") or "default")].append(row)
    for category in buckets:
        buckets[category].sort(key=_sort_key)

    picked: list[dict[str, Any]] = []
    categories = sorted(buckets)
    cursors = {c: 0 for c in categories}
    while len(picked) < ans_need:
        for category in categories:
            if len(picked) < ans_need and cursors[category] < len(buckets[category]):
                picked.append(buckets[category][cursors[category]])
                cursors[category] += 1

    return sorted(picked + abs_pool[:abs_quota], key=_sort_key)


def build_blind_envelope(row: dict[str, Any], cohort_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Strip dataset/answer markers and emit a schema-valid blind envelope + private gold record."""
    if not 2 <= len(cohort_id) <= 64:
        raise ValueError("cohort_id length must be between 2 and 64")
    qid = str(row["question_id"])
    case_id = f"case_{sha256_bytes(f'{cohort_id}:{qid}'.encode('utf-8'))[:16]}"
    is_abs = is_abstention_row(row)
    ans_sids = set(row.get("answer_session_ids") or [])

    turns: list[dict[str, Any]] = []
    gold_sessions: list[str] = []
    for i, (sid, date_raw, msgs) in enumerate(
        zip(row["haystack_session_ids"], row["haystack_dates"], row["haystack_sessions"], strict=True)
    ):
        alias = f"s{i:03d}"
        iso_date = parse_iso_date(str(date_raw))
        if sid in ans_sids:
            gold_sessions.append(alias)
        for j, msg in enumerate(msgs):
            role = str(msg.get("role") or "user").lower()
            if role not in ("user", "assistant", "system", "tool"):
                role = "user"
            turns.append(
                {
                    "turn_id": f"{alias}t{j:03d}",
                    "session": alias,
                    "date": iso_date,
                    "date_raw": str(date_raw),
                    "role": role,
                    "text": str(msg.get("content", msg.get("text", ""))),
                }
            )
    if not turns:
        raise ValueError(f"Case {qid} has zero turns")

    q_raw = str(row.get("question_date") or "")
    # Gold labels (including is_abstention) stay strictly in gold.private.json, never cohort.jsonl.
    envelope = {
        "schema_version": "gmes.envelope.v1",
        "case_id": case_id,
        "cohort_id": cohort_id,
        "question": str(row["question"]),
        "query_date": parse_iso_date(q_raw),
        "query_date_raw": q_raw,
        "turns": turns,
    }
    gold = {
        "case_id": case_id,
        "source_question_id": qid,
        "category": str(row.get("question_type") or "default"),
        "reference": str(row.get("answer", "")),
        "is_abstention": is_abs,
        "gold_sessions": sorted(set(gold_sessions)),
    }
    return envelope, gold


def export_cohort(
    source_path: Path,
    out_jsonl: Path,
    *,
    cohort_id: str,
    n: int,
    abs_quota: int = 0,
    seed: str = "gmes-v1-cohort",
    exclude_paths: Iterable[Path] = (),
) -> dict[str, Any]:
    """Export blind JSONL cohort, public manifest, and private gold key."""
    raw = source_path.read_bytes()
    excluded = load_exclusions(exclude_paths)
    picked = select_cohort(
        json.loads(raw.decode("utf-8")),
        n=n,
        abs_quota=abs_quota,
        seed=seed,
        excluded_ids=excluded,
    )
    pairs = [build_blind_envelope(row, cohort_id) for row in picked]
    envelopes = [pair[0] for pair in pairs]
    golds = [pair[1] for pair in pairs]

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    out_jsonl.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in envelopes) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    out_jsonl.with_suffix(".gold.private.json").write_text(
        json.dumps(golds, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    n_abs = sum(1 for g in golds if g["is_abstention"])
    manifest: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "cohort_id": cohort_id,
        "seed": seed,
        "n_assigned": len(envelopes),
        "abs_quota": n_abs,
        "confirmatory_eligible": len(envelopes) >= 200 and n_abs > 0,
        "dataset_sha256": sha256_bytes(raw),
        "exclusions_count": len(excluded),
        "exclusions_sha256": sha256_json(sorted(excluded)),
        "cohort_sha256": sha256_bytes(out_jsonl.read_bytes()),
        "case_ids": [e["case_id"] for e in envelopes],
    }
    manifest["manifest_sha256"] = sha256_json(manifest)
    out_jsonl.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest
