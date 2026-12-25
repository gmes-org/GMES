# Phase 2 Scale & Agent Trajectory Stress Suites (Co-Design Stub)

Phase 2 extends the identical GMES v1.0 black-box protocol beyond 48-session chat histories to reveal architectural scaling curves:

1. **`LongMemEval-M` (500 Sessions, ~1.2M Tokens/Scope):** Stress-tests multi-session retrieval precision, ingest latency, and memory-context Pareto efficiency on Track 1B and Track 2.
2. **`BEAM 1M` (Million-Token Conversations):** Stress-tests event ordering, multi-session reasoning, thematic summarization, and temporal reasoning where flat chunk retrieval saturates.
3. **`LongMemEval-V2` (Agent Execution Trajectories):** Stress-tests static/dynamic environment tracking and procedural recall over real tool execution logs under Track 1B and Track 2.

Concrete suite JSON manifests (`phase2_*.json`) will be frozen jointly once founding co-maintainers lock Phase 1.
