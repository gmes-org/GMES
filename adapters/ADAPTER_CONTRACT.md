# GMES v1.0 Adapter Contract

Every memory system connects to GMES in **user-space** (outside the `<= 2,000` LOC audited `gmes/` microkernel) as an isolated child process communicating via **newline-delimited JSON (JSONL)** over UTF-8 `stdin` and `stdout`. Diagnostic logs MUST go to `stderr` only (continuously drained by the kernel to prevent pipe-buffer deadlocks).

This contract is language-agnostic (Python, Go, Rust, Node.js, or compiled binary) and enforces **physical two-stage causal isolation** so the memory system never receives the test query or query timestamp before ingestion completes.

```mermaid
sequenceDiagram
    participant K as GMES Microkernel (gmes/runner.py)
    participant A as User-Space Adapter Process
    alt Stage 1A: Single-Shot Ingest (Default)
        K->>A: {"op":"ingest","track":"1A|1B|2","turns":[...]}
        Note right of K: No question, no query_date, no case_id
        A-->>K: {"ok":true,"version":"...","ingest_ms":14.2,"ingest_usd":0.0}
    else Stage 1B: Streaming Batched Ingest (--ingest-batch-size N, BEAM 1M-10M)
        loop Chunks of <= N turns (still zero question / query_date / case_id)
            K->>A: {"op":"ingest_batch","track":"1A|1B|2","batch_index":0,"turns":[...]}
            A-->>K: {"ok":true,"ingest_ms":2.1,"ingest_usd":0.0}
        end
        K->>A: {"op":"ingest_done","track":"1A|1B|2","total_batches":K,"total_turns":T}
        A-->>K: {"ok":true,"version":"...","ingest_ms":4.5,"ingest_usd":0.0}
    end
    alt Track 1A (Turn Ranking)
        K->>A: Line 2: {"op":"query","question":"...","query_date":"...","max_items":10,"max_bytes":16000}
        A-->>K: Line 2: {"ok":true,"ranked_turn_ids":["s000t000",...],"search_ms":1.8}
    else Track 1B (Native Context)
        K->>A: Line 2: {"op":"query","question":"...","query_date":"...","max_bytes":16000}
        A-->>K: Line 2: {"ok":true,"items":[{"text":"...","session":"s000","date":"...","kind":"user"}],"search_ms":2.4}
    else Track 2 (Bounded Active Memory)
        K->>A: {"op":"list_tools"}
        A-->>K: {"ok":true,"tools":[{"name":"search","description":"..."}]}
        loop Up to max_turns / max_tool_calls / max_active_bytes
            K->>A: {"op":"tool_call","tool":"search","arguments":{...},"query_date":"..."}
            A-->>K: {"ok":true,"items":[...],"tool_ms":1.1}
        end
    end
    K->>A: {"op":"close"}
    A-->>K: Exit 0
```

---

## Stage 1: Ingestion (All Tracks)

The runner spawns one fresh process per case and writes one JSON object on line 1 of `stdin`:

```json
{
  "op": "ingest",
  "track": "1A",
  "turns": [
    {
      "turn_id": "s000t000",
      "session": "s000",
      "date": "2023-05-20T08:34:00Z",
      "date_raw": "2023/05/20 (Sat) 08:34",
      "role": "user",
      "text": "My bicycle is bright purple."
    }
  ]
}
```

Notice what is **physically absent** from Stage 1: `question`, `query_date`, `case_id`, dataset name, and category labels.

The adapter ingests all turns until fully searchable (including any background consolidation or indexing), then flushes one JSON line to `stdout`:

```json
{
  "ok": true,
  "version": "my-engine-1.0.0",
  "ingest_ms": 14.2,
  "ingest_llm_tokens": 0,
  "ingest_embedding_calls": 0,
  "ingest_usd": 0.0
}
```

### Streaming Batched Ingestion (`--ingest-batch-size N`)

For ultra-long histories (`BEAM 1M` to `BEAM 10M`), passing `--ingest-batch-size N` (`N >= 1`) to `gmes run` streams turns incrementally in fixed-size chunks instead of one giant JSON line, keeping adapter memory bounded while preserving physical causal isolation (still zero `question`, `query_date`, or `case_id`):

