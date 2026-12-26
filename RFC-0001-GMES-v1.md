# RFC-0001: General Memory Evaluation Standard (GMES v1)

- **Revision:** 0.2 (Updated following Recall Relay Standard v1, commit `175ba95`)
- **Status:** Draft Proposal for Multi-Lab Co-Design
- **Proposed Founding Co-Maintainers:** AtMem, Cognitum (LAM Lab), TACTICO (open to additional independent labs)
- **Neutral Home:** `https://gmes.dev` | **Neutral GitHub Org:** `https://github.com/gmes-org` (`gmes-org/gmes`, `gmes-org/gmes-web`, `gmes-org/brain`; private pre-launch pending co-maintainer alignment)
- **Format:** Open Neutral Specification + Audited Microkernel Reference Runner (`<= 2,000` kernel LOC, pure Python stdlib, CI-enforced) + User-Space Adapters/Plugins
- **Builds Upon:** `recall-relay` protocol v1 & Standard v1 (SHA-256 asset locking, 16,000-byte cross-architecture evidence ceiling, lifecycle AI-cost Pareto reporting, and sealed blind grading)

---

## 1. Purpose, Heritage & First Principles

Recent community efforts such as `recall-relay` Standard v1 proved three valuable principles:
1. A compact, single-file-auditable runner can verify dataset digests and evidence ceilings without heavyweight infrastructure.
2. Enforcing a single shared **16,000 UTF-8 byte evidence ceiling** lets verbatim provenance stores and AI-extracted memory systems compete on one reader without forcing a single internal representation.
3. Publishing **AI cost and latency alongside accuracy** exposes hidden compute tradeoffs that accuracy-only leaderboards conceal.

At the same time, real-world experience on Standard v1 surfaced six structural limitations that no single-vendor 50-question pilot can solve on its own:
- Mixing fixed-K raw-turn wrappers (10 turns) alongside unconstrained `top_k = 100` packed-context systems on one ranked table creates severe interface asymmetry.
- Post-hoc runtime monkey-patches (e.g., overriding library clocks) and manual per-question query rewrites undermine strict apples-to-apples reproducibility.
- `N = 50` public cohorts yield zero statistically significant pairwise separations (`p = 0.11` to `1.00`), suffer from public dev-set contamination, and omit abstention (`_abs`) safety tests.
- Single-vendor repo governance and unilateral single-model AI grading weaken external credibility, even when conducted in good faith.
- Plotting cross-machine `save_seconds` alone on a headline axis conflates lazy vs. eager indexing, differing hardware, and differing worker concurrency.
- Limiting evaluation to single-turn passive retrieval over ~48-session histories hides active tool-using architectures, million-token scaling collapse, governance/poisoning defense, and procedural skill persistence.

**GMES (General Memory Evaluation Standard)** is a **neutral, black-box, architecture-agnostic verification protocol** designed to preserve what `recall-relay` got right while resolving these six structural gaps so independent labs with fundamentally different memory primitives (verbatim provenance ledgers, bitemporal stores, knowledge graphs, compressed summaries, cognitive manifolds/skills, or active tool-using agents) can publish irrefutable side-by-side empirical evidence.

### Core Design Axioms
1. **Minimal Audited Microkernel (`<= 2,000` Kernel LOC):** The core verification kernel (`gmes/`) stays dependency-free (Python 3.10+ stdlib, AST-verified) and capped at `<= 2,000` total physical lines, enforced in CI, so any lab engineer can audit the entire verification engine cleanly without code-golfing, while external `adapters/` and optional `plugins/` live outside the kernel cap.
2. **No Architecture Lock-In:** GMES standardizes *inputs* (chronological turns/events, canonical timestamps, query, and query date) and *resource ceilings* (context budget, tool budget), never internal storage schemas or mandatory raw-turn output formats.
3. **Reader-Agnostic, Cohort-Locked:** Any supported reader backend (OpenRouter, local CLI such as `agy`, Ollama, or direct provider API) is valid, provided every system inside a compared cohort shares the exact same pinned `reader_profile_sha256`, prompt template, and decoding parameters.
4. **Zero Unilateral Grading:** Confirmatory cohorts use cryptographically blinded, multi-lab cross-grading (`>= 2` independent lab graders with published SHA-256 pre-commitments and inter-rater agreement) before keys are unsealed.
5. **No False Precision on Small Pilots:** Exploratory diagnostic runs (`N < 200` or public dev sets) are never published as ranked leaderboard ladders; official rankings require confirmatory cohorts (`N >= 200` unseen) and display statistical equivalence tiers alongside exact paired significance tests.

