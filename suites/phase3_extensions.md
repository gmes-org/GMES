# Phase 3 Domain Extension Modules (Co-Design Stub)

GMES decouples core verification mechanics from domain capability modules so participating labs can co-design specialized test suites under one shared integrity standard:

1. **Governance, Security & Provenance Module (proposed co-lead: AtMem):**
   - Memory poisoning and prompt-injection containment during ingestion and retrieval.
   - Read/write authorization boundaries across isolated principals.
   - Verbatim provenance receipts linking returned claims to immutable source spans.
2. **State Integrity & Supersession Module (proposed co-lead: TACTICO):**
   - Contradiction detection and temporal supersession (retiring stale facts cleanly).
   - Retraction and tombstone fidelity (ensuring deleted or revoked facts never resurface).
3. **Procedural Persistence & Cognitive Manifold Module (proposed co-lead: Cognitum / LAM Lab):**
   - Cross-session workflow skill transfer without verbatim transcript stuffing.
   - Mode-selective retention under heavy conversational noise and resistance to catastrophic forgetting.

Each module will define a deterministic case generator, blinded rubric, and minimal schema extension without increasing the `<= 2,000` LOC audited microkernel budget.

## Exploratory work

The [correction and recovery pilot](../research/correction-recovery/README.md)
tests whether a fresh agent can act on an update and preserve other settings.
It exports static development cases for existing adapters. Its live repair
experiment runs separately and makes no changes to GMES tracks.
