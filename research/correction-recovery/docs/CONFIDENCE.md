# Scoring recall and persistence separately

A reader can accurately remember a decision that has since changed. A
poor reconstruction can also become correct by coincidence when the user
reverts to a former choice. The probability that a draft is right today
therefore needs its own evaluation.

This Rust example scores two probabilities on matched continuations of
one draft. It runs after the reader has committed its forecasts. It has
no search rules, model credentials, engine settings or training data.

- **Recall** is the probability the draft matched the standing decision at
  the end of the opening conversation, called the checkpoint.
- **Persistence** is the probability that the actual checkpoint decision
  matches the current one, regardless of the draft.

## Run the scorer

From `research/correction-recovery`, build and test with the existing lockfile.

```sh
cargo build --locked --example confidence
cargo test --locked --example confidence
target/debug/examples/confidence <<'JSON'
[{
  "draft_correct_at_checkpoint": false,
  "unchanged": {"recall": 0.25, "persistence": 0.75},
  "changed": {"recall": 0.25, "persistence": 0.25}
}]
JSON
```

Each input pair returns a result in the same array position. Probabilities
must be between 0 and 1. The example gives recall and persistence losses
of 0.0625 each, a persistence gap of 0.5 and zero recall drift. A malformed
row fails the whole batch.

Each loss is the average squared probability error across the two
endings. The mean loss weights the two tasks equally. Swapped loss scores
each forecast against the other task. Pooled loss uses the arithmetic
mean of the two forecasts for both targets. The persistence gap subtracts
the changed forecast from the unchanged one. Recall drift measures the
absolute difference between the two recall forecasts.

## Run a matched experiment

1. Keep every version of a story together when splitting practice and
   test data. Give each opening one unchanged ending and one changed
   ending. Vary whether the original choice is itself a reversal.
2. Build a [linked snapshot](FRESHNESS.md) before showing the later
   conversation. Obtain one checkpoint draft per reader and snapshot.
   Preserve that draft across both endings.
3. Present each ending independently. If using a preview, exclude the
   answer. In a hidden control, send exactly the same input and reuse
   the response. Identical forecasts on a balanced pair have persistence
   loss at least 0.25. Any nonzero gap here indicates a control failure.
4. Compare practice outcomes, shuffled labels and a reader without
   examples. Keep search decisions separate from forecast quality.
   Freeze all decisions before exposing the later history or its labels.
5. Use each engine to query the complete history. Evaluate both the
   draft and the checked answer with the same reader and question.
   Compare the [verification policy](DISTRUST.md) with checking every
   time, keeping every draft and random selection at equal volume.
6. Average by family. Report recall discrimination when exactly one
   snapshot is correct. Report persistence discrimination across all
   matched endings, including those with indistinguishable previews.
   Resample whole families for uncertainty. Count the original forecasts
   once even when several engines replay the same decision.

All labels in the input are evaluator-only. No shared GMES interface or
scoring contract changes. Private fixtures and run logs stay local.
