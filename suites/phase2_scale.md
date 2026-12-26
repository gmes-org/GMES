# Phase 2 Scale & Multi-Benchmark Stress Suites

Phase 2 extends the identical GMES v1.0 black-box protocol beyond 48-session chat histories to cover diverse conversational, agent-trajectory, and multi-million-token scaling benchmarks:

1. **`LoCoMo` (Multi-Session Conversational Memory):** Evaluates long-horizon multi-session dialog recall, temporal ordering, event summarization, and Category 5 adversarial unanswerable prompts (`_abs`) under strict 16,000-byte context ceilings.
2. **`LongMemEval-M` (500 Sessions, ~1.2M Tokens/Scope):** Stress-tests multi-session retrieval precision, ingest latency, and memory-context Pareto efficiency on Track 1B and Track 2.
3. **`LongMemEval-V2` (Agent Execution Trajectories):** Stress-tests static/dynamic environment tracking and procedural recall over real tool execution logs using the `system` and `tool` turn roles under Track 1B and Track 2, paired with deterministic state verification grading.
4. **`BEAM` (1M to 10M Token Scale):** Stress-tests event ordering, multi-session reasoning, thematic summarization, and temporal reasoning across 1M- to 10M-token histories where flat chunk retrieval saturates.

## Implemented Converters, Graders & Streaming Support (Milestone 2)

All converters and grader plugins live cleanly in **user-space** under [`plugins/`](../plugins/README.md) outside the `<= 2,000` LOC audited `gmes/` microkernel:

- **Schema (`gmes.envelope.v1`):** `schemas/case_envelope.schema.json` supports all five suites natively via unbounded positional IDs (`^s[0-9]{3,}$`, `^s[0-9]{3,}t[0-9]{3,}$`) and all four canonical turn roles (`user`, `assistant`, `system`, `tool`).
- **`LongMemEval-S` & `LongMemEval-M` (Built-In Kernel):** `gmes prepare --dataset longmemeval-s` + `gmes export --suite suites/phase1_core_lmes.json` (and direct `gmes export --source <longmemeval_m_cleaned.json>`).
- **`LoCoMo` (`plugins/converters/locomo.py`):** `python -m gmes convert --suite locomo --source <locomo10.json> --cohort <id> --out <out.jsonl>`.
- **`LongMemEval-V2` (`plugins/converters/longmemeval_v2.py` + `plugins/graders/deterministic_v2.py`):** `python -m gmes convert --suite longmemeval-v2 --source <lme_v2.jsonl> --cohort <id> --out <out.jsonl>` and pluggable blind grading via `python -m gmes grade --blind <dir> --grader-plugin plugins/graders/deterministic_v2.py`.
- **`BEAM` 1M to 10M (`plugins/converters/beam.py` + Streaming Stage 1 Ingest):** Memory-bounded streaming conversion (`python -m gmes convert --suite beam --source <beam_10m.jsonl> --cohort <id> --out <out.jsonl>`) paired with chunked Stage 1 ingestion (`python -m gmes run --ingest-batch-size 250 ...`) to avoid single-line JSONL memory pressure while preserving physical causal isolation.

Concrete frozen Phase 2 confirmatory suite manifests (`phase2_*.json`) will be pinned jointly once founding co-maintainers lock Phase 1.
