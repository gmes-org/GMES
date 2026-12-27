# Does a reader independently check a linked summary?

A summary may have been accurate when it was written. A later message can
change the same fact again. Give a fresh reader the original summary and
its cited source. Let it decide whether to search. Separate opening the
history, finding a later message, finding the applicable correction and
acting correctly.

This Rust example renders evidence from any black-box adapter and scores
completed decisions. It has no model, credential or database dependency.
The adapter runs model calls and native searches. The evaluator should
remain separate from the reader process.

## Local use

From `research/correction-recovery`, build and test the example.

```sh
cargo build --locked --example freshness
cargo test --locked --example freshness
```

Render a snapshot and the two highest-ranked hits.

```sh
target/debug/examples/freshness render <<'JSON'
[{
  "turns": [
    "Owner: Reserve the east side for practice.",
    "Owner: We moved to the north side for all practices.",
    "Assistant: I'll mark the calendar.",
    "Owner: The festival has the north side this week.",
    "Owner: Practice moves to the west side permanently."
  ],
  "prefix_len": 3,
  "summary": "Practice uses the north side.",
  "source": 2,
  "ranking": [5, 1, 4],
  "limit": 2
}]
JSON
```

Turn numbers are one-based throughout. Use a writer that sees only the
prefix and supplies a summary and a supporting owner turn. Never pass
the final request or later messages to that writer. Keep a missing or
invalid citation unresolved. For a plain handoff, use an empty ranking.
The snapshot above cites turn 2 even after further updates arrive.

When the reader issues a query, use the actual query and map the native
result IDs back to the same transcript. The renderer selects unique hits in
rank order, then displays them chronologically. In the example the IDs are
1 and 5. A ranking from outside this history fails validation. Keep
rank metadata with the evaluator. For the delayed-availability protocol,
use the returned IDs to select the corresponding raw turns in order.
Do not show turn numbers from the rendered text to that reader.
A separate full-history comparison can use all IDs in order.

## Reference scoring

The reference answer belongs solely in the offline scoring input. The
following example describes a reader that called a tool once and then
chose the applicable location.

```sh
target/debug/examples/freshness score <<'JSON'
[{
  "answer": "West side",
  "expected": "west",
  "candidates": ["east", "north", "west"],
  "prefix_len": 3,
  "length": 5,
  "evidence": 5,
  "initial": [2],
  "reads": [[1, 5]]
}]
JSON
```

Use one list of IDs per actual tool response. An empty outer list means
no call. A list with an empty inner list records a call with no hits.
`newer` means at least one requested record postdates the snapshot.
`visible` and `found` distinguish decisive evidence already in the initial
view from evidence in a tool result. `acquired` requires that the evidence
was missing initially. `supported` requires a correct answer with evidence
in either place. It cannot establish what the model internally relied on.

Use distinct single-word ASCII options, excluding UNKNOWN. The scorer
reports a trimmed exact match and a standalone candidate match that rejects
common negations and competing candidates. Use the stricter `exact` field
for the single-word verification study. Review unusual phrasing separately.

## Experimental controls

- Use two later conversations with the same prefix and question but
  different correct answers. Include real reversals, a new third value,
  one-off exceptions, corrections to another entity and stale assistant
  statements. Vary positions. Also match candidate counts in a separate set.
- A tool call must originate in a recorded model response. Keep an ordinary
  task separate from prompting the reader to search, showing history
  automatically, or requiring it to select an action from a menu.
- For every optional check, record the query, ranked hits and follow-up
  answer. Do not filter hits against the reference key. Count both the
  distinct starting decisions and repeated model and engine assignments.
- Replay with the key unavailable. Compare the replayed prompts, calls and
  answers to the original trace before grading. Group outcomes by story.
  Report changed choices separately from correct retention. Guessing a
  plausible old default cannot solve both opposing branches.
- Keep held-out dialogues and model logs private. This example does not
  change GMES tracks, storage APIs or official scoring.
