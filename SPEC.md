# GMES v1.0 Specification (General Memory Evaluation Standard)

- **Version:** `gmes-v1.0` (Incubation Draft)
- **Canonical Specification URI:** `https://gmes.org/spec/v1`
- **Schema Namespace:** `https://gmes.org/schemas/v1/`
- **Reference Runner:** `gmes/` (Python 3.10+ stdlib, CI-capped at `<= 1,200` total physical lines)

This document defines the normative rules required for a run, adapter, blind review, or published comparison to claim **GMES v1.0 compliance**.

---

## 1. Normative Terminology

The keywords **MUST**, **MUST NOT**, **REQUIRED**, **SHOULD**, and **MAY** in this document are to be interpreted as described in RFC 2119.

---

## 2. Core Design Axioms

1. **Minimal Audit Surface:** The core reference runner (`gmes/*.py`) MUST remain dependency-free (Python 3.10+ standard library only) and MUST NOT exceed `1,200` total physical lines. CI MUST fail on any commit that exceeds this ceiling unless ratified by a formal governance RFC.
2. **Black-Box Interface Parity:** GMES standardizes chronological input envelopes and output resource ceilings. It MUST NOT prescribe internal storage engines, indexing structures, or whether a system uses verbatim excerpts, knowledge graphs, summaries, or learned skills.
3. **Physical Causal Isolation:** Adapters MUST NOT receive the test `question`, `query_date`, or `case_id` before ingestion completes. The reference runner enforces this physically via two-stage JSONL IPC.
4. **Zero Unilateral Grading:** Confirmatory claims MUST be backed by sealed blind cross-lab grading with cryptographic pre-commitments (`commit.json`) published prior to unsealing `key.private.json`.
5. **Statistical Honesty:** Exploratory cohorts (`N < 200` or public development cohorts) MUST be labeled `confirmatory: false` and MUST NOT publish ordinal rank ladders (`#1`, `#2`, ...). Confirmatory multi-system boards MUST group statistically indistinguishable entries into shared equivalence tiers.

---

## 3. Input Envelope & Anti-Leakage Rules

Every exported case in `cohort.jsonl` MUST validate against `schemas/case_envelope.schema.json`:

- **Blind Aliases:** Original session identifiers (which may encode gold markers such as `answer_` prefixes) MUST be replaced with sequential positional aliases (`s000`, `s001`, ...). Turn identifiers MUST take the form `s000t000`.
- **Stripped Metadata:** Dataset names, original benchmark question IDs, category labels, gold abstention labels (`is_abstention`), and gold answers MUST NOT appear in `cohort.jsonl` or any payload delivered to an adapter; gold labels stay strictly inside `*.gold.private.json`.
- **Canonical Timestamps:** Every turn carries both normalized UTC ISO-8601 `date` (`YYYY-MM-DDTHH:MM:SSZ`) and original `date_raw`. The Stage 2 query message carries `query_date` and `query_date_raw`.
- **Zero Dataset-Name Routing:** Adapters MUST execute one uniform version and configuration across all cases in a cohort. Per-question query rewrites, manual date-filter substitutions, or dataset-specific code branches invalidate compliance.
- **Prior-Exposure Union Exclusion:** Before freezing a confirmatory cohort (`N >= 200`), every participating lab MUST submit its list of previously inspected dataset IDs (including all public pilot IDs such as `recall-relay-50-v1`). The union of all declared IDs MUST be excluded prior to deterministic SHA-256 sorting and stratified sampling.
- **Abstention Cases (`_abs`):** Confirmatory cohorts MUST include unanswerable/abstention cases (`is_abstention: true`) evaluated under a pre-registered binary rule (Section 8).

---

## 4. Three Strictly Separated Tracks

Results from different tracks MUST NEVER be merged into a single comparison table or leaderboard column.

### 4.1 Track 1A: Passive Turn Ranking
- **Adapter Output:** `ranked_turn_ids`, an ordered list of at most `K` unique canonical turn IDs (`default K = 10`, strictly drawn from the ingested turns).
- **Packing:** The runner formats each selected turn identically as:
  `[s000 | 2023-05-20T08:34:00Z | user] <text>\n`
  stopping at `<= 16,000` UTF-8 bytes (with UTF-8 rune-safe truncation if a final item crosses the boundary).
- **Tool Calls:** `0` reader tool calls.

