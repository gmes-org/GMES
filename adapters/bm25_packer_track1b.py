#!/usr/bin/env python3
"""GMES Track 1B zero-dependency session-diverse BM25 packer reference baseline."""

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


def _pack_diverse(turns: list[dict], docs: list[list[str]], query: str, max_bytes: int, max_items: int = 0) -> list[dict]:
    q_terms = list(dict.fromkeys(_tokens(query)))
    n = len(turns)
    if n == 0 or not q_terms:
        return []
    avgdl = sum(len(d) for d in docs) / n or 1.0
    df: Counter[str] = Counter()
    for d in docs:
        for t in set(d):
            df[t] += 1
    scored: list[tuple[float, int]] = []
    for idx, toks in enumerate(docs):
        tf = Counter(toks)
        dl = len(toks)
        s = 0.0
        for qt in q_terms:
            f = tf.get(qt, 0)
            if f:
                idf = math.log(1.0 + (n - df[qt] + 0.5) / (df[qt] + 0.5))
                s += idf * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * dl / avgdl))
        if s > 0.0:
            scored.append((s, -idx))
    scored.sort(reverse=True)

    # Two-pass session-diverse selection (cap 2 turns per session first, then backfill) within max_bytes.
    chosen: list[int] = []
    used_bytes = 0
    sess_counts: Counter[str] = Counter()
    for cap in (2, 100):
        for _, neg_idx in scored:
            idx = -neg_idx
            if idx in chosen:
                continue
            t = turns[idx]
            sess = str(t.get("session") or "")
            if sess_counts[sess] >= cap:
                continue
            est = len(f"[{sess} | {t.get('date', '')} | {t.get('role', 'user')}] {t.get('text', '')}\n".encode("utf-8"))
            if used_bytes + est > max_bytes and chosen:
                continue
            chosen.append(idx)
            sess_counts[sess] += 1
            used_bytes += est
            if used_bytes >= max_bytes or (max_items > 0 and len(chosen) >= max_items):
                break
        if used_bytes >= max_bytes or (max_items > 0 and len(chosen) >= max_items):
            break

    return [
        {"text": turns[i]["text"], "session": turns[i]["session"], "date": turns[i]["date"], "kind": turns[i]["role"]}
        for i in chosen
    ]


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    max_items = 0
    if len(sys.argv) >= 3 and sys.argv[1] == "--max-items":
        max_items = max(0, int(sys.argv[2]))
    turns: list[dict] = []
    docs: list[list[str]] = []
    for raw in sys.stdin:
        if not raw.strip():
            continue
        msg = json.loads(raw)
        op = msg.get("op")
        if op == "ingest":
            t0 = time.perf_counter()
            turns = list(msg["turns"])
            docs = [_tokens(str(t.get("text", ""))) for t in turns]
            ms = (time.perf_counter() - t0) * 1000.0
            ver = f"gmes-bm25-packer-1b-top{max_items}-1.0" if max_items > 0 else "gmes-bm25-packer-1b-1.0"
            sys.stdout.write(json.dumps({
                "ok": True, "version": ver, "ingest_ms": round(ms, 3),
                "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0,
            }) + "\n")
            sys.stdout.flush()
        elif op == "query":
            t0 = time.perf_counter()
            items = _pack_diverse(turns, docs, str(msg.get("question", "")), int(msg.get("max_bytes", 16000)), max_items=max_items)
            ms = (time.perf_counter() - t0) * 1000.0
            sys.stdout.write(json.dumps({
                "ok": True, "items": items, "search_ms": round(ms, 3),
                "search_llm_tokens": 0, "search_usd": 0.0,
            }) + "\n")
            sys.stdout.flush()
        elif op == "close":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