---

## 2. Strict Three-Track Separation

GMES defines **three strictly separated tracks** that may never be merged into one ranked column:

| Track | Name | What the Memory System Outputs | Fixed Ceiling | Who It Serves |
| :--- | :--- | :--- | :--- | :--- |
| **Track 1A** | **Passive Turn Ranking** | Ordered list of up to `K` canonical source turn IDs (default `K = 10`), formatted identically by the runner. | `<= 16,000` UTF-8 bytes (or pinned token cap), `0` reader tool calls. | Pure retrieval rankers and verbatim provenance stores (direct backward compatibility with `recall-relay` paired track). |
| **Track 1B** | **Passive Native Context** | Ordered list of system-assembled `items` (`text`, optional `session`, `date`, `kind`) such as MMR-diverse session packs, chronological timelines, graph facts, compressed summaries, or skill briefs. | Exact same `<= 16,000` UTF-8 bytes (or pinned token cap, e.g., `5,000` tokens) *including* runner item headers, `0` reader tool calls. | Separates *retrieval ranking* from *context assembly*, enabling verbatim session packers and non-verbatim (graph, summary, manifold/skill) systems to compete cleanly under identical budgets. |
| **Track 2** | **Bounded Active Memory** | Multi-turn reader interaction with the engine's read-only memory tools (e.g., search, timeline, inspect, summarize) via a minimal JSONL tool contract. | Fixed max turns / tool calls per query (e.g., `<= 6` turns, `<= 12` tool calls) and fixed cumulative injected memory byte cap (`<= 24,000 B`). | Agentic and tool-driven memory systems, reported strictly apart from single-turn passive tracks. |

---

## 3. Canonical Input Envelope, Physical Causal Isolation & Zero-Patch Rule

1. **Physical Two-Stage JSONL Isolation:** Stage 1 delivers only `{"op": "ingest", "track": ..., "turns": [...]}` over subprocess stdin. Only after ingestion acknowledges readiness does Stage 2 send `{"op": "query", "question": ..., "query_date": ...}`.
2. **Canonical Temporal Envelope:** Every exported case includes normalized UTC ISO-8601 and raw timestamps on every turn plus canonical `query_date` at search time, removing any need for runtime clock monkey-patching.
3. **Zero Per-Question Overrides:** One pinned engine version, one command, and one uniform configuration must execute across all cases in a cohort. Per-question query rewrites or selective post-hoc retries invalidate the entry.
4. **Self-Contained CI-Verified Submissions:** Every published entry MUST commit its complete `entry.json`, `receipt.json`, `answers.json`, and reproducible command inside `submissions/<cohort>/<track>/<slug>/`. CI refuses any leaderboard update not backed by verified submission artifacts.

---

## 4. Full Lifecycle Cost, Latency & Hardware Calibration

Every GMES `receipt.json` records **three metered axes** plus a **hardware calibration anchor**:

1. **Ingest Phase:** `ingest_wall_ms`, `ingest_llm_tokens`, `ingest_embedding_calls`, exact metered `ingest_usd`, and `extractor_tier` (`zero_llm`, `standard_pinned_llm`, or `native_custom_llm`).
2. **Query Phase:** `search_wall_ms`, `memory_context_bytes`, `reader_prompt_tokens`, `reader_output_tokens`, `read_usd`, `tool_calls`, and mandatory **End-to-End Memory Latency (`median(ingest_ms + search_ms)`)**.
3. **Hardware Calibration Anchor:** `gmes run` executes a deterministic stdlib BM25 + SQLite FTS5 micro-benchmark (`calibration_anchor_ms`) on the exact submission machine and worker count so cross-machine latencies remain interpretable.

---

## 5. Anti-Leakage, Prior-Exposure Union & Strict Dispositions

