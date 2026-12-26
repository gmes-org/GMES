# Phase 2 Scale & Multi-Benchmark Stress Suites (Co-Design Stub)

Phase 2 extends the identical GMES v1.0 black-box protocol beyond 48-session chat histories to cover diverse conversational, agent-trajectory, and multi-million-token scaling benchmarks:

1. **`LoCoMo` (Multi-Session Conversational Memory):** Evaluates long-horizon multi-session dialog recall, temporal ordering, event summarization, and adversarial unanswerable prompts under strict 16,000-byte context ceilings.
2. **`LongMemEval-M` (500 Sessions, ~1.2M Tokens/Scope):** Stress-tests multi-session retrieval precision, ingest latency, and memory-context Pareto efficiency on Track 1B and Track 2.
3. **`LongMemEval-V2` (Agent Execution Trajectories):** Stress-tests static/dynamic environment tracking and procedural recall over real tool execution logs using the `system` and `tool` turn roles under Track 1B and Track 2.
4. **`BEAM` (1M to 10M Token Scale):** Stress-tests event ordering, multi-session reasoning, thematic summarization, and temporal reasoning across 1M- to 10M-token histories where flat chunk retrieval saturates.

## Schema Compatibility vs. Runtime Roadmap

- **Schema Ready Today (`gmes.envelope.v1`):** `schemas/case_envelope.schema.json` is dataset-agnostic and already supports all four suites via unbounded positional session and turn IDs (`^s[0-9]{3,}$`, `^s[0-9]{3,}t[0-9]{3,}$`) and all four canonical turn roles (`user`, `assistant`, `system`, `tool`).
- **Milestone 1+ (Built-In Today):** `gmes export` natively ingests LongMemEval JSON format (`LongMemEval-S` via `gmes prepare --dataset longmemeval-s` + `gmes export`, and `LongMemEval-M` directly via `gmes export --source <longmemeval_m_cleaned.json>`).
- **Phase 2 / Milestone 2 (Converters & 10M Streaming Ingest):** Adds external dataset converters for `LoCoMo`, `LongMemEval-V2`, and `BEAM`, plus streaming batched Stage 1 ingestion (`ingest_batch` / `ingest_done`) over the JSONL subprocess IPC contract so 1M- to 10M-token histories stream incrementally without single-line JSONL memory pressure while preserving physical causal isolation.

Concrete suite JSON manifests (`phase2_*.json`) will be frozen jointly once founding co-maintainers lock Phase 1.
