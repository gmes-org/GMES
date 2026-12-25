<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/svg/gmes-lockup-white.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/svg/gmes-lockup-blue.svg">
    <img alt="GMES: General Memory Evaluation Standard" src="assets/brand/svg/gmes-lockup-blue.svg" width="260">
  </picture>
</p>

# General Memory Evaluation Standard (GMES)

**An open, architecture-agnostic black-box verification protocol and minimal auditable reference runner for AI memory systems.**

- **Reserved Specification Home:** [https://gmes.dev](https://gmes.dev) *(pre-launch incubation draft; public website and neutral transfer pending multi-lab co-design alignment)*
- **Protocol Version:** `gmes-v1.0` (Draft RFC-0001 v0.2)
- **License:** Apache-2.0
- **Core Runner Budget:** `<= 1,200` total lines of pure Python 3.10+ standard library (enforced in CI, zero third-party runtime dependencies)

---

## Why GMES Exists

Existing memory benchmarks publish valuable datasets (`LongMemEval`, `LoCoMo`, `BEAM`, `MemoryAgentBench`), and open pilots like [`recall-relay`](https://github.com/aetna000/recall-relay) demonstrated the power of single-file auditability, shared 16,000-byte context ceilings, lifecycle AI cost disclosure, and blind grading.

GMES builds directly on those lessons to address six structural requirements for multi-lab confirmatory evaluation:

1. **Strict Three-Track Separation:** Never mix 10-turn raw-ID wrappers (`Track 1A`), native 16 KB context packers/distillers/graphs/skills (`Track 1B`), and bounded active tool-using agents (`Track 2`) in one ranked column.
2. **Physical Two-Stage Causal Isolation:** The reference runner executes every adapter as an isolated subprocess communicating via two-stage JSONL over stdin/stdout: Stage 1 sends `ingest` turns with zero access to the test `question` or `query_date`; Stage 2 sends `query` only after ingestion finishes.
3. **Zero Ad-Hoc Patching & Self-Contained CI Verification:** Canonical ISO-8601 turn timestamps and `query_date` are supplied natively in the input envelope. Per-question query rewrites and post-hoc patches are disallowed; every published result must be backed by CI-verified files under `submissions/`.
4. **Full Lifecycle Cost, End-to-End Latency & Hardware Calibration:** Every receipt records metered ingest + query AI spend, end-to-end latency (`ingest + search`), and an automatic deterministic stdlib hardware calibration anchor (`calibration_anchor_ms`) on the exact submission machine.
5. **Confirmatory Power & No False Rank Ladders:** Exploratory cohorts (`N < 200` or public dev sets) are marked non-confirmatory. Confirmatory comparisons require `N >= 200` unseen cases (excluding the union of all participating labs' prior exposures), explicit abstention (`_abs`) cases, strict 10-bucket intent-to-treat dispositions, and exact two-sided McNemar significance testing with statistical equivalence tiers.
6. **Sealed Multi-Lab Blind Cross-Grading:** Cryptographic per-item permutation (`key.private.json`), SHA-256 verdict pre-commitments prior to unsealing, and published inter-rater agreement (raw agreement + Cohen's kappa).

---

## Architecture Overview

```mermaid
flowchart LR
    A["Frozen Cohort<br/>(Blind Envelopes + SHA-256)"] --> B["Stage 1: Ingest<br/>(No Question / No Query Date)"]
    B --> C["Stage 2: Query or<br/>Bounded Active Tools"]
    C --> D["Strict Track Ceiling<br/>(1A / 1B <= 16 KB / 2 Tools)"]
    D --> E["Cohort-Locked Reader<br/>(OpenRouter / Ollama / AGY / Mock)"]
    E --> F["Sealed Blind Packet<br/>+ SHA-256 Pre-Commit"]
    F --> G["Multi-Lab Cross-Grading<br/>+ Exact McNemar & Pareto Report"]
```

---

## Quickstart (Zero External Dependencies)

Requires only Python 3.10+ (zero `pip install` needed for the core runner):

```sh
# 1. Verify repository integrity (<= 1,200 core LOC gate, JSON schemas, doc hygiene)
python -m gmes validate --repo .

# 2. Run the full offline unit, contract, and end-to-end test suite
python -m unittest discover -s tests -v

# 3. Export a synthetic smoke cohort and compare two Track 1B runs end-to-end
python -m gmes export --source tests/fixtures/smoke_dataset.json --cohort smoke-v1 --n 6 --abs-quota 1 --out tmp/smoke_cohort.jsonl
python -m gmes run --cohort tmp/smoke_cohort.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name bm25-v1 --out tmp/run_a
python -m gmes run --cohort tmp/smoke_cohort.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name bm25-v2 --out tmp/run_b
python -m gmes read --run tmp/run_a --cohort tmp/smoke_cohort.jsonl --backend mock --out tmp/read_a
python -m gmes read --run tmp/run_b --cohort tmp/smoke_cohort.jsonl --backend mock --out tmp/read_b
python -m gmes blind --reads tmp/read_a tmp/read_b --cohort tmp/smoke_cohort.jsonl --gold tmp/smoke_cohort.gold.private.json --out tmp/blind
```

---

## Repository Layout

| Path | Description |
| :--- | :--- |
| [`SPEC.md`](SPEC.md) | Normative GMES v1.0 protocol specification |
| [`RFC-0001-GMES-v1.md`](RFC-0001-GMES-v1.md) | Multi-lab co-design RFC proposal (Revision 0.2) |
| [`GOVERNANCE.md`](GOVERNANCE.md) | Neutral multi-lab governance charter and amendment rules |
| [`assets/brand/`](assets/brand) | Locked GMES brand kit (Industrial Blue `#1649C4` + monochrome SVG/PNG lockups, seals, avatars, and `sheet.png`) |
| [`schemas/`](schemas) | Draft 2020-12 JSON Schemas (`https://gmes.dev/schemas/v1/...`) |
| [`gmes/`](gmes) | Zero-dependency Python 3.10+ reference runner (`<= 1,200` total LOC) |
| [`adapters/`](adapters) | Language-agnostic adapter contract + open Track 1A/1B/2 reference baselines |
| [`suites/`](suites) | Modular benchmark suite manifests (Tier 0 dev, Phase 1 core, Phase 2 scale, Phase 3 extensions) |
| [`submissions/`](submissions) | Self-contained CI-verified submission directory format |
| [`tests/`](tests) | Offline unit, causal-isolation, blinding, McNemar, and CI-gate tests |

---

## Contributing & Governance

GMES is designed for equal, respectful co-maintenance across independent memory research teams. See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`GOVERNANCE.md`](GOVERNANCE.md) for RFC procedures, adapter contracts, and verification requirements.