```json
{"op": "ingest_batch", "track": "2", "batch_index": 0, "turns": [ ... up to N turns ... ]}
```

Adapter per-batch reply (all cost/latency counters are summed across batches plus `ingest_done`):

```json
{"ok": true, "ingest_ms": 2.1, "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0}
```

After the final batch, the kernel sends:

```json
{"op": "ingest_done", "track": "2", "total_batches": 4, "total_turns": 1000}
```

Adapter finalization reply (MUST include non-empty `"version"`):

```json
{"ok": true, "version": "my-engine-1.0.0", "ingest_ms": 3.4, "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0}
```

Single-shot `ingest` remains the default when `--ingest-batch-size 0` (omitted), preserving 100% backwards compatibility with Milestone 1 adapters.

---

## Stage 2A: Passive Single-Turn Query (Track 1A and Track 1B)

After receiving Stage 1 `ok: true`, the runner sends line 2 on `stdin`:

```json
{
  "op": "query",
  "question": "What color is my bicycle?",
  "query_date": "2023-05-30T22:17:00Z",
  "query_date_raw": "2023/05/30 (Tue) 22:17",
  "max_items": 10,
  "max_bytes": 16000
}
```

### Track 1A Response (Passive Turn Ranking)
Return at most `max_items` unique canonical `turn_id` values from Stage 1, ordered best first:

```json
{
  "ok": true,
  "ranked_turn_ids": ["s000t000"],
  "search_ms": 1.8,
  "search_llm_tokens": 0,
  "search_usd": 0.0
}
```

### Track 1B Response (Passive Native Context)
Return an ordered list of system-assembled evidence `items`. The runner formats each item as `[session | date | kind] text\n` and enforces the hard `max_bytes` UTF-8 ceiling inclusive of headers:

```json
{
  "ok": true,
  "items": [
    {
      "text": "user: My bicycle is bright purple.",
      "session": "s000",
      "date": "2023-05-20T08:34:00Z",
      "kind": "user"
    }
  ],
  "search_ms": 2.4,
  "search_llm_tokens": 0,
  "search_usd": 0.0
}
```

---

## Stage 2B: Bounded Active Memory (Track 2)

After Stage 1 `ok: true`, the runner sends:

```json
{"op": "list_tools"}
```

The adapter replies with its read-only memory tool catalog (at most `16` tools, `<= 4,096` UTF-8 bytes serialized to prevent haystack smuggling, clean unique tool names; if `read_only` is included it MUST be `true` or the kernel fails the case with `tool_violation`):

```json
{
  "ok": true,
  "tools": [
    {"name": "search", "read_only": true, "description": "Search ingested memory by keywords"},
    {"name": "timeline", "read_only": true, "description": "Return chronological session headers"},
    {"name": "inspect_session", "read_only": true, "description": "Read turns from one session ID"}
  ]
}
```

The runner then executes bounded read-only tool rounds (default `max_turns <= 6`, `max_tool_calls <= 12`, `max_cumulative_memory_bytes <= 24000`). When `--reader-backend` is passed to `gmes run --track 2`, the cohort-locked reader interactively drives each turn under strict native-tool sterility (emitting JSON `tool_call` or `answer` actions validated against the declared allowlist) and directly writes `outputs.jsonl`, `reader_profile.json`, `answers.json`, and `receipt.json` ready for `gmes blind`:

```json
{
  "op": "tool_call",
  "tool": "search",
  "arguments": {"query": "bicycle color", "limit": 5},
  "query_date": "2023-05-30T22:17:00Z"
}
```

Adapter reply:

```json
{
  "ok": true,
  "items": [
    {"text": "My bicycle is bright purple.", "session": "s000", "date": "2023-05-20T08:34:00Z", "kind": "user"}
  ],
  "tool_ms": 1.1,
  "tool_llm_tokens": 0,
  "tool_usd": 0.0
}
```

Finally, the runner sends `{"op": "close"}` and closes `stdin`. The adapter should dispose of temporary per-case storage and exit `0`.
