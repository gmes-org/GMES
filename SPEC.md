# GMES v1.0 Specification (General Memory Evaluation Standard)

- **Version:** `gmes-v1.0` (Milestone 2)
- **Canonical Specification URI:** `https://gmes.dev/spec/v1`
- **Canonical Repository:** `https://github.com/gmes-org/gmes` (neutral GitHub organization: `https://github.com/gmes-org`)
- **Schema Namespace:** `https://gmes.dev/schemas/v1/`
- **Audited Microkernel:** `gmes/` (Python 3.10+ stdlib only, CI-capped at `<= 2,000` total physical lines)

This document defines the normative rules required for a run, adapter, blind review, or published comparison to claim **GMES v1.0 compliance**.

---

## 1. Normative Terminology

The keywords **MUST**, **MUST NOT**, **REQUIRED**, **SHOULD**, and **MAY** in this document are to be interpreted as described in RFC 2119.

---

## 2. Core Design Axioms & Microkernel Boundary

1. **Minimal Audited Microkernel (`<= 2,000` LOC):** The core verification kernel (`gmes/**/*.py`) MUST remain dependency-free (Python 3.10+ standard library only, AST-verified in CI) and MUST NOT exceed `2,000` total physical lines. CI MUST fail on any commit exceeding this ceiling unless ratified by a formal governance RFC.
2. **User-Space Adapters & Plugins:** Memory system `adapters/`, optional `plugins/` (vendor wrappers, plotting utilities, custom exporters), benchmark `suites/`, and `submissions/` live outside `gmes/` and are NOT constrained by the `2,000`-line kernel cap.
3. **Black-Box Interface Parity:** GMES standardizes chronological input envelopes and output resource ceilings. It MUST NOT prescribe internal storage engines, indexing structures, or whether a system uses verbatim excerpts, knowledge graphs, summaries, or learned skills.
4. **Physical Causal Isolation:** Adapters MUST NOT receive the test `question`, `query_date`, or `case_id` before ingestion completes. The reference kernel enforces this physically via two-stage JSONL IPC.
5. **Zero Unilateral Grading:** Confirmatory claims MUST be backed by sealed blind cross-lab grading (`>= 2` distinct independent labs) with SHA-256 pre-commitments (`commit.json`) published prior to unsealing `key.private.json`.
6. **Statistical Honesty:** Exploratory cohorts (`N < 200` or public development cohorts) MUST be labeled `confirmatory: false` and MUST NOT publish ordinal rank ladders (`#1`, `#2`, ...). Confirmatory multi-system boards MUST group statistically indistinguishable entries into shared equivalence tiers.

---

## 3. Dataset Bootstrap, Input Envelope & Anti-Leakage Rules

- **Pinned Dataset Bootstrap:** `python -m gmes prepare` fetches pinned open datasets atomically into a temporary file, computes streaming SHA-256 digests, verifies exact digest equality before placing the file in `data/`, and reuses verified local files automatically.
- **Blind Aliases:** Every exported case in `cohort.jsonl` MUST validate against `schemas/case_envelope.schema.json`. Original session identifiers (which may encode gold markers such as `answer_` prefixes) MUST be replaced with sequential positional aliases (`s000`, `s001`, ...). Turn identifiers MUST take the form `s000t000`.
- **Stripped Metadata:** Dataset names, original benchmark question IDs, category labels, gold abstention labels (`is_abstention`), and gold answers MUST NOT appear in `cohort.jsonl` or any payload delivered to an adapter; gold labels stay strictly inside `*.gold.private.json`.
- **Canonical Timestamps:** Every turn carries both normalized UTC ISO-8601 `date` (`YYYY-MM-DDTHH:MM:SSZ`) and original `date_raw`. The Stage 2 query message carries `query_date` and `query_date_raw`.
- **Zero Dataset-Name Routing:** Adapters MUST execute one uniform version and configuration across all cases in a cohort. Per-question query rewrites, manual date-filter substitutions, or dataset-specific code branches invalidate compliance.
- **Prior-Exposure Union Exclusion:** Before freezing a confirmatory cohort (`N >= 200`), every participating lab MUST submit its list of previously inspected dataset IDs (including all public pilot IDs such as `recall-relay-50-v1`) via repeatable `--exclude-file` flags (or `--exclude`). The union of all declared IDs MUST be excluded prior to deterministic SHA-256 sorting and stratified sampling. The exported `*.manifest.json` records order-invariant per-lab `exclusion_sources` (`lab`, `file`, `count`, `file_sha256`, `ids_sha256`), aggregate `category_counts`, `exclusions_sha256`, and self-signed `manifest_sha256` (verified fail-closed by `gmes run`). Passing `--suite suites/phase1_core_lmes.json` enforces exact source SHA-256 matching, `N >= 200`, `_abs` quota, and distinct multi-lab prior-exposure declarations.
- **Abstention Cases (`_abs`):** Confirmatory cohorts MUST include unanswerable/abstention cases (`is_abstention: true` inside `gold.private.json`) evaluated under a pre-registered binary rule (Section 8).
- **Dataset-Agnostic Benchmark Compatibility (Informative):** Because `gmes.envelope.v1` uses unbounded positional IDs (`^s[0-9]{3,}$`, `^s[0-9]{3,}t[0-9]{3,}$`) and supports `user`, `assistant`, `system`, and `tool` roles, the same schema represents `LoCoMo`, `LongMemEval-S`, `LongMemEval-M`, `LongMemEval-V2` (agent trajectories), and `BEAM` (1M to 10M token scale). The reference runner ships built-in LongMemEval JSON export (`LongMemEval-S` and `LongMemEval-M`) plus user-space plugins under `plugins/converters/` (`locomo.py`, `longmemeval_v2.py`, streaming `beam.py`, invoked via `gmes convert`) and `plugins/graders/deterministic_v2.py` (invoked via `gmes grade --grader-plugin`), paired with streaming batched Stage 1 ingestion (`--ingest-batch-size`).

