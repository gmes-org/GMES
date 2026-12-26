<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/svg/gmes-lockup-white.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/svg/gmes-lockup-blue.svg">
    <img alt="GMES: General Memory Evaluation Standard" src="assets/brand/svg/gmes-lockup-blue.svg" width="260">
  </picture>
</p>

# General Memory Evaluation Standard (GMES)

**An open, architecture-agnostic black-box verification protocol and minimal auditable reference runner for AI memory systems.**

- **Release Stage:** `v1.0 Incubation Preview (Milestone 1+)` *(Track 1A/1B end-to-end, deterministic Track 2 probe driver, sealed blind grading, and statistical engine ready; interactive Track 2 reader-driven tool loop scheduled for Milestone 2)*
- **Canonical Home:** [https://gmes.dev](https://gmes.dev) | **GitHub Organization:** [`gmes-org`](https://github.com/gmes-org) (`gmes-org/gmes` spec & runner, `gmes-org/gmes-web` web portal, `gmes-org/brain` steering workspace; private pre-launch pending multi-lab co-design alignment)
- **Protocol Version:** `gmes-v1.0` (Draft RFC-0001 v0.2)
- **License:** Apache-2.0
- **Audited Microkernel Budget:** `<= 2,000` total lines of pure Python 3.10+ standard library inside `gmes/` (AST-verified zero third-party runtime dependencies, enforced in CI)

---

## Why GMES Exists

Existing memory benchmarks publish valuable datasets (`LongMemEval`, `LoCoMo`, `BEAM`, `MemoryAgentBench`), and open pilots like [`recall-relay`](https://github.com/aetna000/recall-relay) demonstrated the value of compact auditable runners, shared 16,000-byte evidence ceilings, lifecycle AI cost disclosure, and blind grading.

GMES builds directly on those lessons to address six structural requirements for multi-lab confirmatory evaluation:

1. **Strict Three-Track Separation:** Never merge 10-turn raw-ID rankers (`Track 1A`), native 16 KB context packers/distillers/graphs/skills (`Track 1B`), and bounded active tool-using agents (`Track 2`) into one ranked column.
2. **Physical Two-Stage Causal Isolation:** Every adapter runs as an isolated child process speaking two-stage JSONL over `stdin`/`stdout`. Stage 1 delivers `ingest` turns with zero access to `question`, `query_date`, or `case_id`; Stage 2 delivers `query` only after ingestion finishes.
3. **Zero Ad-Hoc Patching & Self-Contained CI Verification:** Canonical UTC ISO-8601 turn timestamps and `query_date` are provided natively in the input envelope. Per-question query rewrites and post-hoc patches are disallowed; every published result must be backed by CI-verified files under `submissions/`.
4. **Full Lifecycle Cost, End-to-End Latency & Hardware Calibration:** Every receipt records metered ingest + query AI spend, end-to-end latency (`ingest + search`), and an automatic deterministic stdlib SQLite FTS5 hardware calibration anchor (`calibration_anchor_ms`) on the exact submission machine.
5. **Confirmatory Power & No False Rank Ladders:** Exploratory cohorts (`N < 200` or public dev sets) are automatically flagged `confirmatory: false`. Confirmatory status requires ALL of: `N >= 200` unseen cases (excluding the union of all participating labs' prior exposures), explicit abstention (`_abs`) cases, `>= 2` distinct independent grading labs with verified SHA-256 pre-commitments, strict 10-bucket ITT dispositions, and Holm-adjusted exact two-sided McNemar equivalence tiers.
6. **Microkernel vs. User-Space Boundary:** Keep the audited verification kernel (`gmes/`, `<= 2,000` LOC pure stdlib) tiny enough for any engineer to inspect end to end, while external `adapters/`, optional `plugins/`, datasets, and submissions live cleanly in user-space outside the kernel budget.

---

## Microkernel & User-Space Architecture

```mermaid
flowchart TD
    subgraph KERNEL["Audited Stdlib Microkernel (gmes/, <= 2,000 LOC, Zero Pip Deps)"]
        K1["prepare.py & cohort.py (SHA-256 Fetch, Union Exclusions, Blind Envelopes)"]
        K2["runner.py & budget.py (Two-Stage Causal IPC, 1A/1B/2 Ceilings, Calibration Anchor)"]
        K3["readers.py (Cohort-Locked Transports: OpenRouter, AGY, Ollama, OpenAI-Compat, Mock)"]
        K4["blinding.py & stats.py (Sealed Permutation, SHA-256 Pre-Commit, Kappa, Exact McNemar)"]
        K5["validate.py (<= 2,000 LOC Gate, Stdlib AST, Schemas, Submissions, Hygiene)"]
        K1 --> K2 --> K3 --> K4
    end

    subgraph USERSPACE["User-Space Extensions (Outside Kernel LOC Cap)"]
        U1["adapters/ (Any Language via JSONL: Python, Go, Rust, Node, Binaries)"]
        U2["plugins/ (Optional Vendor Drivers, Custom Charts, External Tooling)"]
        U3["suites/ & schemas/ (Modular Benchmark Manifests & Draft 2020-12 Schemas)"]
        U4["submissions/ & examples/ (CI-Verified Receipts, Answers, Sample Reports)"]
    end

    U3 --> K1
    U1 <--> K2
    U2 -.-> K3
    K4 --> U4
    K5 -.-> U4
```

---

## Quickstart

Requires only Python 3.10+ (zero `pip install` needed for the core microkernel).

### Option A: 10-Second Offline Smoke Workflow (Zero Network, $0)

```sh
# 1. Run all CI integrity gates (<= 2,000 kernel LOC, stdlib AST, schemas, doc hygiene)
python -m gmes validate --repo .

# 2. Run the full offline test and adversarial regression suite
python -W error::ResourceWarning -m unittest discover -s tests -v

# 3. Export a synthetic cohort and compare two Track 1B runs end to end
python -m gmes export --source tests/fixtures/smoke_dataset.json --cohort smoke-v1 --n 8 --abs-quota 2 --out tmp/smoke.jsonl
python -m gmes run --cohort tmp/smoke.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name bm25-diverse-1b --out tmp/run_a
python -m gmes run --cohort tmp/smoke.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py --max-items 1" --name bm25-top1-1b --out tmp/run_b
python -m gmes read --run tmp/run_a --cohort tmp/smoke.jsonl --backend mock --out tmp/read_a
python -m gmes read --run tmp/run_b --cohort tmp/smoke.jsonl --backend mock --out tmp/read_b
python -m gmes blind --reads tmp/read_a tmp/read_b --cohort tmp/smoke.jsonl --gold tmp/smoke.gold.private.json --out tmp/blind
```

See a real generated open-baseline output in [`examples/smoke-open-baseline/`](examples/smoke-open-baseline/README.md) (`report.md`, `report.json`, and verified receipts).

### Option B: Real `LongMemEval-S` Workflow (One-Command Dataset Bootstrap)

```sh
# 1. Fetch and SHA-256 verify pinned longmemeval_s_cleaned.json (~265 MiB, cached automatically)
python -m gmes prepare --dataset longmemeval-s --out data

# 2. Export a blind confirmatory cohort (N = 200 with 20 _abs cases and lab prior-exposure exclusions)
python -m gmes export --source data/longmemeval_s_cleaned.json --cohort phase1-lmes-v1 --n 200 --abs-quota 20 --out runs/phase1.jsonl

# 3. Run any JSONL adapter on Track 1A, 1B, or 2
python -m gmes run --cohort runs/phase1.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name bm25-1b --out runs/run_bm25

# 4. Answer with a cohort-locked reader (OpenRouter with optional --reasoning-effort, local Ollama, or Antigravity CLI)
python -m gmes read --run runs/run_bm25 --cohort runs/phase1.jsonl --backend openrouter --model google/gemini-helium --provider google-ai-studio --reasoning-effort low --out runs/read_bm25
```

---

## Repository Layout

| Path | Description |
| :--- | :--- |
| [`SPEC.md`](SPEC.md) | Normative GMES v1.0 protocol specification (with sequence diagrams) |
| [`RFC-0001-GMES-v1.md`](RFC-0001-GMES-v1.md) | Multi-lab co-design RFC proposal (Revision 0.2) |
| [`GOVERNANCE.md`](GOVERNANCE.md) | Neutral multi-lab governance charter and amendment rules |
| [`assets/brand/`](assets/brand) | Locked GMES brand kit (Industrial Blue `#1649C4` + monochrome SVG/PNG lockups, seals, avatars, and `sheet.png`) |
| [`schemas/`](schemas) | Draft 2020-12 JSON Schemas (`https://gmes.dev/schemas/v1/...`) |
| [`gmes/`](gmes) | Audited zero-dependency Python 3.10+ microkernel (`<= 2,000` total LOC) |
| [`adapters/`](adapters) | Language-agnostic adapter contract + open Track 1A/1B/2 reference baselines (user-space) |
| [`examples/`](examples/smoke-open-baseline/README.md) | Neutral open-baseline sample report (`report.md`, `report.json`, and receipts) |
| [`suites/`](suites) | Modular benchmark suite manifests (Tier 0 dev, Phase 1 core, Phase 2 scale, Phase 3 extensions) |
| [`submissions/`](submissions) | Self-contained CI-verified submission directory format |
| [`tests/`](tests) | Offline unit, causal-isolation, blinding, McNemar, and adversarial regression tests |

---

## Contributing & Governance

GMES is designed for equal, respectful co-maintenance across independent memory research teams under the neutral [`gmes-org`](https://github.com/gmes-org) GitHub organization (`gmes-org/gmes`, `gmes-org/gmes-web`, and `gmes-org/brain`). See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`GOVERNANCE.md`](GOVERNANCE.md) for RFC procedures, adapter contracts, and verification requirements.
