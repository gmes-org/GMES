# Contributing to GMES

Thank you for contributing to **GMES (General Memory Evaluation Standard)** (`https://gmes.dev`, hosted at `https://github.com/gmes-org/gmes` alongside companion repositories `gmes-org/gmes-web` and `gmes-org/brain`).

## Core Principles

1. **Respect the Microkernel Boundary (`<= 2,000` LOC):** `gmes/` is the audited Python 3.10+ standard-library microkernel and MUST remain at or below `2,000` total physical lines with clean, readable formatting (zero code-golfing). External `adapters/` and optional `plugins/` live in user-space outside the kernel cap.
2. **Zero Third-Party Core Dependencies:** Do not add runtime `pip` dependencies to `gmes/`. Reference baselines in `adapters/` should also remain dependency-free unless isolated in an optional extras guide.
3. **Clean Prose Hygiene:** Avoid em dashes (`U+2014`) in public docs, RFCs, and schemas (enforced automatically by `python -m gmes validate --repo .`).
4. **One Issue, One PR:** Open a short issue first. Each PR fixes exactly one issue and links it with `Closes #N`. If you find a second problem, open a second issue. For confidential vulnerabilities and their fixes, follow [SECURITY.md](SECURITY.md) instead. Do not open a public issue or PR before coordinated disclosure; link a public-safe issue only afterward.
5. **Verify Before Opening a PR:**

```sh
python -m unittest discover -s tests -v
python -m gmes validate --repo .
```

## Submitting a New Memory System

1. Read [`SPEC.md`](SPEC.md) and [`adapters/ADAPTER_CONTRACT.md`](adapters/ADAPTER_CONTRACT.md).
2. Choose the matching track (`1A`, `1B`, or `2`).
3. Run your adapter cleanly on the frozen cohort with zero per-question overrides.
4. Commit `entry.json`, `receipt.json`, and `answers.json` under `submissions/<cohort_id>/<track>/<slug>/`.
5. Run `python -m gmes validate --repo .` and open a pull request.