---

## 4. Three Strictly Separated Tracks

Results from different tracks MUST NEVER be merged into a single comparison table or leaderboard column.

### 4.1 Track 1A: Passive Turn Ranking
- **Adapter Output:** `ranked_turn_ids`, an ordered list of at most `K` unique canonical turn IDs (`default K = 10`, strictly drawn from the ingested turns).
- **Packing:** The kernel formats each selected turn identically as:
  `[s000 | 2023-05-20T08:34:00Z | user] <text>\n`
  using the same byte encoding as Tracks 1B and 2. Form the complete header and body first. Split on CRLF (one boundary) or LF, CR, VT, FF, FS, GS, RS, NEL, U+2028, or U+2029; do not add an empty segment for a final boundary. Join segments with LF and two ASCII spaces, append one LF, and encode as UTF-8 without Unicode normalization. Thus interior empty lines and leading whitespace inside a continuation are preserved; a single trailing separator is the record terminator. Charge all encoded bytes, including indentation, before
  stopping at `<= 16,000` UTF-8 bytes (with UTF-8 rune-safe and word-safe truncation if a final item crosses the boundary).
- **Tool Calls:** `0` reader tool calls.

### 4.2 Track 1B: Passive Native Context
- **Adapter Output:** `items`, an ordered list of system-assembled evidence objects `{"text": str, "session": str | null, "date": str | null, "kind": str | null}` (strictly rejecting unknown keys or non-string metadata).
- **Packing:** The kernel formats each item identically using the `[session | date | kind]` header and enforces a hard outer wire ceiling of **`<= 16,000` UTF-8 bytes inclusive of headers** (plus an optional pinned tokenizer cap if declared by the suite). Truncation uses UTF-8 rune-safe word-boundary snapping and records `budget_truncated_bytes` in the run receipt.
- **Tool Calls:** `0` reader tool calls.

