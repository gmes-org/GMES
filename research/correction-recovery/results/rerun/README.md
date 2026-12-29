# Matched rerun data

These aggregate tables accompany the [matched rerun](../../RERUN.md), [original findings](../../FINDINGS.md) and [issue 45](https://github.com/gmes-org/GMES/issues/45). Each comparison reuses stories, readers and exact responses to identical requests. These are exploratory measurements of specific configurations.

| Run | Store | Vectors | Owner corrections |
| --- | --- | --- | --- |
| original | AtMem 2.9.3 | Off | Separate messages |
| A | AtMem 2.9.5 | Off | Separate messages |
| B | AtMem 2.9.5 | On | Separate messages |
| C | AtMem 2.9.5 | On | Caller identifies the prior record for a native update |
| LEDGE | LEDGE 3.5 | Automatic recall mode | Separate messages |

All AtMem arms store verbatim turns with `infer=False`. B and C use the default learned search. LEDGE returned identical rankings and outcomes on each rerun, so the same control appears once. A label such as `B+LEDGE` pools that pair. Do not sum across pairs or add a subtotal to its components. The two readers are GPT-5.4 (`full`) and GPT-5.4 mini (`mini`).

## Round 6

[Reversal and reminder outcomes](reversal.csv) count correct assignments under the original word-based scorer. Each reader gets 36 stories per condition, except that only eligible errors enter the retry. Clean histories have no reminder. Stale and reversal records are stored, while live messages reach the reader directly.

The correction is searchable as a summary, its owner quote, or both separately. Linked retrieval adds a missing quote when the summary matches. Keyed retrieval replaces the matching summary with the quote. For stored reversals, linked misses split into results below rank four and absent results. Each omitted reversal affects both readers. Blank miss counts indicate other conditions.

## Round 11

[Source trust](trust.csv) covers the 64 requests following a change in source reliability. Correct answers, checks, repairs and losses use that period. `both` combines readers. The GPT policy uses each reader's decisions. The full-history and adaptive policies use Rust.

A stream qualifies if it learned the initial ordering. Three consecutive forecasts favoring the newly reliable source confirm a switch after a new check. False switches apply the same test to the paired stable stream using the same eligibility denominator. The separate behavior measure requires a higher check rate for higher-risk items in two successive 16-request blocks after qualifying in the last pre-change block. Each median is the earliest confirmation time reached by at least half the eligible streams. A blank means that threshold was never reached.

## Round 12

Each engine has 96 story families, two endings per family, three initial archives and two readers. The complete archive includes the final owner message. Partial and stale archives end after turns four and six, respectively. The deeper read always uses the complete history with its original second prompt.

- [Verification](verification.csv) counts the final owner turn among the first four and up to ten deeper results per complete history. Decision counts include all three archive states. Final correct equals first correct plus repairs minus losses. A feedback error means disagreement failed to predict whether the first answer was wrong. The last four fields compare partial and stale answers when the stale view exposed the intermediate decision or its echo and the owner later reversed it. Recovery counts previously lost answers repaired by the deeper read.
- [Confidence](confidence.csv) separates the three archives and their total by reader. Divide high-confidence errors by the number reporting at least 90% confidence.
- [Agreement](agreement.csv) compares lowercased answers after trimming surrounding whitespace. Equal answers include repeated `UNKNOWN`, which scores as wrong. The owner subset requires the final turn in the deeper results. The two unknown counts use all assignments.
- [Budgets](budgets.csv) gives expected counts for each reader under two or four checks per eight answers. Ties share checks fractionally. The confidence policy checks the least confident answers first. A malformed forecast batch receives equal priority across its eight items.
- [Contrasts](contrasts.csv) reports left minus right in correct decisions. Policy comparisons name the run. Configuration comparisons use AtMem first answers (zero checks) or verification of every answer (eight checks). Conditional 95% percentile intervals use 10,000 paired resamples of 96 whole families with observed readers and policies fixed.
- [Matched deeper reads](matched.csv) counts each story, ending and reader once for B and C. The final turn was missing on the same three complete histories. Group by choice or visibility separately. Each partition totals 384 comparisons.

## Check the tables

From the GMES root run `python3 research/correction-recovery/results/rerun/check.py`.
This standard-library check reconciles reader subtotals, repairs, losses,
agreement errors, budget totals and differences. It cannot reconstruct the
model outputs or resample the private story families from aggregates.
