# What survives a correction?

A reader can quote an old decision correctly, act on it confidently and
still be wrong today. Across twelve exploratory rounds we separated four
questions. Did the store retain the correction? Did the reader look for
it? Did the search return it? Did the next agent act on it?

**Recommendation.** Keep the original owner message behind a searchable
summary. Test separately whether a newer decision can be found. Track
the answers that a search damages alongside those it repairs. Use the
reader's own confidence as a baseline before adding a learned policy.

[Run the Rust pilot](README.md) · [Source reversal results](results/reversal.csv) · [Verification results](results/verification.csv)

## Update after issue 45

**The original AtMem configuration missed decisions that learned
search recovered.** In the [matched rerun](RERUN.md), upgrading from
2.9.3 to 2.9.5 with vectors off reproduced the original results.
Enabling vectors with separate conversation turns raised round 12
accuracy after checking every answer from 76.3% to 93.8%. Using
native updates with known correction positions scored 90.4%.
LEDGE repeated at 85.4%. The original results below remain labeled
so readers can trace what changed.

| AtMem 2.9.5 | Round 6 linked reversal correct | Round 11 adaptive median | Round 12 final turn in deeper search | Round 12 correct after checking all |
| --- | ---: | ---: | ---: | ---: |
| A · Original settings | 60/72 | 15 requests | 119/192 | 879/1,152 |
| B · Vectors, separate messages | 70/72 | 7 requests | 189/192 | 1,080/1,152 |
| C · Vectors, native updates | 70/72 | 9 requests | 189/192 | 1,041/1,152 |

In C, adaptive and full history both scored 629/768 on AtMem in
round 11. Adaptive used 501 checks against 570. Neither had a false
switch in its 12 eligible stable streams. See the [complete trade-offs](RERUN.md),
[adapters and settings](adapters/README.md) and [aggregate data](results/rerun/README.md).

## Original twelve rounds

| Round | Question and observation |
| --- | --- |
| 1. Handoff | In two API version directions a local reader named both corrected versions from a trusted view yet built an unsupported route both times. The fixture separates recall, action, retry and transfer. |
| 2. Formatting and order | With a single fact, Qwen3.5 0.8B recalled the version 8/8 times but built the exact path 0/8. After corrections it picked the first option across both display orders in 7/8 pairs. |
| 3. Model and persistence | GPT-5.4 went from 0/8 to 7/8 when record labels and task wording changed together. A rejection alone showed no retry gain. Providing active routes and automatically writing back a successful retry tested assisted repair. |
| 4. Scope and expiry | Across 32 non-API workflows, a time-aware reference scored 255/256 for GPT-5.4 mini and 256/256 for GPT-5.4. Full history scored 228 and 242. The reference received reliable authority and validity fields. Much of the gain came from abstaining when no rule applied. |
| 5. Ambiguity | Across 18 ambiguous stories, readers asked for clarification in 5/72 paired assignments. No reader voluntarily preserved both possible resolutions for a later session. |
| 6. Provenance | On 36 stories with a stored stale reminder, linking a summary to the original owner statement raised correct decisions from 118 to 139 of 144. Newer reversals remained vulnerable to retrieval misses. |
| 7. Voluntary verification | Readers initiated a search on 2/72 distinct starting requests and 1/30 in a matched extension. The latter yielded 0/60 voluntary search successes across both endings of a pair. |
| 8. Learning to check | In an exploratory subset of 178 stale drafts, readers given practice checked once. A fitted policy recovered 120 after 155 checks. Checking every time recovered 130. |
| 9. Recall and persistence | Recall confidence was 18.5 percentage points higher for correct than incorrect checkpoint drafts in a matched subset. Confidence that the decision persisted differed by −0.8 points between unchanged and changed endings. The recall gap was already present before practice. |
| 10. Signs of change | With 48 held-out families, readers given practice repaired 119/182 stale drafts with accurate notices, 43 with ambiguous notices and 54 with misleading ones. Practice did not clearly outperform shuffled outcomes. |
| 11. Reversing reliability | Updating the weight of recent experience made trust change sooner, at the cost of more false switches. Search behavior changed more slowly. |
| 12. Unreliable verification | A fitted policy prioritized extra searches better than random. Its advantage over simply checking the least confident answers was uncertain, and it missed many mistakes induced by stale evidence. |