### 4.3 Track 2: Bounded Active Memory
- **Interaction:** After Stage 1 ingestion completes, Stage 2 executes bounded read-only tool calls over JSONL (`list_tools` -> repeated `tool_call`). Every declared tool MUST be read-only (declaring `"read_only": false`, untrimmed/duplicate names fails with `tool_violation`, and the serialized `list_tools` catalog MUST NOT exceed `16` tools or `4,096` UTF-8 bytes or it fails with `budget_violation` to prevent haystack smuggling). In **interactive mode** (`gmes run --track 2 --reader-backend <backend>`), the cohort-locked reader iteratively chooses memory `tool_call` actions or a final grounded `answer` under strict native-tool sterility (native provider/CLI tools disabled and rejected; every requested tool validated against the adapter's `list_tools` allowlist) and emits `outputs.jsonl`, `reader_profile.json` (`prompt_version: "gmes-v1-track2.1"` plus hashed `track2_limits`), `answers.json`, and `receipt.json` directly for `gmes blind`. Omitting `--reader-backend` runs the deterministic read-only probe driver for adapter smoke testing.
- **Hard Ceilings (defaults; suite-configurable via CLI `--max-turns`, `--max-tool-calls`, `--max-active-bytes` / `--max-tool-bytes`):**
  - `max_turns <= 6`
  - `max_tool_calls <= 12`
  - `max_cumulative_memory_bytes <= 24,000` UTF-8 bytes across all raw formatted tool responses combined.
- **Enforcement:** Exceeding any ceiling (measured on raw formatted item bytes before truncation), invoking an undeclared or native tool, or requesting a tool call on the final turn MUST terminate the case and record `tool_violation` or `budget_violation` in the intent-to-treat disposition ledger.

---

## 5. Physical Two-Stage JSONL Subprocess Contract

```mermaid
sequenceDiagram
    participant R as GMES Kernel (runner.py)
    participant A as Isolated Adapter Subprocess
    Note over R,A: Fresh process per case (UTF-8 IPC, stderr drained continuously)
    R->>A: Stage 1 JSONL: {"op":"ingest",...} OR chunked {"op":"ingest_batch",...} + {"op":"ingest_done",...}
    Note right of R: Physically omits question, query_date, case_id, and gold labels
    A-->>R: {"ok":true,"version":"...","ingest_ms":12.4,"ingest_usd":0.0}
    alt Track 1A or Track 1B (Passive Single-Turn)
        R->>A: Stage 2A JSONL: {"op":"query","question":"...","query_date":"...","max_items":10,"max_bytes":16000}
        A-->>R: Track 1A ranked_turn_ids OR Track 1B items (<= 16,000 B w/ headers)
    else Track 2 (Bounded Active Memory)
        R->>A: Stage 2B JSONL: {"op":"list_tools"}
        A-->>R: {"ok":true,"tools":[{"name":"search",...}]}
        loop Bounded Turns (<= 6 turns, <= 12 calls, <= 24,000 raw bytes)
            R->>A: {"op":"tool_call","tool":"search","arguments":{...},"query_date":"..."}
            A-->>R: {"ok":true,"items":[...],"tool_ms":1.5}
        end
    end
    R->>A: {"op":"close"}
    A-->>R: Exit code 0 (non-zero exit recorded as transport_error)
```

Failure handling: Non-zero exit codes, malformed JSON, unknown turn IDs, unknown item keys, or timeouts MUST NOT be silently dropped; they MUST be recorded under `timeout`, `transport_error`, `budget_violation`, or `tool_violation`.

*Streaming Scaling Note:* Passing `--ingest-batch-size N` (`N >= 1`) switches Stage 1 to chunked `ingest_batch` + `ingest_done` messages while streaming `cohort.jsonl` line-by-line with bounded RAM (for 1M- to 10M-token histories such as `BEAM`), preserving 100% physical causal isolation and single-shot `ingest` backwards compatibility when omitted (`0`).

---

## 6. Cohort-Locked Reader Profiles

GMES is reader-agnostic and provider-neutral. Supported backends in the reference kernel are `openrouter`, `openai_compat`, `ollama`, `agy` (Antigravity headless CLI), and `mock` (offline testing).

Within any paired comparison or cohort leaderboard:
- Every compared system MUST run with the exact same `reader_profile_sha256` (covering backend, model ID, provider routing, temperature, max output tokens, `reasoning_effort`, permission denials for CLI readers, and frozen prompt template `gmes-v1`).
- OpenRouter and `openai_compat` profiles MAY declare `--reasoning-effort` (`none`, `minimal`, `low`, `medium`, `high`), forwarded as `reasoning: {"effort": ..., "exclude": true}` and hashed into `reader_profile_sha256`.
- The `agy` backend MUST run headless with `--disable-slash-commands`, explicit tool-denial `--settings`, `--input-format stream-json`, `--output-format stream-json`, scrubbed third-party API keys, model confirmation from the `init` event, and strict zero-tool auditing (recording `tool_violation` on any attempted tool step).
- Truncated completions (`stop_reason == "length"`) MUST be tagged `truncated_max_tokens`.

---

## 7. Lifecycle Cost, Latency & Hardware Calibration Anchor

Every `run_receipt.json` MUST validate against `schemas/run_receipt.schema.json` and disclose:

1. **Extractor Tier (`extractor_tier`):** One of `zero_llm`, `standard_pinned_llm`, or `native_custom_llm`.
2. **Metered AI Cost:** Per-case and total `ingest_usd`, `read_usd`, `total_usd`, plus token totals (`ingest_llm_tokens`, `search_llm_tokens`, `reader_prompt_tokens`, `reader_output_tokens`). Estimated or residual-bill amounts MUST set `"cost_metered": false` and are ineligible for verified cost-efficiency badges.
3. **End-to-End Latency:** Median `ingest_ms`, median `search_ms`, and mandatory median end-to-end memory latency `median(ingest_ms + search_ms)` so lazy-vs-eager indexing strategies cannot distort headline visuals.
4. **Hardware Calibration Anchor (`calibration_anchor_ms`):** Before executing a run, the kernel executes a deterministic stdlib SQLite FTS5 BM25 micro-benchmark on the exact same machine and concurrency (`jobs`), recording `calibration_anchor_ms` alongside OS, CPU architecture, Python version, and worker count.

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
| `transport_error` | Network, API, or subprocess crash / non-zero exit failure | No |
| `truncated_max_tokens` | Reader output terminated by max-token cutoff before finishing answer | No |
| `budget_violation` | Adapter violated Track 1A/1B/2 strict item, byte, or token contract | No |
| `tool_violation` | Reader or adapter executed an unauthorized or excess tool call | No |

**Intent-to-Treat Accuracy:** `itt_accuracy = (scored_correct + abstained_correct) / N_assigned`

---

## 9. Sealed Blind Cross-Grading & SHA-256 Pre-Commitment

```mermaid
sequenceDiagram
    participant C as Neutral Coordinator (gmes blind)
    participant LA as Independent Grader Lab A
    participant LB as Independent Grader Lab B
    participant S as Verification & Stats (gmes grade + stats)

    Note over C: Permutes item order and A..H labels per case via SystemRandom
    Note over C: Keeps key.private.json strictly withheld
    C->>LA: Publish blind_packet.json (zero system names or real IDs)
    C->>LB: Publish blind_packet.json (identical packet_sha256)
    LA->>S: Publish commit_a.json (SHA-256 of verdict_a.json BEFORE unsealing)
    LB->>S: Publish commit_b.json (SHA-256 of verdict_b.json BEFORE unsealing)
    Note over LA,LB: All pre-commitments locked before revealing verdicts or key
    LA->>S: Submit verdict_a.json (verified against commit_a.json)
    LB->>S: Submit verdict_b.json (verified against commit_b.json)
    C->>S: Unseal key.private.json
    S->>S: Verify commits, compute raw agreement & Cohen's kappa, lock unanimous cells
    S-->>C: Emit graded.json + report.json + report.md (10-bucket ITT + Exact McNemar)
```

1. **Trace-Free Independence:** Graders MUST NOT have viewed per-question retrieval traces or system-identified answers prior to submitting verdicts.
2. **Unanimous-Cell Lock:** Adjudication MAY ONLY resolve cells where independent graders disagreed; altering any unanimous cell MUST fail closed.

---

## 10. Statistical Reporting & Equivalence Tiers

`gmes stats` MUST emit both `report.json` (matching `schemas/report.schema.json`) and `report.md` containing:

1. Per-system ITT accuracy and 95% Wilson score confidence interval.
2. For every ordered pair `(A, B)`:
   - Full ITT paired 2x2 contingency table (`both`, `a_only`, `b_only`, `neither`) across all `N_assigned` cases (error dispositions scored false so broken systems cannot earn Tier 1 equivalence), plus dual-valid `N_paired` count.
   - Exact two-sided binomial McNemar `p`-value computed via arbitrary-precision exact binomial tail probabilities (zero SciPy dependency, zero float overflow).
   - 95% paired difference confidence interval (Newcombe-Wilson Method 10 paired score interval) published in both `report.json` and `report.md`.
   - Holm-Bonferroni family-wise adjusted `p`-value across all pairwise tests on multi-system boards.
3. **Confirmatory Gate & Equivalence Tiers:** `confirmatory: true` requires ALL of: `N_assigned >= 200`, `abs_count > 0`, `>= 2` distinct independent `grader_lab`s with verified SHA-256 pre-commitments for every grader, and `--unseen-verified`. A system starts a new equivalence tier whenever its Holm-adjusted McNemar `p < 0.05` against any system in the current tier.

---

## 11. Self-Contained Submission Verification

Every published entry under `submissions/<cohort_id>/<track>/<slug>/` MUST contain:
- `entry.json` (system metadata, version, extractor tier, reproducible command, boolean `prior_exposure_declared`)
- `receipt.json` (validating against `schemas/run_receipt.schema.json`)
- `answers.json` (all `N_assigned` responses with per-case `stop_reason`, token counts, context bytes, `read_usd`, and `disposition`)
- `verdict_commits/` (optional subdirectory of SHA-256 verdict pre-commitments) or pointer to the verified cohort blind grading package

`python -m gmes validate --repo .` MUST pass cleanly in CI on every pull request.
