<p align="center">
  <img src="assets/brand/banner.png" alt="GMES: General Memory Evaluation Standard" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Standard-gmes--v1.0-1649C4?style=flat-square&labelColor=0A0B0D" alt="Standard: gmes-v1.0">
  <img src="https://img.shields.io/badge/Microkernel-%3C%3D%202%2C000%20LOC%20stdlib-1649C4?style=flat-square&labelColor=0A0B0D" alt="Microkernel: <= 2,000 LOC stdlib">
  <img src="https://img.shields.io/badge/Dependencies-0-1649C4?style=flat-square&labelColor=0A0B0D" alt="Dependencies: 0">
  <img src="https://img.shields.io/badge/Python-3.10%2B-1649C4?style=flat-square&labelColor=0A0B0D" alt="Python: 3.10+">
  <img src="https://img.shields.io/badge/License-Apache--2.0-1649C4?style=flat-square&labelColor=0A0B0D" alt="License: Apache-2.0">
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> &middot;
  <a href="#three-evaluation-tracks">Three Tracks</a> &middot;
  <a href="#supported-and-planned-benchmark-suites">Suites</a> &middot;
  <a href="#microkernel-and-user-space-architecture">Architecture</a> &middot;
  <a href="SPEC.md">Specification</a> &middot;
  <a href="#sample-output-preview">Sample Output</a> &middot;
  <a href="#governance-and-neutral-hosting">Governance</a> &middot;
  <a href="#contact">Contact</a>
</p>

---

## What is GMES?

**GMES (General Memory Evaluation Standard)** is an open, architecture-agnostic black-box verification protocol and zero-dependency reference runner for AI agent memory systems. It standardizes chronological input envelopes, hard context and tool ceilings, lifecycle cost accounting, cryptographic blind cross-grading, and paired statistical reporting without dictating how any memory engine stores, indexes, or retrieves state.