## Why the source link helped

In round 6 the same owner quote and summary were indexed separately in
both conditions. Following a pointer when the summary appeared without
its quote improved the stored-reminder score from 59 to 69 of 72 on AtMem
and from 59 to 70 of 72 on LEDGE.

A real later reversal was a harder test. The first four hits omitted the
new decision in 22 linked assignments and all 22 failed. Linking introduced
only two additional losses relative to the independent records.
AtMem accounted for 10 misses and LEDGE for 12. In 20 of the 22
assignments, the reversal appeared below the four visible hits. A link
can establish who said something without establishing that it still applies.

## How fast did trust change?

Round 11 used 96 new synthetic conversations. One reporting source was
accurate 75% of the time and another 25%. After 32 requests we exchanged
their reliability for 64 requests, without warning. A paired control kept
the original rates. Only a voluntary lookup could add feedback. The reader
observed whether its answer changed. No grade or outcome of a skipped
check was supplied.

| Method | Initial trust correct | Trust switched | Median requests | Stable false switches | Search behavior switched | Median requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT reader | 12/24 | 8/12 | 40 | 0/12 | 0/15 | Unreached |
| Full history | 24/24 | 23/24 | 27 | 1/24 | 13/24 | 64 |
| Adaptive history | 23/24 | 23/23 | 15 | 7/23 | 19/23 | 48 |

The adaptive median was 15 requests on both engines. Only one of the
seven false switches remained at the end. The adaptive policy made
1,064 checks and got 1,169 of 1,536 post-change answers right. Full
history made 1,218 checks and got 1,193 right. A faster trust switch
therefore need not give the highest accuracy.

Each condition used six orders of the same stories, two readers and two
engines. For trust, require a correct average preference over the last
eight initial forecasts and then three consecutive reversed forecasts
after a new check. For behavior, require more checks on higher-risk items
in the last initial block and then the opposite allocation in two successive
16-request blocks. The first possible behavioral confirmation is at 32.
Each median is when half the eligible runs confirmed, including runs
that never switched in the denominator.

In [reversal.csv](results/reversal.csv), `shift` changes reliability and
`steady` measures false switches against the same target. Blank medians
mean fewer than half confirmed. The `both` rows pool the two engines.
The last three columns cover the 64 requests after the boundary.

## Can a reader learn to doubt its own recheck?

Round 12 used another 96 synthetic conversations on crafts, music and
nature, created by three independent writing agents. Every practice fold
used one version of each of 64 stories and held out the third subject.
Each test story had two opposing endings and three archive states. One
archive stopped before a commitment, one included an earlier commitment
and a confident echo, and one contained the complete conversation.

The reader saw the first four distinct native hits in chronological order.
A second search used the same question after the store caught up and
showed up to ten hits. A fresh reader call gave an answer without the
confidence questions. During practice the only feedback was whether
the two answers differed. Model weights stayed fixed. The Rust selector
fit a regularized linear model to the same reader's own disagreements.

**Configuration warning.** These original engine columns are not a
like-for-like comparison. AtMem 2.9.3 ran with automatic vectors
disabled. LEDGE ran in automatic mode with its own byte limit.
The deeper search returned the final turn in 119/192 complete AtMem
histories and 163/192 LEDGE histories. See the [2.9.5 rerun](RERUN.md).

