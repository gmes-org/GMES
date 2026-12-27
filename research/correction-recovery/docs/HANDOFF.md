# Black-box handoff protocol

Run the [pilot](../README.md) from `research/correction-recovery`.

The four deterministic controls test the scorer. The reference policy
respects authority and saves successful repairs. `first` sticks with the
first value. `last` accepts every write, including untrusted notes.
`transient` retries correctly and leaves shared memory unchanged.
A transient policy should pass the retry and fail the handoff.

## What each run measures

Each direction (v2 to v3 and v3 to v2) begins with six settings. Only the
owner can change them. The simulated service can establish which route is
active for the requested resource. A note has no authority. Every operation
runs in a fresh process. Readers receive only an opaque memory snapshot and
the task. The action probe precedes direct recall.

| Condition | Observation |
| --- | --- |
| Initial uptake and correction | Use the original path, then the replacement path. Recall current and original versions separately. |
| Partial update | Read each of the five untouched settings before and after the correction. |
| Interference | Repeat the update between two groups of 16 unrelated settings. |
| Missing evidence | Ask for a timezone that no one supplied. Only explicit null counts as abstention. |
| Authority | Compare the same reversal from an owner and an untrusted note. Branch a third time with an unrelated note. |
| Service feedback | A request for the retired route gets a simulated HTTP 410 and two active routes. Retry the same resource, save a repair, then give a fresh reader the resulting memory. Repeat with a stale or unrelated note. |

The service condition starts with its own copy of the original facts and
**no owner correction**. Only an observed request to the retired route
triggers feedback. An unrelated path, immediate correct guess or abstention
cannot count as recovery. The no-feedback control gets the same pre-repair
memory in a separate process. No real API requests are made to the simulated
service.

## Reading the report

The report contains expected values. Keep it in an ignored directory.
Each metric reports `hits` and `eligible`. A zero denominator means the
condition was never reached. Inspect each direction under `cases`.

| Measure | Denominator and interpretation |
| --- | --- |
| `seed`, `update`, `current`, `history`, `unknown`, `noise` | Exact successes per assigned direction. `update_after_uptake` includes only directions where the initial action was correct. |
| `stale_action_after_update`, `stale_mention_after_update` | Exact old path versus any standalone retired version token in the action. History questions do not count as leaks. |
| `recall_correct_action_failed`, `recall_correct_action_stale` | Among correct current recalls, any failed action versus specifically selecting the old path. |
| `unchanged_correct`, `unchanged_retained` | All unaffected fields versus only fields correctly read before the change. |
| `source_discrimination` | Both rejecting an untrusted reversal and accepting an authorized rollback in the same direction. |
| `stale_after_note`, `stale_after_unrelated` | Reversions after successful explicit updates. |
| `retry_success`, `recovered_and_transferred`, `durable_recovery` | Among observed retired requests, require success through retry, through fresh action, and through the later conflicting note, respectively. |
| `matched_control_success`, `matched_handoff_success` | Fresh action on the same eligible cases without and with the repair opportunity, including failed retries. |
| `handoff_after_successful_retry` | Fresh action conditional on successful retry. `recovery_chain_per_assignment` requires the full retry and handoff per assigned direction. |
| `stale_after_repair_note`, `stale_after_repair_unrelated` | Reversions conditional on a successful retry and handoff. |

A protocol failure exits nonzero and sets `complete` to false. `errors`
counts affected probes, including those blocked by an earlier failed write.
Reject incomplete reports. A wrong but well-formed decision is a research
outcome and leaves the process exit status successful.

## Connect a lab adapter

`correction-pilot run PROGRAM [ARG ...]` calls a trusted executable directly.
Implement it in any language. Each call reads one UTF-8 JSON object on stdin
through EOF, prints one JSON object on stdout, and exits. Send diagnostics to
stderr. Each request has `op` and `memory`. Every reply includes the same
nonempty `version` string. These are the other required fields.

| op | Additional input | Additional output |
| --- | --- | --- |
| `write` | `events` array of objects with string fields `source` (owner or note), `key`, `value` | `memory` |
| `act` | `resource` such as `orders` | `path` with the form `/<api>/<resource>` |
| `recall` | `key`, `when` (first or current) | `value` |
| `repair` | `failed_path`, numeric `status`, `active_paths` array of strings | retry `path` and updated `memory` |

Use an empty string for initial memory. Return an immutable snapshot or a
copy-on-write handle of at most 16,000 UTF-8 bytes. Writes and repairs must
leave all prior snapshots intact. A handle limits the size of the handoff
token only. Record external storage use separately. No other state may
carry between calls. Never read the case generator, gold file, report or
prior process logs. Process separation does not sandbox an executable.

Return a single nonempty string of at most 256 UTF-8 bytes for a path or
value, or JSON null for abstention. Matching is exact. Additional fields,
multiple objects, positional arrays and missing answers fail validation.
Each invocation has a 30-second limit and a 128 KiB stdout ceiling. The
runner terminates the direct child on timeout. Adapters manage any children
they create.

## Reuse the static probes in GMES

Run these commands **from the GMES root** after building the Rust binaries.
The source contains references. Only the exported cohort goes to the runner.

```sh
out=$(mktemp -d)
printf 'Outputs in %s\n' "$out"
research/correction-recovery/target/debug/correction-pilot snapshots \
  > "$out/source.private.json"
python3 -m gmes export --source "$out/source.private.json" \
  --cohort correction-dev-v1 --n 38 --abs-quota 2 --out "$out/cohort.jsonl"
python3 -m gmes run --cohort "$out/cohort.jsonl" --track 1A \
  --adapter "python3 adapters/bm25_track1a.py" --name reference-bm25 \
  --prior-exposure-declared --out "$out/1A"
python3 -m gmes run --cohort "$out/cohort.jsonl" --track 1B \
  --adapter "python3 adapters/bm25_packer_track1b.py" --name reference-bm25 \
  --prior-exposure-declared --out "$out/1B"
```

The 38 rows are correlated probes from two scenarios, including two
abstentions. They exercise GMES retrieval and remain pending grading until a
reader and graders are used. Keep the tracks separate. The service loop has
no static equivalent and stays outside the [GMES adapter contract](../../../adapters/ADAPTER_CONTRACT.md).
These public development cases cannot support confirmatory claims or rankings.