> **Release Stage:** `v1.0 Draft (Milestone 2)`. Specification home: **[gmes.dev](https://gmes.dev)** | Neutral GitHub organization: **[`gmes-org`](https://github.com/gmes-org)** (`gmes-org/gmes`, `gmes-org/gmes-web`, `gmes-org/brain`). Open draft inviting independent multi-lab co-design.

---

## Why GMES?

Existing benchmarks (`LongMemEval`, `LoCoMo`, `BEAM`, `MemoryAgentBench`) contributed valuable evaluation datasets, and open pilots like [`recall-relay`](https://github.com/aetna000/recall-relay) proved the value of compact auditable runners, shared 16,000-byte context ceilings, lifecycle AI cost disclosure, and blind review. GMES builds constructively on those lessons to resolve five structural gaps required for confirmatory multi-lab verification:

| Dimension | Ad-Hoc Memory Benchmarks | GMES v1.0 Protocol |
| :--- | :--- | :--- |
| **Interface & Budget Parity** | Mix fixed 10-turn raw wrappers, packed 16 KB context engines, and multi-turn tool agents in one ranked table. | Strict **Three-Track Separation** (`Track 1A`, `Track 1B`, `Track 2`) with kernel-enforced UTF-8 byte ceilings and zero cross-track merging. |
| **Causal Isolation** | Pass full datasets or question metadata into one process; allow ad-hoc clock patches or per-question rewrites. | **Physical Two-Stage JSONL IPC**: Stage 1 delivers chronological turns with canonical UTC timestamps and zero question/case-ID visibility; Stage 2 queries only after ingest finishes. |
| **Cost & Latency Accounting** | Report query-only spend or uncalibrated cross-machine timings that conflate eager vs. lazy indexing. | Metered **ingest + query USD**, **median end-to-end latency** (`ingest + search`), and an automatic stdlib SQLite FTS5 **hardware calibration anchor** (`calibration_anchor_ms`). |
| **Statistical Power & Safety** | Publish ordinal rank ladders on small (`N = 50`) public dev splits with silent error drops and no abstention safety checks. | Exploratory runs auto-flagged `NON-CONFIRMATORY`; confirmatory boards require `N >= 200` unseen union-excluded cases, explicit `_abs` abstentions, **10-bucket ITT dispositions**, and **Holm-adjusted exact McNemar equivalence tiers**. |
| **Grading Integrity** | Rely on a single vendor's LLM judge or unsealed answer keys exposed alongside traces. | **Cryptographically permuted blind packets**, trace-free independence, **>= 2 distinct labs' SHA-256 pre-commitments** before unsealing, and reported Cohen's kappa. |

---

## Three Evaluation Tracks

GMES separates memory evaluation into three non-overlapping tracks defined normatively in [`SPEC.md`](SPEC.md) Section 4. Tracks MUST NEVER be merged into one ranked column.

| Track | Output Contract | Hard Resource Ceiling | Status |
| :--- | :--- | :--- | :--- |
| **Track 1A: Passive Turn Ranking** | Ordered list of up to `K` canonical source turn IDs (default `K = 10`), formatted identically by the kernel. | `<= 16,000` UTF-8 bytes, `0` reader tool calls. | Ready (`Milestone 1+`) |
| **Track 1B: Passive Native Context** | Ordered list of system-assembled `items` (`text` plus optional `session`, `date`, `kind`) such as session packs, timelines, graph facts, summaries, or skills. | `<= 16,000` UTF-8 bytes inclusive of kernel headers, `0` reader tool calls. | Ready (`Milestone 1+`) |
| **Track 2: Bounded Active Memory** | Multi-turn read-only memory tool calls (`list_tools` -> `tool_call`) over the same JSONL subprocess contract (supports streaming `ingest_batch` / `ingest_done`). | `<= 6` turns, `<= 12` tool calls, `<= 24,000` cumulative raw UTF-8 bytes. | Ready (`Milestone 2`: interactive reader-driven read-only tool loop via `--reader-backend` + deterministic probe driver). |

---

## Supported and Planned Benchmark Suites

The blind case envelope (`gmes.envelope.v1` in [`schemas/case_envelope.schema.json`](schemas/case_envelope.schema.json)) is dataset-agnostic: unbounded positional IDs (`^s[0-9]{3,}$`, `^s[0-9]{3,}t[0-9]{3,}$`) and four turn roles (`user`, `assistant`, `system`, `tool`) represent chat histories, long-horizon dialogs, agent tool traces, and 10M-token transcripts uniformly.

| Benchmark Suite | Scale & Turn Roles | `gmes.envelope.v1` Schema | Reference Runner & Plugin Support |
| :--- | :--- | :--- | :--- |
| **`LongMemEval-S`** | ~48 sessions (~115K tokens), `user`/`assistant`, `_abs` abstentions | Compatible | **Implemented & Tested** (`gmes prepare` + `gmes export --suite suites/phase1_core_lmes.json`) |
| **`LongMemEval-M`** | ~500 sessions (~1.2M tokens), `user`/`assistant`, `_abs` abstentions | Compatible | **Implemented & Tested** (`gmes export` ingests LongMemEval JSON directly) |
| **`LoCoMo`** | Multi-session long-horizon dialogs, `user`/`assistant`, Category 5 `_abs` | Compatible | **Implemented & Tested** (`gmes convert --suite locomo`, [`plugins/converters/locomo.py`](plugins/converters/locomo.py)) |
| **`LongMemEval-V2`** | Agent execution trajectories using `system` and `tool` roles | Compatible | **Implemented & Tested** (`gmes convert --suite longmemeval-v2` + [`plugins/graders/deterministic_v2.py`](plugins/graders/deterministic_v2.py)) |
| **`BEAM` (1M to 10M)** | 1M- to 10M-token multi-session conversations | Compatible | **Implemented & Tested** (streaming `gmes convert --suite beam`, [`plugins/converters/beam.py`](plugins/converters/beam.py) + `--ingest-batch-size`) |

See [`suites/phase1_core_lmes.json`](suites/phase1_core_lmes.json), [`suites/phase2_scale.md`](suites/phase2_scale.md), and [`suites/phase3_extensions.md`](suites/phase3_extensions.md) for the full modular roadmap. Each dataset has its own license: see [`suites/DATASETS.md`](suites/DATASETS.md).

---

## Microkernel and User-Space Architecture

The audited verification engine (`gmes/`) is strictly bounded to `<= 2,000` physical lines of pure Python 3.10+ standard library code (AST-verified zero third-party runtime dependencies, enforced in CI). Adapters, optional plugins, datasets, and submissions live cleanly in user-space outside the kernel budget.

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

Requires only **Python 3.10+** with zero `pip install` steps for the core microkernel.

### A. 10-Second Offline Smoke Check (Zero Network, $0)

```sh
# 1. Verify all CI integrity gates (<= 2,000 kernel LOC, stdlib AST, schemas, doc hygiene)
python -m gmes validate --repo .

# 2. Run the full offline unit, causal isolation, blinding, and adversarial regression suite
python -W error::ResourceWarning -m unittest discover -s tests -v

# 3. Export a synthetic cohort and run two Track 1B open baselines end to end
python -m gmes export --source tests/fixtures/smoke_dataset.json --cohort smoke-v1 --n 8 --abs-quota 2 --out tmp/smoke.jsonl
python -m gmes run --cohort tmp/smoke.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name bm25-diverse-1b --out tmp/run_a
python -m gmes run --cohort tmp/smoke.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py --max-items 1" --name bm25-top1-1b --out tmp/run_b
python -m gmes read --run tmp/run_a --cohort tmp/smoke.jsonl --backend mock --out tmp/read_a
python -m gmes read --run tmp/run_b --cohort tmp/smoke.jsonl --backend mock --out tmp/read_b
python -m gmes blind --reads tmp/read_a tmp/read_b --cohort tmp/smoke.jsonl --gold tmp/smoke.gold.private.json --out tmp/blind
```

### B. Real `LongMemEval-S` End-to-End Workflow

```sh
# 1. Fetch and SHA-256 verify pinned longmemeval_s_cleaned.json (~265 MiB, cached automatically)
python -m gmes prepare --dataset longmemeval-s --out data

# 2. Export a blind confirmatory cohort (N = 200, 20 _abs abstention cases, optional --exclude lists)
python -m gmes export --source data/longmemeval_s_cleaned.json --cohort phase1-lmes-v1 --n 200 --abs-quota 20 --out runs/phase1.jsonl

# 3. Execute adapters under physical two-stage causal isolation (Track 1A, 1B, or 2)
python -m gmes run --cohort runs/phase1.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name sys-a --out runs/run_a
python -m gmes run --cohort runs/phase1.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py --max-items 1" --name sys-b --out runs/run_b

# 4. Generate cohort-locked reader answers (openrouter, openai_compat, ollama, agy, or mock)
python -m gmes read --run runs/run_a --cohort runs/phase1.jsonl --backend openrouter --model google/gemini-helium --provider google-ai-studio --reasoning-effort low --out runs/read_a
python -m gmes read --run runs/run_b --cohort runs/phase1.jsonl --backend openrouter --model google/gemini-helium --provider google-ai-studio --reasoning-effort low --out runs/read_b

# 5. Seal a blind review packet, commit >= 2 independent lab verdicts, unblind, and report
python -m gmes blind --reads runs/read_a runs/read_b --cohort runs/phase1.jsonl --gold runs/phase1.gold.private.json --out runs/blind
python -m gmes commit --verdict runs/verdict_lab_a.json --out runs/commit_lab_a.json
python -m gmes commit --verdict runs/verdict_lab_b.json --out runs/commit_lab_b.json
python -m gmes grade --blind runs/blind --verdicts runs/verdict_lab_a.json runs/verdict_lab_b.json --commits runs/commit_lab_a.json runs/commit_lab_b.json
python -m gmes stats --graded runs/blind/graded.json --unseen-verified --out runs/report
```

---

## Sample Output Preview

Below is a verbatim excerpt from [`examples/smoke-open-baseline/report.md`](examples/smoke-open-baseline/report.md), generated directly by the reference runner on the synthetic `N = 8` offline smoke cohort (`2` `_abs` cases, `mock` grounded reader, `$0.00` spend, zero commercial systems). Full 10-bucket intent-to-treat disposition ledgers and inter-rater statistics live in [`report.json`](examples/smoke-open-baseline/report.json) alongside verified receipts in [`examples/smoke-open-baseline/`](examples/smoke-open-baseline/README.md).

> **Status:** NON-CONFIRMATORY DIAGNOSTIC (fails N>=200, _abs, unseen, or multi-lab pre-commit gate) | `N = 8`

| Tier | System | ITT Accuracy | 95% Wilson CI | Total USD | Median E2E ms | Anchor ms |
| :---: | :--- | ---: | :---: | ---: | ---: | ---: |
| T1 | bm25-diverse-1b | 87.5% (7/8) | [52.9%, 97.8%] | $0.0000 | 0.1 | 1.3 |
| T1 | bm25-top1-1b | 87.5% (7/8) | [52.9%, 97.8%] | $0.0000 | 0.2 | 0.9 |

| Pair | N_paired | Both | A only | B only | Neither | Diff (pp) | 95% Paired CI (pp) | Exact p | Holm p | Sig |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| bm25-diverse-1b vs bm25-top1-1b | 8 | 7 | 0 | 0 | 1 | +0.00 | [-31.58, +31.58] | 1.0000 | 1.0000 | No |

---

## Repository Map

| Path | Description |
| :--- | :--- |
| [`SPEC.md`](SPEC.md) | Normative GMES v1.0 protocol specification (Tracks 1A/1B/2, causal IPC, blinding, statistics) |
| [`RFC-0001-GMES-v1.md`](RFC-0001-GMES-v1.md) | Multi-lab co-design RFC proposal (Revision 0.2) |
| [`GOVERNANCE.md`](GOVERNANCE.md) | Neutral multi-lab governance charter, amendment rules, and grading independence |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Contributor checklist, microkernel constraints, and submission workflow |
| [`gmes/`](gmes) | Audited zero-dependency Python 3.10+ microkernel (`<= 2,000` physical LOC, CI-enforced) |
| [`adapters/`](adapters) | Language-agnostic [`ADAPTER_CONTRACT.md`](adapters/ADAPTER_CONTRACT.md) and open Track 1A/1B/2 baselines |
| [`plugins/`](plugins/README.md) | User-space Phase 2 converters (`LoCoMo`, `LongMemEval-V2`, streaming `BEAM 1M-10M`) and deterministic grader plugin |
| [`schemas/`](schemas) | Draft 2020-12 JSON Schemas (`gmes.dev/schemas/v1/...`) |
| [`suites/`](suites) | Modular benchmark suite manifests (Tier 0 dev, Phase 1 core, Phase 2 scale, Phase 3 extensions) |
| [`examples/`](examples/smoke-open-baseline/README.md) | Neutral open-baseline sample report (`report.md`, `report.json`, Track 1A/1B receipts) |
| [`submissions/`](submissions) | Self-contained CI-verified submission directory format |
| [`assets/brand/`](assets/brand) | Locked GMES brand pack (`banner.png`, Industrial Blue `#1649C4` + monochrome SVG/PNG assets, `sheet.png`) |
| [`tests/`](tests) | Offline unit, causal-isolation, blinding, McNemar, and adversarial regression tests |

---

## Governance and Neutral Hosting

GMES is built for equal, vendor-neutral co-maintenance across independent memory research labs under the [`gmes-org`](https://github.com/gmes-org) GitHub organization:

- **`gmes-org/gmes`**: Normative specification, Draft 2020-12 schemas, and audited reference microkernel (this repository).
- **`gmes-org/gmes-web`**: Web portal source for [gmes.dev](https://gmes.dev).
- **`gmes-org/brain`**: Neutral multi-lab steering and coordination workspace.

No single company holds a binding majority over specification changes, confirmatory cohort freezes, or official grading adjudications. See [`GOVERNANCE.md`](GOVERNANCE.md), [`RFC-0001-GMES-v1.md`](RFC-0001-GMES-v1.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md) for RFC procedures and submission rules.

### Citation

If you use GMES or its reference runner in research or system evaluations, cite [`CITATION.cff`](CITATION.cff):

```bibtex
@software{gmes_v1_draft,
  title   = {GMES: General Memory Evaluation Standard},
  author  = {{GMES Contributors}},
  year    = {2026},
  version = {1.0.0-draft},
  url     = {https://github.com/gmes-org/gmes},
  license = {Apache-2.0}
}
```

---

## Contact

- **Specification Home:** [https://gmes.dev](https://gmes.dev)
- **General & Co-Design Inquiries:** `contact@gmes.dev`
- **GitHub Organization:** [https://github.com/gmes-org](https://github.com/gmes-org)