### 4.2 Track 1B: Passive Native Context
- **Adapter Output:** `items`, an ordered list of system-assembled evidence objects `{"text": str, "session": str | null, "date": str | null, "kind": str | null}`.
- **Packing:** The runner formats each item identically using the `[session | date | kind]` header and enforces a hard outer wire ceiling of **`<= 16,000` UTF-8 bytes inclusive of headers** (plus an optional pinned tokenizer token cap if declared by the suite). Truncation uses UTF-8 rune-safe word-boundary snapping and records `budget_truncated_bytes` in the run receipt.
- **Tool Calls:** `0` reader tool calls.

### 4.3 Track 2: Bounded Active Memory
- **Interaction:** After Stage 1 ingestion completes, Stage 2 executes bounded read-only tool calls over JSONL (`list_tools` -> repeated `tool_call`). In Milestone 1, the zero-dependency reference runner executes a deterministic read-only tool driver (validating declared tool catalogs, call caps, and strict cumulative raw byte ceilings) before passing the bounded active evidence packet to the cohort-locked reader; Milestone 2 adds interactive reader-driven multi-turn tool dispatch over the exact same JSONL adapter contract.
- **Hard Ceilings (defaults; suite-configurable via CLI):**
  - `max_turns <= 6`
  - `max_tool_calls <= 12`
  - `max_cumulative_memory_bytes <= 24,000` UTF-8 bytes across all raw formatted tool responses combined.
- **Enforcement:** Exceeding any ceiling (measured on raw formatted item bytes before truncation) or invoking an undeclared tool MUST terminate the case and record `tool_violation` or `budget_violation` in the intent-to-treat disposition ledger.

---

## 5. Physical Two-Stage JSONL Subprocess Contract

The runner spawns a fresh isolated subprocess per case (no cross-case mutable state unless a sequential suite explicitly declares stateful mode):

1. **Stage 1 (Ingest):** Runner writes one JSON line to adapter `stdin`:
   `{"op": "ingest", "track": "1A", "turns": [...]}`
   Adapter ingests all turns until index/summaries are fully searchable, then writes one JSON line to `stdout`:
   `{"ok": true, "version": "...", "ingest_ms": 12.4, "ingest_llm_tokens": 0, "ingest_embedding_calls": 0, "ingest_usd": 0.0}`
2. **Stage 2 (Query or Active Tool Loop):**
   - For Track 1A / 1B, runner writes:
     `{"op": "query", "question": "...", "query_date": "...", "query_date_raw": "...", "max_items": 10, "max_bytes": 16000}`
     Adapter writes one JSON line with `ranked_turn_ids` (Track 1A) or `items` (Track 1B) plus `search_ms`, `search_llm_tokens`, and `search_usd`.
   - For Track 2, runner writes `{"op": "list_tools"}`, executes bounded `{"op": "tool_call", ...}` rounds, and closes `stdin` after sending `{"op": "close"}`.
3. **Failure Handling:** Non-zero exit codes, malformed JSON, unknown turn IDs, or timeouts MUST NOT be silently dropped; they MUST be recorded under the corresponding disposition bucket (`timeout`, `transport_error`, `budget_violation`, or `tool_violation`).

---

## 6. Cohort-Locked Reader Profiles

GMES is reader-agnostic and provider-neutral. Supported backends include `openrouter`, `ollama`, `agy` (Antigravity CLI), `openai_compat`, and `mock` (offline testing).

Within any paired comparison or cohort leaderboard:
- Every compared system MUST run with the exact same `reader_profile_sha256` (covering backend, model ID, provider routing, temperature, max output tokens, reasoning setting, and frozen prompt template `gmes-v1`).
- Every reader response MUST preserve `stop_reason`, `prompt_tokens`, `output_tokens`, `read_usd`, and `context_bytes`.
- Truncated completions (`stop_reason == "length"` / max tokens hit) MUST be tagged `truncated_max_tokens` rather than silently treated as normal answers.

---

## 7. Lifecycle Cost, Latency & Hardware Calibration Anchor

Every `run_receipt.json` MUST validate against `schemas/run_receipt.schema.json` and disclose:

1. **Extractor Tier (`extractor_tier`):** One of `zero_llm`, `standard_pinned_llm`, or `native_custom_llm`.
2. **Metered AI Cost:** Per-case and total `ingest_usd`, `read_usd`, `total_usd`, plus token totals (`ingest_llm_tokens`, `search_llm_tokens`, `reader_prompt_tokens`, `reader_output_tokens`). Estimated or residual-bill amounts MUST set `"cost_metered": false` and are ineligible for verified cost-efficiency badges.
3. **End-to-End Latency:** Median `ingest_ms`, median `search_ms`, and mandatory median end-to-end memory latency `median(ingest_ms + search_ms)` so lazy-vs-eager indexing strategies cannot distort headline visuals.
4. **Hardware Calibration Anchor (`calibration_anchor_ms`):** Before or alongside every run, the runner executes a deterministic stdlib BM25 + SQLite FTS5 micro-benchmark on the exact same machine and concurrency (`jobs`), recording `calibration_anchor_ms` alongside OS, CPU architecture, Python version, and worker count.