1. **Zero Dataset-Name Routing:** Position-based session aliases (`s000`, `s001`, ...), stripped dataset IDs, stripped category labels, stripped `answer_` prefixes.
2. **Prior-Exposure Union Exclusion:** Every participating lab declares previously inspected dataset IDs; their union is excluded before freezing a confirmatory cohort.
3. **Explicit Abstention (`_abs`) Protocol:** Pre-registered binary abstention rule distinguishing true abstentions (`abstained_correct`), hallucinations (`abstained_false_positive`), and false abstentions (`abstained_missed`).
4. **Strict 10-Bucket ITT Dispositions:** `scored_correct`, `scored_incorrect`, `abstained_correct`, `abstained_false_positive`, `abstained_missed`, `timeout`, `transport_error`, `truncated_max_tokens`, `budget_violation`, `tool_violation`. Every error counts in the denominator.

---

## 6. Sealed Multi-Lab Blind Cross-Grading & Statistical Reporting

1. **Cryptographic Blinding & Pre-Commitment:** Independent per-item label permutation (`A..H`), withheld `key.private.json`, trace-free grader independence, and published SHA-256 `commit.json` before unsealing.
2. **Cross-Lab Grading & Calibration:** `>= 2` independent lab graders with raw agreement + Cohen's kappa (for `N >= 200`, optionally a pre-registered cross-model consensus judge audited against a `>= 100`-item blind cross-lab human subset).
3. **Statistical Equivalence Tiers:** Exact two-sided binomial McNemar `p`, 95% Newcombe paired CIs, Wilson per-system CIs, and Holm-Bonferroni adjusted equivalence tiers.

---

## 7. Modular Benchmark Roadmap

- **Tier 0 (Public Dev / Integration Smoke, Non-Confirmatory):** Small cohorts (e.g., `recall-relay-50-v1`, `N = 50`) for adapter validation only.
- **Phase 1 (Core Confirmatory Baseline):** Fresh unseen `LongMemEval-S` cohort (`N >= 200`, excluding prior-exposure union, including `_abs`) across Track 1A, Track 1B, and optional Track 2.
- **Phase 2 (Scale & Multi-Benchmark Stress):** `LoCoMo` (multi-session conversational memory), `LongMemEval-M` (500 sessions, ~1.2M tokens/scope), `LongMemEval-V2` (agent execution trajectories using `system` and `tool` roles), and `BEAM` (1M to 10M token scale). All four fit the existing `gmes.envelope.v1` schema (`^s[0-9]{3,}$` unbounded session IDs + 4 turn roles); Milestone 1+ provides built-in LongMemEval JSON export (`LongMemEval-S` / `LongMemEval-M`), while Milestone 2 adds external dataset converters (`LoCoMo`, `LongMemEval-V2`, `BEAM`) and streaming batched ingestion (`ingest_batch` / `ingest_done`) to avoid single-line JSONL memory pressure at 10M-token scale.
- **Phase 3 (Co-Designed Domain Extension Modules):**
  - *Governance, Security & Provenance Module (co-led with AtMem):* Poisoning containment, read/write authorization boundaries, and verbatim provenance receipts.
  - *State Integrity & Supersession Module (co-led with TACTICO):* Contradiction resolution, bitemporal supersession, and tombstone fidelity.
  - *Procedural Persistence & Cognitive Manifold Module (co-led with Cognitum / LAM Lab):* Cross-session skill transfer, mode-selective retention under noise, and resistance to catastrophic forgetting.

---

## 8. Open Co-Design Questions for Founding Partners

1. **Track 1B Budget Unit:** Enforce `16,000` UTF-8 bytes as the primary hard ceiling, or pair it with a pinned open tokenizer ceiling (`5,000` tokens)?
2. **Phase 1 (`N = 200`) Grading Split:** Full 200-item multi-lab blind grading split across founding labs, or a calibrated cross-model consensus judge audited on a 100-item blind cross-lab human subset?
3. **Phase 1 Primary Reader Profile:** One OpenRouter-accessible primary reader plus one optional local/CLI replication reader to verify reader invariance?
4. **Neutral Hosting & Public Launch:** Co-maintain the ratified specification under the neutral `gmes-org` GitHub organization (`gmes-org/gmes`, `gmes-org/gmes-web`, `gmes-org/brain`) and publish `https://gmes.dev` publicly once co-maintainers align on RFC-0001?
