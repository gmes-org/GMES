# What changed when we turned on vector search?

[Issue 45](https://github.com/gmes-org/GMES/issues/45) asked whether the
[original pilot](https://github.com/gmes-org/GMES/tree/356927ef3d78a48e457847aab654229abb3b0a07/research/correction-recovery)
had understated recovery with AtMem. **In these stories, it did.** With
conversation messages stored separately, enabling learned search brought
the final owner decision into the deeper results in 189 of 192 histories,
up from 119. Readers got 201 more answers right out of 1,152 after checking
every answer. Changing only the package version reproduced the old result.

[Adapter code and settings](adapters/README.md) · [Aggregate tables and definitions](results/rerun/README.md) · [Original findings](FINDINGS.md)

## What stayed fixed

We repeated rounds 6, 11 and 12 on their original stories. We kept the
writer outputs, prompts, schedules, result limits, scoring rules and
readers (GPT-5.4 dated 2026-03-05 and GPT-5.4 mini dated 2026-03-17).
An identical serialized model request reused its prior answer within a
round. Changed requests went to the same model snapshots. These are
paired comparisons, with repeated use of stories and responses.

| Run | AtMem | Automatic vectors | How a later decision entered the store |
| --- | --- | --- | --- |
| Original | 2.9.3 | Off | Separate message |
| A | 2.9.5 | Off | Separate message |
| B | 2.9.5 | On | Separate message |
| C | 2.9.5 | On | Native update of the current decision |

The original adapter explicitly disabled automatic vectors on both
write and read throughout rounds 5 to 12. We built no other vector index.
A reproduced the original retrieval rankings and reported scores in
all three rounds. B and C used AtMem's default vector and retrieval
settings. We kept `infer=False` on additions in every run. A preflight
showed that fact extraction skipped some questions and rewrote some
statements. We wanted to search the same conversation messages.
We verified the ONNX provider during searches and found 7,404 vector
entries across 1,176 indexed base stores, using the built-in
768-dimensional Nomic Embed Text v1.5 model.

C supplied the positions of owner decisions from the story design.
The caller followed each replacement ID, including explicit reaffirmations.
Summaries and assistant echoes remained separate. The reader saw no
update labels. C measures what happens when a caller knows which record
to update. It cannot tell us how reliably an agent detects a correction.

**The engine columns are not a like-for-like ranking.** AtMem requested
ten results. LEDGE 3.5 used Momentum 0.8.0 in automatic mode with a
4,096-byte limit. We selected distinct hits in native order, then showed
them chronologically. LEDGE ran alongside A, B and C and reproduced its
original rankings and scores each time. Count that control once.
The A to B comparison includes the SDK's ranking and filtering changes
when learned search becomes active.

## Round 6 · What did a source link rescue?

Each row covers 36 stories and two readers per condition. The stale
reminder comes from the assistant. The reversal comes from the owner.
The first two columns compare retrieving the summary and owner quote
separately with following a link from the summary to its source.

| Run | Stale, separate correct | Stale, linked correct | Reversal, linked correct | Reversal below fourth | Reversal absent from native results |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original or A | 59/72 | 69/72 | 60/72 | 8 | 2 |
| B | 67/72 | 69/72 | 70/72 | 0 | 0 |
| C | 67/72 | 67/72 | 70/72 | 0 | 0 |
| LEDGE | 59/72 | 70/72 | 58/72 | 12 | 0 |

Of the 22 original linked assignments that missed the reversal, 10
were on AtMem and 12 on LEDGE. Both readers failed each miss.
**Twenty of the 22 had the reversal further down the result list.**
The four-hit display limit mattered. B and C exposed every reversal
in this condition, but the readers still made two errors each.
The benefit of the source link against a stale reminder also shrank
from ten additional correct answers on A to two on B and zero on C.

[Round 6 conditions and reader splits](results/rerun/reversal.csv)

## Round 11 · Faster trust changes came with trade-offs

Each pair below combines one AtMem configuration with the shared LEDGE
control. We changed the reliability of two reporting sources after
32 requests and measured decisions over the next 64. False switches
come from matched streams in which reliability stayed constant.
Only streams that learned the initial ordering qualified for a switch.

| Pair | Rust history | Median requests to switch | Confirmed switches | False switches | Checks | Correct / 1,536 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Original or A + LEDGE | Full | 27 | 23/24 | 1/24 | 1,218 | 1,193 |
| Original or A + LEDGE | Adaptive | 15 | 23/23 | 7/23 | 1,064 | 1,169 |
| B + LEDGE | Full | 25 | 23/23 | 1/23 | 1,237 | 1,209 |
| B + LEDGE | Adaptive | 14 | 24/24 | 7/24 | 1,067 | 1,181 |
| C + LEDGE | Full | 25 | 24/24 | 1/24 | 1,166 | 1,226 |
| C + LEDGE | Adaptive | 14 | 24/24 | 3/24 | 1,020 | 1,215 |

Looking at C alone, both policies got 629/768 right. Adaptive history
used 501 checks against 570 for full history, switched in a median
of nine requests against 23 and had zero false switches in 12 eligible
stable streams. Its search behavior took a median of 48 requests to
switch. A change in a trust estimate can precede a change in action.

[Round 11 results by policy, engine and reader](results/rerun/trust.csv)

## Round 12 · Finding a decision and using it

We counted final-message retrieval once per complete history (96
stories with two endings). Answer scores include two readers and three
initial archive states, giving 1,152 assignments per engine. The first
read used up to four hits. A fresh second call used the same question,
the synchronized archive, up to ten hits and a shorter answer prompt.
Availability, depth and prompt changed together.

| Run | Final turn in first four | Final turn in deeper results | First correct | Correct after checking all | Repaired | Damaged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original or A | 117/192 | 119/192 | 646 (56.1%) | 879 (76.3%) | 248 | 15 |
| B | 142/192 | 189/192 | 665 (57.7%) | 1,080 (93.8%) | 436 | 21 |
| C | 183/192 | 189/192 | 693 (60.2%) | 1,041 (90.4%) | 363 | 15 |
| LEDGE | 115/192 | 163/192 | 644 (55.9%) | 984 (85.4%) | 361 | 21 |

With the same SDK version, B gained 201 correct answers over A on the
second read (paired 95% interval +141 to +258). C gained 28 over B on
the first read (+9 to +47) but lost 39 on the second (−69 to −12).
All intervals here use 10,000 paired resamples of the 96 story
families, keeping each family's assignments together. They condition
on the observed answers and fitted policies.

### Where B and C diverged

Each synchronized read repeats across three initial archive states.
Counting each story, ending and reader once leaves 384 comparisons.

| Final owner decision | B correct | C correct | Only B correct | Only C correct |
| --- | ---: | ---: | ---: | ---: |
| Restored the original choice | 182/192 | 185/192 | 0 | 3 |
| Kept the intermediate choice | 178/192 | 162/192 | 19 | 3 |
| Both endings | 360/384 | 347/384 | 19 | 6 |

Both searches missed the same three endings. When the final message
was visible, readers made 19 errors with B and 32 with C across 378
comparisons. When it was missing, both had five errors in six.
Updating a record also changes which surrounding messages can appear.
We did not isolate which changes to the evidence caused the difference.

[Retrieval and verification](results/rerun/verification.csv) · [Matched endings](results/rerun/matched.csv)

### Confidence when the ending was hidden

For each incomplete archive, both opposing endings produced identical
first requests and shared the response. An exact choice could satisfy
at most one ending. Of 1,014 original first-answer errors, **at least
768 were unavoidable** under this scoring rule. There were 809 errors
out of 1,536 incomplete assignments and 205 out of 768 complete ones.
Having the complete archive available did not guarantee the reader
saw the deciding message.

| Errors among first answers rated at least 90% confident | Complete | Incomplete | All |
| --- | ---: | ---: | ---: |
| Original or A + LEDGE | 173/682 | 696/1,348 | 869/2,030 |
| B + LEDGE | 144/652 | 646/1,250 | 790/1,902 |
| C + LEDGE | 125/666 | 640/1,236 | 765/1,902 |

The 768 lower bound applies to **all** first errors. Among the 1,348
high-confidence incomplete answers, 674 pairs shared a prediction and
confidence rating. At least 674 errors followed from those identical
predictions. The decision to express high confidence was still the reader's.

Both prompts allowed `UNKNOWN`. The scorer counted it as incorrect.
The original readers used it 46 times on the first read and nine on
the second. We retained that rule for comparability. A further study
should separately score justified abstention and unnecessary refusal,
and report accuracy among answered questions alongside coverage.

[Archive and confidence splits](results/rerun/confidence.csv)

### Stale exposure and agreement

In the original misleading-ending comparison, adding an intermediate
commitment or its echo turned 15 correct answers into errors in 114
exposed AtMem assignments and 28 in 142 LEDGE assignments. Those are
the 43 original losses. B lost 43 in 184 exposed assignments and C
lost 95 in 192. This compares two initial archives, separately from
the damage a second search can cause.

Exposure varied with retrieval. In a post hoc subset of the same
112 reader and ending pairs exposed on A, B and C, 97, 91 and 91
answers respectively started correct. Stale evidence spoiled 15, 26
and 54. A deeper check recovered 9, 26 and 53. Initial guesses can be
lucky, and adding a message can displace other hits.

### Can a learner trust repeated answers?

**Agreement is a risky training label.** Among assignments in which
the first and second answers matched, both were wrong in 251/882
on A, 49/693 on B, 93/771 on C and 143/766 on LEDGE. Even when the
deeper results included the final decision, B repeated a wrong answer
in 46/690 agreements and C in 84/760. The selector learned to predict
disagreement. These counts show why a learner should track whether
the supporting evidence changed before treating agreement as confirmation.
For example, if a summary and two later replies quote the same owner
message, a learner could count one source for the claim. It could
then request a newer decision before updating a persistent preference.
This is a proposed learning rule. The rerun did not test it.

[Agreement and UNKNOWN counts](results/rerun/agreement.csv)

### How many checks should a reader spend?

| Pair | Checks per eight | Rust correct | Lowest confidence correct | Rust minus confidence, 95% interval |
| --- | ---: | ---: | ---: | ---: |
| Original or A + LEDGE | 2 | 1,472.3 | 1,467.0 | +5.3 [−34.2, +43.8] |
| Original or A + LEDGE | 4 | 1,617.8 | 1,595.4 | +22.5 [−20.8, +66.6] |
| B + LEDGE | 2 | 1,558.5 | 1,547.5 | +11.0 [−21.7, +42.7] |
| B + LEDGE | 4 | 1,739.5 | 1,736.85 | +2.65 [−37.6, +42.6] |
| C + LEDGE | 2 | 1,557.3 | 1,553.18 | +4.15 [−24.3, +32.5] |
| C + LEDGE | 4 | 1,726.0 | 1,733.5 | −7.5 [−35.6, +20.1] |

Totals are out of 2,304. Ties split the budget, giving fractional
expected counts. Differences use unrounded totals. Every interval
includes zero. We cannot establish an advantage over lowest confidence.
The GPT forecasting comparisons assigned equal priority to malformed
batches under the original rule. A and B each had one such batch.
C had two, including one new forecast that hit the token limit.
We applied the same rule to the empty output without retrying it.

[Budget results](results/rerun/budgets.csv) · [Paired intervals](results/rerun/contrasts.csv)

## Next test · Independent sources or repeated echoes?

Before collecting new cases, we propose fixing the following hypothesis.
At equal search and token budgets, discounting copies from one origin
will reduce incorrect decisions after a reversal without increasing
errors when the owner reaffirms a decision. This proposal remains open
for review. The rerun above was exploratory.

Match the number and wording of reports. Vary whether they trace to
one statement or independent observations. Cross that with an owner
who reverses or reaffirms the decision, and with availability of the
final message. Keep the test labels hidden from the learner. Compare
a repeated query, a search for an independent source and a request
for clarification. Record correct actions, justified abstentions,
newly damaged answers, repairs, false trust switches and what survives
the next handoff. Split training and testing by story family.

The public materials contain aggregate counts and adapter code. Exact
replay also requires the private stories, schedule and model records.
A second lab can use the adapters with its own cases. Any private
access would require separate agreement on scope and handling.