---

## 8. Strict Disposition Accounting & Scoring Rules

Every assigned case in `N_assigned` MUST be assigned to exactly one of the following 10 intent-to-treat (ITT) buckets:

| Bucket | Meaning | Counts as Correct? |
| :--- | :--- | :--- |
| `scored_correct` | Answerable case with all essential facts accurate and consistent | Yes |
| `scored_incorrect` | Answerable case missing an essential fact, contradictory, or wrong order | No |
| `abstained_correct` | Unanswerable (`_abs`) case where reader explicitly declines without fabricating | Yes |
| `abstained_false_positive` | Unanswerable (`_abs`) case where reader hallucinates a specific answer | No |
| `abstained_missed` | Answerable case where reader wrongly answers `"unknown"` / declines | No |
| `timeout` | Adapter or reader exceeded configured timeout ceiling | No |
| `transport_error` | Network, API, or subprocess crash failure | No |
| `truncated_max_tokens` | Reader output terminated by max-token cutoff before finishing answer | No |
| `budget_violation` | Adapter violated Track 1A/1B/2 strict item, byte, or token contract | No |
| `tool_violation` | Reader or adapter executed an unauthorized or excess tool call | No |

**Intent-to-Treat Accuracy:**
`itt_accuracy = (scored_correct + abstained_correct) / N_assigned`

Every error bucket remains in `N_assigned`. Reports MUST also publish `N_paired` (cases with valid non-error completions across both systems in a pair).

---

## 9. Sealed Blind Cross-Grading & Pre-Commitment

1. **Cryptographic Permutation:** `gmes blind` shuffles case order and independently permutes system labels (`A`, `B`, ..., `H`) per case using `random.SystemRandom`, writing `blind_packet.json` and withholding `key.private.json`.
2. **Trace-Free Independence:** Graders MUST NOT have viewed per-question retrieval traces or system-identified answers prior to submitting their verdicts.
3. **SHA-256 Pre-Commitment:** Each independent lab computes `gmes commit` to publish `verdict_sha256` alongside `packet_sha256` BEFORE any other lab's verdicts or `key.private.json` are revealed.
4. **Reconciliation & Agreement:** When two or more independent graders mark the same `blind_packet.json`, `gmes grade` verifies every pre-commitment hash, computes raw agreement rate and Cohen's kappa, lists every item requiring adjudication, and outputs unblinded per-system dispositions only after reconciliation is complete.

---

## 10. Statistical Reporting & Equivalence Tiers

`gmes stats` MUST emit both `report.json` (matching `schemas/report.schema.json`) and `report.md` containing:

1. Per-system ITT accuracy and 95% Wilson score confidence interval.
2. For every ordered pair `(A, B)`:
   - Full ITT paired 2x2 contingency table (`both`, `a_only`, `b_only`, `neither`) across all `N_assigned` cases (error dispositions scored false so broken systems cannot earn Tier 1 equivalence), plus dual-valid `N_paired` count.
   - Exact two-sided binomial McNemar `p`-value computed directly via exact arbitrary-precision binomial tail probabilities (zero SciPy dependency, zero float overflow).
   - 95% paired difference confidence interval (Newcombe-Wilson Method 10 paired score interval) published in both `report.json` and `report.md`.
   - Holm-Bonferroni family-wise adjusted `p`-value across all pairwise tests on multi-system boards.
3. **Confirmatory Gate & Equivalence Tiers:** `confirmatory: true` requires ALL of: `N_assigned >= 200`, `abs_count > 0`, `>= 2` distinct independent `grader_lab`s with verified SHA-256 pre-commitments for every grader, and `--unseen-verified`. A system starts a new equivalence tier whenever its Holm-adjusted McNemar `p < 0.05` against any system in the current tier.

---

## 11. Self-Contained Submission Verification

Every published entry under `submissions/<cohort_id>/<track>/<slug>/` MUST contain:
- `entry.json` (system metadata, version, extractor tier, reproducible command, prior exposure statement)
- `receipt.json` (validating against `schemas/run_receipt.schema.json`)
- `answers.json` (all `N_assigned` responses with per-case `stop_reason`, token counts, context bytes, and `read_usd`)
- `verdict_commits/` or pointer to the verified cohort blind grading package

`python -m gmes validate --repo .` MUST pass cleanly in CI on every pull request.
