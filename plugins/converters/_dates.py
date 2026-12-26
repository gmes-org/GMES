"""Shared UTC causal-timestamp helpers for GMES user-space benchmark converter plugins."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any, Callable, Sequence

_ISO_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FRAC_RE = re.compile(r"(\.\d+)(?=(?:[+-]\d{2}:?\d{2}|[Zz])?$)")
_NO_COLON_TZ_RE = re.compile(r"([+-])(\d{2})(\d{2})$")


def parse_utc_datetime(iso_str: str) -> datetime:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime (Python 3.10+ safe)."""
    text = (iso_str or "").strip()
    if not text:
        raise ValueError("Empty timestamp string")
    text = _FRAC_RE.sub(lambda m: "." + m.group(1)[1:7].ljust(6, "0"), text)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    else:
        text = _NO_COLON_TZ_RE.sub(r"\1\2:\3", text)
    dt = datetime.fromisoformat(text)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def normalize_utc_iso(raw: str, *, parser: Callable[[str], str]) -> str:
    """Parse raw timestamp with `parser` and canonicalize to UTC ISO-8601 (YYYY-MM-DDTHH:MM:SSZ)."""
    return format_utc_iso(parse_utc_datetime(parser(raw)))


def format_utc_iso(dt: datetime) -> str:
    """Format a datetime as canonical UTC ISO-8601 (YYYY-MM-DDTHH:MM:SSZ)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def max_turn_datetime(turns: Sequence[dict[str, Any]]) -> tuple[datetime, str]:
    """Return the maximum parsed UTC datetime and canonical ISO-8601 string across all turns."""
    if not turns:
        raise ValueError("Cannot compute max turn timestamp from empty turns")
    best_dt: datetime | None = None
    for turn in turns:
        dt = parse_utc_datetime(str(turn.get("date") or ""))
        if best_dt is None or dt > best_dt:
            best_dt = dt
    assert best_dt is not None
    return best_dt, format_utc_iso(best_dt)


def resolve_causal_query_date(
    q_raw: str,
    turns: Sequence[dict[str, Any]],
    *,
    parser: Callable[[str], str],
    default_offset_days: int = 0,
    case_label: str = "",
    max_turn: tuple[datetime, str] | None = None,
) -> tuple[str, str]:
    """Resolve and validate query_date so no emitted case ever violates query_date >= max(turn.date)."""
    max_dt, max_iso = max_turn if max_turn is not None else max_turn_datetime(turns)
    raw = (q_raw or "").strip()
    if not raw:
        fallback_iso = format_utc_iso(max_dt + timedelta(days=default_offset_days))
        return fallback_iso, fallback_iso

    parsed_iso = parser(raw)
    q_dt = parse_utc_datetime(parsed_iso)
    if q_dt < max_dt and _ISO_DATE_ONLY_RE.match(raw) and q_dt.date() == max_dt.date():
        return max_iso, raw
    if q_dt < max_dt:
        prefix = f"Case {case_label}: " if case_label else ""
        raise ValueError(
            f"{prefix}causal timestamp violation: query_date {format_utc_iso(q_dt)} < max(turn.date) {max_iso}"
        )
    return format_utc_iso(q_dt), raw
