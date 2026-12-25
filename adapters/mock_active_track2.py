#!/usr/bin/env python3
"""GMES Track 2 zero-dependency bounded active tool reference baseline."""

from __future__ import annotations

import json
import re
import sys
import time

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _tokens(text: str) -> set[str]:
    return {m.group(0).casefold() for m in _WORD_RE.finditer(text)}


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    turns: list[dict] = []
    tok_sets: list[set[str]] = []
    for raw in sys.stdin:
        if not raw.strip():
            continue
        msg = json.loads(raw)
        op = msg.get("op")
        if op == "ingest":
            t0 = time.perf_counter()
            turns = list(msg["turns"])
            tok_sets = [_tokens(str(t.get("text", ""))) for t in turns]
            ms = (time.perf_counter() - t0) * 1000.0
            sys.stdout.write(json.dumps({
                "ok": True, "version": "gmes-active-ref-2-1.0", "ingest_ms": round(ms, 3),
                "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0,
            }) + "\n")
            sys.stdout.flush()
        elif op == "list_tools":
            sys.stdout.write(json.dumps({
                "ok": True,
                "tools": [
                    {"name": "search", "description": "Read-only keyword search over ingested turns"},
                    {"name": "timeline", "description": "Return chronological session headers"},
                ],
            }) + "\n")
            sys.stdout.flush()
        elif op == "tool_call":
            t0 = time.perf_counter()
            tool = msg.get("tool")
            args = msg.get("arguments") or {}
            if tool == "search":
                q = _tokens(str(args.get("query", "")))
                lim = int(args.get("limit", 5))
                ranked = sorted(
                    ((len(q & tok_sets[i]), -i, i) for i in range(len(turns)) if q & tok_sets[i]),
                    reverse=True,
                )[:lim]
                items = [
                    {"text": turns[i]["text"], "session": turns[i]["session"], "date": turns[i]["date"], "kind": turns[i]["role"]}
                    for _, _, i in ranked
                ]
            elif tool == "timeline":
                seen = {}
                for t in turns:
                    seen.setdefault(t["session"], t["date"])
                items = [{"text": f"Session {s} at {d}", "session": s, "date": d, "kind": "timeline"} for s, d in seen.items()]
            else:
                sys.stdout.write(json.dumps({"ok": False, "error": f"Unknown tool {tool}"}) + "\n")
                sys.stdout.flush()
                continue
            ms = (time.perf_counter() - t0) * 1000.0
            sys.stdout.write(json.dumps({
                "ok": True, "items": items, "tool_ms": round(ms, 3), "tool_llm_tokens": 0, "tool_usd": 0.0,
            }) + "\n")
            sys.stdout.flush()
        elif op == "close":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
