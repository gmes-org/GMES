# Draft RFC: reader transport boundary and code identity

Status: discussion only. This directory is not loaded by the GMES CLI. No new
transport is enabled, no published result is regraded, and this is not an
approval from either lab. The prototype only exchanges an in-memory fixture.

## Decision requested

Keep the audited kernel at 2,000 physical lines. Move provider I/O, not scoring
or tool policy, to a fixed allowlist of repository-shipped single-file drivers.
A profile records the selected driver's source digest before any external call.
Do not add a general plugin search path, entry-point discovery, or remote loading.

| Driver | Outside the kernel | Remains audited inside the kernel |
| --- | --- | --- |
| OpenRouter / OpenAI-compatible | HTTP request, endpoint/credential resolution, timeout, raw response | Build and lock model, temperature, provider and reasoning settings. Enforce returned model where required, reject native tool or function calls, check completion and usage. |
| Ollama | Local HTTP request and raw response | Lock inference options including seed and maximum tokens. Check completion, counts and disposition. |
| Antigravity | Start isolated CLI with the supplied model, denied-tool settings, timeout, scrubbed environment and temporary cwd. Return raw events/status. | Define denials, audit event and step types, require one completed response, check model, turn count and status. |
| Mock | None | Keep deterministic answers and tool loop in the kernel; no external driver needed. |

The boundary is not a sandbox or a signature. A driver is trusted code from the
reviewed checkout. Do not load arbitrary entrant code into the kernel process.
If a shipped driver needs a changing helper, either keep its code in one source
file or agree a manifest covering all executable dependencies before use.
Provider services, binaries, runtime and weights are not attested by a source hash.

## Binding and cutover

1. Resolve only the shipped driver for the selected backend. Read source bytes,
   compute lowercase SHA-256, and put a stable driver ID plus digest in the
   locked reader profile. For a locked live run, compare against the cohort's
   agreed profile **before** executing any driver or issuing a request. Missing
   or malformed identifiers, missing driver, or digest mismatch must fail.
2. Execute the exact verified byte buffer, not a second file read, import cache
   entry, or unchecked bytecode. The included offline spike demonstrates this
   property. A production implementation may use another loader with equivalent
   tests. A changed driver mid-run must never execute under the original digest.
3. Tracks 1A/1B bind the profile when reading; Track 2 binds it before the first
   active turn and retains it throughout. Adapter IDs remain per entrant. No
   change to the adapter wire interface. Keep the offline probe distinct from
   scored reader evidence.
4. Use the existing receipt field `reader_profile_sha256` to commit to the full
   profile. Each lab retains the profile artifact; comparison must recompute
   its canonical digest and check it against the receipt, then require equality
   across entries. Merely trusting two copied strings is not evidence that a
   file matches a receipt. The runner digest (#35) remains a separate gate.
5. Proposed profile rule: external readers require the driver ID and digest;
   mock records neither (its code is already in the runner identity). No direct
   change to the receipt envelope or weakening of an existing schema is proposed.
   Record a new reader-profile/protocol revision and digest for the cutover;
   do not backfill old receipts or compare old and new cohorts. The final version
   label, whether to require bundled profiles for submissions, and the list of
   affected live runs are decisions for both labs, not this prototype.

## Acceptance gates before changing runtime

- First agree the boundary and cutover with both independent labs. Land #35's
  runner check independently. #17's evidence bytes need their own approval.
- Move one backend at a time. Compare its existing request/response fixtures
  before/after, including provider selection, model mismatch, native tool calls,
  denied Antigravity events, timeout and scrubbing; no model spend required.
- Use synthetic profiles A and B: unchanged driver passes; modifying one byte
  must fail before I/O with profile A; profile B cannot be compared with A.
  Test missing, malformed, mislabeled and stale profile files plus mock-only
  operation when optional drivers are absent. Exercise both passive and active
  paths, including the no-reader probe.
- Run the full offline matrix and E2E pipeline, including `gmes validate`.
  Measure actual audited physical LOC after retaining safety checks. The issue's
  estimate of 115 lines freed is not a verified result or reason to move policy.

Run the local spike: `python proposals/reader-transports/test_pin.py`.
