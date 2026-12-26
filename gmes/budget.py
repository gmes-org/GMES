"""Track 1A / 1B / 2 wire formatting, byte-ceiling enforcement, and violation guards."""

from __future__ import annotations

from typing import Any

DEFAULT_MAX_BYTES = 16000
DEFAULT_TRACK1A_K = 10
DEFAULT_MAX_TURNS = 6
DEFAULT_MAX_TOOL_CALLS = 12
DEFAULT_MAX_ACTIVE_BYTES = 24000
_ITEM_KEYS = frozenset({"text", "session", "date", "kind"})


class BudgetViolationError(ValueError):
    """Raised when an adapter violates a Track 1A, 1B, or 2 output contract."""


class ToolViolationError(ValueError):
    """Raised when a Track 2 call or reader invokes an undeclared tool or exceeds call limits."""


def approx_tokens(text: str) -> int:
    n = len(text.encode("utf-8"))
    return (n + 3) // 4 if n else 0


def snap_utf8_word(raw: bytes, limit: int) -> bytes:
    """Truncate UTF-8 bytes cleanly at rune and ASCII word boundaries inside `limit`."""
    if limit <= 0 or not raw:
        return b""
    if len(raw) <= limit:
        return raw
    end = limit
    while end > 0 and (raw[end] & 0xC0) == 0x80:
        end -= 1
    if 0 < end < len(raw) and raw[end - 1 : end].isalnum() and raw[end : end + 1].isalnum():
        probe = end
        while probe > 0 and raw[probe - 1 : probe].isalnum():
            probe -= 1
        if probe > max(16, end // 4):
            end = probe
            while end > 0 and raw[end - 1] in (32, 9, 10, 13):
                end -= 1
    return raw[:end]


def format_item_bytes(item: dict[str, Any]) -> bytes:
    """Validate and encode one evidence item with its canonical wire header."""
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("text"), str)
        or not (set(item) <= _ITEM_KEYS)
    ):
        raise BudgetViolationError(
            "Evidence items must have only {text, session, date, kind} with string 'text'"
        )
    for opt in ("session", "date", "kind"):
        if opt in item and item[opt] is not None and not isinstance(item[opt], str):
            raise BudgetViolationError(f"Item field '{opt}' must be string or null")
    labels = [item.get("session"), item.get("date"), item.get("kind") or "memory"]
    head = " | ".join(str(x) for x in labels if x)
    return f"[{head}] {item['text']}\n".encode("utf-8")


def raw_items_bytes(items: Any) -> int:
    """Measure exact un-truncated UTF-8 byte size of formatted items."""
    if not isinstance(items, list):
        raise BudgetViolationError("'items' must be a list")
    return sum(len(format_item_bytes(it)) for it in items)


def pack_items(items: Any, *, max_bytes: int = DEFAULT_MAX_BYTES) -> tuple[str, int, int]:
    """Pack ordered items strictly within `max_bytes` UTF-8 bytes inclusive of headers."""
    if not isinstance(items, list):
        raise BudgetViolationError("'items' must be a list")
    out = bytearray()
    total_raw = 0
    for item in items:
        entry = format_item_bytes(item)
        total_raw += len(entry)
        rem = max_bytes - len(out)
        if rem <= 0:
            continue
        if len(entry) <= rem:
            out.extend(entry)
        else:
            out.extend(snap_utf8_word(entry, rem))
    return out.decode("utf-8", errors="strict"), len(out), max(0, total_raw - len(out))


def pack_track1a(
    turns: list[dict[str, Any]],
    ranked_turn_ids: Any,
    *,
    max_items: int = DEFAULT_TRACK1A_K,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> tuple[str, int, int]:
    """Validate Track 1A unique canonical turn IDs and pack uniformly inside `max_bytes`."""
    if not isinstance(ranked_turn_ids, list) or not all(isinstance(t, str) for t in ranked_turn_ids):
        raise BudgetViolationError("Track 1A requires 'ranked_turn_ids' as list[str]")
    if len(ranked_turn_ids) > max_items or len(set(ranked_turn_ids)) != len(ranked_turn_ids):
        raise BudgetViolationError(f"Track 1A allows at most {max_items} unique turn IDs")
    by_id = {t["turn_id"]: t for t in turns}
    if any(tid not in by_id for tid in ranked_turn_ids):
        raise BudgetViolationError("Track 1A returned unknown turn ID")
    items = [
        {
            "text": by_id[tid]["text"],
            "session": by_id[tid]["session"],
            "date": by_id[tid]["date"],
            "kind": by_id[tid]["role"],
        }
        for tid in ranked_turn_ids
    ]
    return pack_items(items, max_bytes=max_bytes)
