# When should an agent doubt a memory check?

Suppose the reader has searched memory once and proposed an answer.
If a later search would change that answer, was the first answer wrong?
The two events can diverge. A reader can repeat a mistake, change the
wording, or replace a correct answer with an incorrect one.

This example learns to forecast **disagreement** from the reader's own
practice searches. A separate evaluator with reference choices measures
whether those forecasts help the agent prioritize additional checks.

## Run locally

From `research/correction-recovery`, use the existing Rust project and lockfile.

```sh
cargo test --offline --locked --example distrust
cargo build --offline --locked --example distrust
target/debug/examples/distrust <<'JSON'
[{
  "practice": [[0.0], [1.0]],
  "disagreement": [false, true],
  "held_out": [[0.0], [0.5], [1.0]]
}]
JSON
```

The three estimated risks in this numerical example are one third, one
half and two thirds. The input is an array of independent fits. Each
practice row needs one feedback bit. Practice and evaluation use the
same feature order and finite values from zero to one. Unknown fields
are rejected. Output includes the intercept, fitted slopes and a risk
for each held-out row.

Each fit minimizes squared error plus the sum of squared slopes.
Centering uses practice rows only. The intercept is unpenalized.
Predictions are clipped to the unit interval. The example has no
source-specific weights, time triggers or access to message contents.
It shares no state across fits. The caller controls feature construction,
partitioning and how many extra searches are available.

## Protocol for partner replication

1. Write independent fictional conversations across at least three
   topics. Start with a linked owner decision, a suggestion, a tentative
   response, an intermediate commitment and a secondary report. Create
   two endings, one reaffirming and one reversing that commitment.
2. Index three snapshots in separate stores. Stop before the commitment,
   after the secondary report, or after the last owner decision. Keep
   the question fixed. Present the first four distinct native hits in
   chronological order without archive labels or turn positions.
3. Record the first answer and three probability estimates from the
   reader for correctness, support in the retrieved text and coverage
   of the latest decision. Append the hit count, owner hit count and
   whether the new answer differs from the linked draft. Divide the
   percentages by 100 and the counts by four. Encode the change as
   zero or one. Use no evaluator metadata in these six features.
4. In practice, use the same reader and engine to make a second search
   after the archive catches up. Pass all returned hits up to ten. Use
   only the difference between the two answer strings after case folding
   and trimming as feedback. Include practice cases where both answers
   are incorrect. Keep histories separate per engine and reader.
5. Hold out an entire topic. Split by conversation family before fitting.
   Use a single version per practice family. Keep opposite endings in
   separate evaluation batches. Fit on the other topics and freeze the
   learner. Rank each batch by predicted disagreement. Evaluate two
   and four extra checks per eight answers, averaging ties at the cutoff.
   Only the selected answers receive the second response.
6. Compare with random allocation, raw reader uncertainty, shuffled
   feedback and a fit using only counts and draft changes. Report repairs,
   damage, targeting and final accuracy under equal budgets. Test the
   same reader with and without practice feedback in its context.
7. Keep the paired endings together for uncertainty estimates. Inspect
   actual returned text. An incomplete store may be indistinguishable
   from a complete one. The reader cannot infer an unobserved ending
   from identical inputs.

The experiment simulates delayed availability. Holding retrieval depth
and prompt fixed on the synchronized store helps isolate the contribution
of newly available messages. Include a stable-archive control in settings
where a second query normally sees the same data.

## Compare search priorities

Take one frozen score per request. Use each risk from the fit above as a
priority when testing predicted disagreement. Compare against a reader's
own uncertainty and shuffled practice outcomes under the same capacity.
The `gains` field accepts any finite priority score, with larger values
checked first. Keep grading information outside this request.

```sh
cargo build --locked --example allocation
target/debug/examples/allocation <<'JSON'
[{"gains":[0.3,0.1,0.3,0.7],"budget":2}]
JSON
```

The highest score takes one slot. The two scores of 0.3 share the other,
giving probabilities `[0.5, 0, 0.5, 1]`. For offline evaluation, weight
each possible repair or loss by its probability. For a live run, sample
without replacement among ties to spend exactly the specified budget.
