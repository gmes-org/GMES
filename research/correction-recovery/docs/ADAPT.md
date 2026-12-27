# Updating source trust from an agent's own searches

A source can become unreliable without warning. This example forecasts
agreement between a source and the reader's next verification. It uses
only feedback from lookups that the policy chose to make. It never takes
a source's measured accuracy, a reversal time or a reference answer.

Keep one independent chronological history per agent, engine and source.
Use a separate history for every policy. For each report, pass the earlier
observations for that source and the agent's current interpretation. If
the agent searches, append its original interpretation and whether the
checked answer differs from its draft. If it uses the draft, append nothing.

## Run locally

From `research/correction-recovery`, use the existing Cargo lockfile.

```sh
cargo test --locked --example adapt
cargo build --locked --example adapt
target/debug/examples/adapt mixture <<'JSON'
[{
  "searches": [
    {"claimed_change":true,"answer_changed":true},
    {"claimed_change":false,"answer_changed":false}
  ],
  "claimed_change":true,
  "cost":0.4
}]
JSON
```

The example gives about 0.7083 for both agreement and revision probability,
and chooses to search. Use the same input with the `all` subcommand for
the full-history estimate of 0.75. Each command accepts a JSON array of
requests and returns one result per request.

## How the predictions work

An agreement is either a replacement report followed by a different
answer or a continuity report followed by an unchanged answer. With a
uniform prior the posterior mean is (agreements + 1) / (checks + 2).

- `all` uses all of that source's earlier checks.
- `mixture` considers every lookback length from one to the number of
  checks. For each length it reconstructs what the predictor would have
  forecast before each past observation, using only earlier observations.
  It weights the current predictions by the likelihood of that sequence
  under each length. The lengths start with equal weight.

Both methods start at 0.5 with no observations. For a replacement report,
the revision probability is the agreement probability. For a continuity
report it is the complement. With unknown direction, pass `null` and the
revision estimate is neutral. Search when expected revision exceeds the
caller's cost. The method assumes a revision is useful. A verification
can preserve an error or replace a correct draft with a wrong answer.
Always score actual answer quality separately.

## Measuring adaptation

Pair each unseen stream with an unchanged-source control. Hold wording,
query, draft and possible lookup result fixed. Vary only which source
reports each event. Freeze the decision before providing lookup feedback.
Keep the [linked evidence](FRESHNESS.md) and [verification scoring](DISTRUST.md)
separate from the learner. Exclude the evaluation keys from the policy.

Measure acquisition before timing reversals. Report false switches in
stable controls and retain runs that never switch as censored. Check both
the stated trust ranking and whether searches move to requests more
likely to be stale. Record elapsed requests as well as actual searches.
The two clocks can differ substantially when checks are voluntary.

This small batch example recomputes historical predictions for auditability.
For long streams, an incremental implementation would avoid repeated
quadratic work. The example has no shared GMES API or adapter changes.
