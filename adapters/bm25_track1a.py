#!/usr/bin/env python3
"""GMES Track 1A zero-dependency BM25 reference baseline (two-stage JSONL)."""

from __future__ import annotations

from collections import Counter
import json
import math
import re
import sys
import time

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [m.group(0).casefold() for m in _WORD_RE.finditer(text)]


def _bm25_rank(docs: list[tuple[str, list[str]]], query: str, limit: int) -> list[str]:
    q_terms = list(dict.fromkeys(_tokens(query)))
    n = len(docs)
    if n == 0 or not q_terms:
        return []
    avgdl = sum(len(toks) for _, toks in docs) / n or 1.0
    df: Counter[str] = Counter()
    for _, toks in docs:
        for t in set(toks):
            df[t] += 1
    k1, b = 1.2, 0.75
    scored: list[tuple[float, int, str]] = []
    for idx, (tid, toks) in enumerate(docs):
        tf = Counter(toks)
        dl = len(toks)
        s = 0.0
        for qt in q_terms:
            f = tf.get(qt, 0)
            if f == 0:
                continue
            idf = math.log(1.0 + (n - df[qt] + 0.5) / (df[qt] + 0.5))
            s += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avgdl))
        if s > 0.0:
            scored.append((s, -idx, tid))
    scored.sort(reverse=True)
    return [tid for _, _, tid in scored[:limit]]


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    docs: list[tuple[str, list[str]]] = []
    for raw in sys.stdin:
        if not raw.strip():
            continue
        msg = json.loads(raw)
        op = msg.get("op")
        if op == "ingest":
            t0 = time.perf_counter()
            docs = [(str(t["turn_id"]), _tokens(str(t.get("text", "")))) for t in msg["turns"]]
            ms = (time.perf_counter() - t0) * 1000.0
            sys.stdout.write(json.dumps({
                "ok": True, "version": "gmes-bm25-1a-1.0", "ingest_ms": round(ms, 3),
                "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0,
            }) + "\n")
            sys.stdout.flush()
        elif op == "query":
            t0 = time.perf_counter()
            ranked = _bm25_rank(docs, str(msg.get("question", "")), int(msg.get("max_items", 10)))
            ms = (time.perf_counter() - t0) * 1000.0
            sys.stdout.write(json.dumps({
                "ok": True, "ranked_turn_ids": ranked, "search_ms": round(ms, 3),
                "search_llm_tokens": 0, "search_usd": 0.0,
            }) + "\n")
            sys.stdout.flush()
        elif op == "close":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
