#!/usr/bin/env python3
"""GMES Track 2 zero-dependency bounded active tool reference baseline (single-shot & streaming ingest)."""

from __future__ import annotations

import json
import re
import sys
import time

_WORD_RE = re.compile(r"\w+", re.UNICODE)
VERSION = "gmes-active-ref-2-1.1"


def _tokens(text: str) -> set[str]:
    return {m.group(0).casefold() for m in _WORD_RE.finditer(text)}


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    turns: list[dict] = []
    tok_sets: list[set[str]] = []
    seen_batches = 0

    for raw in sys.stdin:
        if not raw.strip():
            continue
        msg = json.loads(raw)
        op = msg.get("op")
        if op == "ingest":
            t0 = time.perf_counter()
            turns = list(msg["turns"])
            tok_sets = [_tokens(str(t.get("text", ""))) for t in turns]
            _emit({
                "ok": True, "version": VERSION, "ingest_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0,
            })
        elif op == "ingest_batch":
            t0 = time.perf_counter()
            batch = list(msg.get("turns") or [])
            turns.extend(batch)
            tok_sets.extend(_tokens(str(t.get("text", ""))) for t in batch)
            seen_batches += 1
            _emit({
                "ok": True, "ingest_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0,
            })
        elif op == "ingest_done":
            t0 = time.perf_counter()
            if msg.get("total_batches") != seen_batches or msg.get("total_turns") != len(turns):
                _emit({"ok": False, "error": "Batch or turn count mismatch on ingest_done"})
                return 1
            _emit({
                "ok": True, "version": VERSION, "ingest_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0,
            })
        elif op == "list_tools":
            _emit({
                "ok": True,
                "tools": [
                    {
                        "name": "search", "read_only": True,
                        "description": "Read-only keyword search over ingested turns; args: {query: str, limit?: int}",
                    },
                    {
                        "name": "timeline", "read_only": True,
                        "description": "Return chronological session IDs and UTC timestamps; args: {}",
                    },
                    {
                        "name": "inspect_session", "read_only": True,
                        "description": "Read turns from one session ID; args: {session: str, limit?: int}",
                    },
                ],
            })
        elif op == "tool_call":
            t0 = time.perf_counter()
            tool = msg.get("tool")
            args = msg.get("arguments") or {}
            if tool == "search":
                q = _tokens(str(args.get("query", "")))
                lim = max(1, int(args.get("limit", 5)))
                ranked = sorted(
                    ((len(q & tok_sets[i]), -i, i) for i in range(len(turns)) if q & tok_sets[i]),
                    reverse=True,
                )[:lim]
                items = [
                    {"text": turns[i]["text"], "session": turns[i]["session"], "date": turns[i]["date"], "kind": turns[i]["role"]}
                    for _, _, i in ranked
                ]
            elif tool == "timeline":
                seen: dict[str, str] = {}
                for t in turns:
                    seen.setdefault(t["session"], t["date"])
                items = [{"text": f"Session {s} at {d}", "session": s, "date": d, "kind": "timeline"} for s, d in seen.items()]
            elif tool == "inspect_session":
                sid = str(args.get("session", ""))
                lim = max(1, int(args.get("limit", 10)))
                items = [
                    {"text": t["text"], "session": t["session"], "date": t["date"], "kind": t["role"]}
                    for t in turns if t["session"] == sid
                ][:lim]
            else:
                _emit({"ok": False, "error": f"Unknown tool {tool}"})
                continue
            _emit({
                "ok": True, "items": items, "tool_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "tool_llm_tokens": 0, "tool_usd": 0.0,
            })
        elif op == "close":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