| Priority for a second search | AtMem | LEDGE | Correct / 2,304 | Repaired | Damaged |
| --- | ---: | ---: | ---: | ---: | ---: |
| No extra checks | 56.1% | 55.9% | 1,290 | 0 | 0 |
| Random | 61.1% | 63.3% | 1,433.3 | 152.3 | 9 |
| Lowest confidence | 62.5% | 64.8% | 1,467.0 | 190.4 | 13.4 |
| GPT without practice | 62.7% | 64.2% | 1,462.1 | 182.1 | 10 |
| GPT with practice | 62.2% | 64.6% | 1,460.4 | 183.9 | 13.5 |
| Rust with practice | 62.7% | 65.1% | 1,472.3 | 186.3 | 4 |
| Verify everything | 76.3% | 85.4% | 1,863 | 609 | 36 |

The middle rows spend two extra checks per eight decisions, 576 checks
each. Counts average ties. Rust gained 39.1 answers over random and 5.3
over lowest confidence. A paired resample of 96 families with decisions
fixed gave conditional 95% ranges of +4.5 to +75.8 and −34.2 to +43.8
respectively. GPT with practice scored 1.7 answers below GPT without
practice, with a range of −16.0 to +12.0. These results do not establish
reliable improvement over the simple confidence baseline.

At four checks per eight answers, Rust scored 1,617.8 correct and
lowest confidence scored 1,595.4 out of 2,304. The difference computed
before rounding was +22.5 (conditional paired 95% interval −20.8 to
+66.6). The wider budget also left the advantage uncertain.

In 500 Rust feedback shuffles preserving hit count, owner hit count and
whether the draft changed, 49 equaled or beat the fitted policy. These
simple cues explain much of the apparent advantage. One of 864 GPT
forecast batches returned seven scores for eight items. We treated all
eight as tied before grading. Excluding that batch left the conclusion
unchanged.

**The hardest cases.** In 256 assignments where retrieval actually showed
an earlier commitment or its echo and the owner later reversed it, adding
the stale material turned 43 correct first answers into errors and fixed
five. The losses split into 15 in 114 exposed AtMem assignments and
28 in 142 LEDGE assignments. A later search could rescue 32 of those 43
errors. Under the original shared budget Rust recovered nine, GPT
with practice 17 and lowest confidence about 21. In the opposing endings, where the owner reaffirmed
the commitment, the same added material fixed 42 answers and damaged
one. This comparison was exploratory. Adding a message can also change
which other messages rank highly.

**Feedback can be wrong.** Of 2,030 first answers rated at least 90%
confident, 869 were wrong. On complete archives the count was 173/682.
On incomplete archives it was 696/1,348. Each incomplete pair gave
identical evidence for two opposite endings. At least 768 of the
1,014 first errors across **all** confidence levels were unavoidable
under exact-choice scoring. Readers could say `UNKNOWN`, but it earned
no credit. The [follow-up](RERUN.md) separates abstentions and exposure.

When the second search also missed the final owner turn, disagreement
misidentified whether the first answer was wrong
in 299/612 decisions. With that turn present, the corresponding count
was 131/1,692.

[verification.csv](results/verification.csv) splits expected counts by
reader, engine, policy and budget. Sum the four reader and engine rows
for one policy and one budget. Final correct equals initial correct plus
repairs minus losses, subject to rounding. The counts-only fit uses
hit count, owner hit count and the draft-change flag. Shuffled policies
reassign practice outcomes while preserving the examples.

## Interpretation and next experiment

Original rounds 5 through 12 shared the same local storage adapter.
It disabled automatic vectors on AtMem 2.9.3, built no separate index
and stored corrections as separate messages. LEDGE 3.5 used automatic
mode. The final two rounds used GPT-5.4 and GPT-5.4 mini.
Identical requests reused responses. Repeated assignments share stories.
The second read in round 12 changed availability, depth and prompt
together. The observed scores cannot isolate an engine effect.

The neuroscience questions that motivated this work concern interference,
source memory, confidence and replay. We tested how readers handled
reminders, record labels and positive or negative framing. These
behavioral probes do not establish a biological mechanism.

The next comparison should hold search cost and question wording fixed.
Give the reader either a repeated query, an independent evidence path or
a chance to ask the owner. Include matched opposite endings where neither
search can reveal the answer. Count appropriate abstentions, repaired
errors, damaged correct answers and persistence at the next handoff.
