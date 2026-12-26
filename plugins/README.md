# GMES User-Space Plugins (`plugins/`)

All benchmark converters and deterministic grader plugins live in **user-space** under `plugins/`, strictly outside the `<= 2,000` LOC audited `gmes/` microkernel budget. Every plugin is pure Python 3.10+ stdlib with zero third-party dependencies and runs cleanly either directly or through `python -m gmes convert` / `python -m gmes grade --grader-plugin`.

## Dataset Converters (`plugins/converters/`)

Every converter emits three GMES v1.0 files:
1. `<out>.jsonl`: Schema-valid `gmes.envelope.v1` blind envelopes (`^s[0-9]{3,}$`, `^s[0-9]{3,}t[0-9]{3,}$`, canonical UTC ISO-8601 timestamps with enforced `query_date >= max(turn.date)` causal ordering, stripped source IDs and gold answers).
2. `<out>.gold.private.json`: Withheld ground-truth answers, `is_abstention` flags, and optional structured verification specs.
3. `<out>.manifest.json`: Cryptographic public manifest (`dataset_sha256`, `exclusions_count`, `exclusions_sha256`, `exclusion_sources`, `category_counts`, `cohort_sha256`, `manifest_sha256`).

| Converter | Suite | Key Capabilities |
| :--- | :--- | :--- |
| [`plugins/converters/locomo.py`](converters/locomo.py) | `LoCoMo` | Numerically sorted multi-session dialog conversion, 12-hour LoCoMo timestamp normalization, Category 5 adversarial -> `_abs` mapping, multi-lab `--exclude-file` union. |
| [`plugins/converters/longmemeval_v2.py`](converters/longmemeval_v2.py) | `LongMemEval-V2` | Agent execution trajectories preserving `user`, `assistant`, `system`, and `tool` turn roles plus optional structured state verification metadata in `gold.private.json`. |
| [`plugins/converters/beam.py`](converters/beam.py) | `BEAM` (1M to 10M) | Memory-bounded streaming conversion (streaming JSONL, per-file directory, or incremental 64 KiB JSON array decoder) writing envelopes line-by-line with O(1) cross-case RAM and streaming SHA-256. |

### Usage via `gmes convert`

```sh
python -m gmes convert --suite locomo --source data/locomo10.json --cohort locomo-v1 --out runs/locomo.jsonl
python -m gmes convert --suite longmemeval-v2 --source data/lme_v2.jsonl --cohort lmev2-v1 --out runs/lme_v2.jsonl
python -m gmes convert --suite beam --source data/beam_10m.jsonl --cohort beam10m-v1 --out runs/beam10m.jsonl
```

## Deterministic Grader Plugins (`plugins/graders/`)

- [`plugins/graders/deterministic_v2.py`](graders/deterministic_v2.py): Blind-safe deterministic grader supporting brace-balanced `\boxed{...}` (and nested `\text{...}` / `\mathrm{...}` / `\textbf{...}`) unwrapping before `exact`, `numeric` (with tolerance), `json_state` (deep state verification), `set_match`, `regex`, and binary `_abs` abstention verification. Operates strictly on `blind_packet.json` (never reads `key.private.json`) and emits a schema-valid `gmes.verdict.v1` file with `"grader_kind": "deterministic_plugin"`.

### Usage via `gmes grade --grader-plugin`

```sh
python -m gmes grade --blind runs/blind --grader-plugin plugins/graders/deterministic_v2.py --grader-id det-v2 --grader-lab AutomatedV2
```
