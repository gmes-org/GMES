# GMES Governance Charter (Draft)

**Canonical Home:** `https://gmes.dev`  
**GitHub Organization:** `https://github.com/gmes-org` (`gmes-org/gmes` core spec & runner, `gmes-org/gmes-web` web portal, `gmes-org/brain` steering workspace)

GMES (General Memory Evaluation Standard) is designed to operate as a **vendor-neutral, multi-lab specification**. While Milestone 1 is incubated privately under the neutral `gmes-org` GitHub organization, no single company or memory vendor owns the standard once ratified.

---

## 1. Co-Maintainer Model

- **Founding Steering Group:** Intended to consist of independent memory research labs (initial co-design invitation extended to AtMem, Cognitum / LAM Lab, and TACTICO, open to additional independent labs and academic groups).
- **No Single-Vendor Majority:** No single organization may hold a majority of binding maintainer votes on specification changes, confirmatory cohort freezes, or official grading adjudications.

---

## 2. Change Control & RFC Process

1. **Normative Spec Changes (`SPEC.md`, `schemas/`):** Require an RFC pull request, passing automated CI (`python -m gmes validate --repo .` and full test suite), and explicit approval from at least **two independent labs**.
2. **Audited Microkernel Size Cap (`<= 2,000` LOC):** Any proposal to raise the `2,000` total physical line cap on the audited `gmes/` microkernel requires a dedicated RFC explaining why auditability is preserved and unanimous steering approval. External `adapters/` and optional `plugins/` live outside this kernel cap.
3. **Cohort Freezes:** Confirmatory cohorts (`N >= 200`) are immutable once their manifest SHA-256 and prior-exposure exclusion list are signed by participating labs. Changes to questions, reader profiles, or budget caps increment the cohort/standard version rather than mutating an existing cohort.

---

## 3. Grading Independence & Challenges

- Every official confirmatory comparison MUST publish SHA-256 verdict pre-commitments (`commit.json`) from at least two independent labs before unsealing `key.private.json`.
- Any participant or external researcher may file a rubric challenge against a scored item. If a rubric clarification changes how an item is judged, the updated rule MUST be applied symmetrically to every system's answer on that item.
- Entries are never removed for low accuracy; entries may only be flagged `disputed` or `withdrawn` for rule violations or non-reproducibility.
