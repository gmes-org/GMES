# Neutral Open-Baseline Sample Report (`smoke-open-v1`)

This directory contains a real, self-contained **synthetic smoke preview** generated directly by the GMES v1.0 reference runner on `tests/fixtures/smoke_dataset.json` (`N = 8`, including `2` `_abs` abstention cases, `mock` grounded reader, `$0.00` spend, zero proprietary systems).

It illustrates what a GMES report and receipt look like in practice:

- [`report.md`](report.md) and [`report.json`](report.json): Paired **Track 1B** comparison between two open zero-dependency BM25 baselines (`bm25-diverse-1b` vs `bm25-top1-1b`), showing the automatic **`NON-CONFIRMATORY DIAGNOSTIC`** banner (`N < 200`), 95% Wilson CIs, 95% Newcombe paired CIs, exact two-sided McNemar `p`-values, Holm-Bonferroni adjustments, hardware calibration anchors (`Anchor ms`), and equivalence tiers (`T1`).
- [`receipt_bm25_diverse_1b.json`](receipt_bm25_diverse_1b.json) and [`receipt_bm25_top1_1b.json`](receipt_bm25_top1_1b.json): Schema-valid Track 1B `run_receipt.json` files recording full lifecycle cost, end-to-end latency, SHA-256 digests, and hardware calibration anchors.
- [`receipt_bm25_ranker_1a.json`](receipt_bm25_ranker_1a.json): A standalone **Track 1A** receipt from `adapters/bm25_track1a.py`, kept strictly separate from the Track 1B paired report per [`SPEC.md`](../../SPEC.md) Section 4.

## Reproduce Locally (Zero Network)

```sh
python -m gmes export --source tests/fixtures/smoke_dataset.json --cohort smoke-open-v1 --n 8 --abs-quota 2 --seed gmes-v1-example --out tmp/smoke.jsonl
python -m gmes run --cohort tmp/smoke.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py" --name bm25-diverse-1b --out tmp/run_a
python -m gmes run --cohort tmp/smoke.jsonl --track 1B --adapter "python adapters/bm25_packer_track1b.py --max-items 1" --name bm25-top1-1b --out tmp/run_b
python -m gmes read --run tmp/run_a --cohort tmp/smoke.jsonl --backend mock --out tmp/read_a
python -m gmes read --run tmp/run_b --cohort tmp/smoke.jsonl --backend mock --out tmp/read_b
python -m gmes blind --reads tmp/read_a tmp/read_b --cohort tmp/smoke.jsonl --gold tmp/smoke.gold.private.json --out tmp/blind
```
