# GMES v1.0 Report: `smoke-open-v1` (Track 1B)

> **Status:** NON-CONFIRMATORY DIAGNOSTIC (fails N>=200, _abs, unseen, or multi-lab pre-commit gate) | `N = 8`

| Tier | System | ITT Accuracy | 95% Wilson CI | Total USD | Median E2E ms | Anchor ms |
| :---: | :--- | ---: | :---: | ---: | ---: | ---: |
| T1 | bm25-diverse-1b | 87.5% (7/8) | [52.9%, 97.8%] | $0.0000 | 0.1 | 1.7 |
| T1 | bm25-top1-1b | 87.5% (7/8) | [52.9%, 97.8%] | $0.0000 | 0.1 | 0.8 |

## Pairwise ITT Exact McNemar Tests

| Pair | N_paired | Both | A only | B only | Neither | Diff (pp) | 95% Paired CI (pp) | Exact p | Holm p | Sig |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| bm25-diverse-1b vs bm25-top1-1b | 8 | 7 | 0 | 0 | 1 | +0.00 | [-31.58, +31.58] | 1.0000 | 1.0000 | No |
