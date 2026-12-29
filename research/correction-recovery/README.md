# Correction and recovery across agent handoffs

**Can an agent recognize that a well-supported memory is out of date, correct
its action and leave the next agent a usable record?**

**The search settings changed what readers could recover.** In a
[matched rerun of rounds 6, 11 and 12](RERUN.md), enabling AtMem's
learned search raised final-message retrieval from 119 to 189 of 192
complete histories on the deeper check. With separate messages,
accuracy after checking every answer rose from 76.3% to 93.8%.
Explicit updates put more final decisions in the first four hits,
but readers made more errors on the deeper check than with separate
messages. These results describe the tested configurations.

[Original findings](FINDINGS.md) · [Adapter code and synthetic check](adapters/README.md) · [Rerun data](results/rerun/README.md) · [Phase 3 proposal](../../suites/phase3_extensions.md)

## Try the handoff test

From the GMES root, use Rust and Cargo with support for version 4 lockfiles.
The controls run locally with no service or model credentials.

```sh
cd research/correction-recovery
cargo build --locked --bins --examples
cargo test --locked --all-targets
out=$(mktemp -d)
for policy in reference first last transient
do
  target/debug/correction-pilot run target/debug/fixture "$policy" > "$out/$policy.json"
done
printf 'Reports in %s\n' "$out"
```

Compare `reference` and `transient`. Both fix the retired route on two
of two retries. Only the reference saves the repair for a fresh reader.
The transient control should score zero of two on the subsequent handoff.
The [adapter protocol](docs/HANDOFF.md) also covers partial changes, noise,
missing facts and authorized rollbacks. It includes commands to export
38 development probes for the GMES 1A and 1B reference adapters.

## Use the research tools

Each Rust example accepts a JSON array on standard input and writes JSON
to standard output. Run the linked examples from this directory.

| Question | Tool |
| --- | --- |
| Did retrieval return the decisive owner message? | [Render linked evidence and score what was visible](docs/FRESHNESS.md) |
| Was the draft right when recorded, and is the decision still current? | [Score paired confidence forecasts](docs/CONFIDENCE.md) |
| How quickly does trust change when a source becomes unreliable? | [Compare full and adaptive histories](docs/ADAPT.md) |
| Will a second search disagree with the first? | [Fit on the reader's own prior searches](docs/DISTRUST.md) |
| How should equally ranked requests share a fixed budget? | [Allocate extra checks](docs/DISTRUST.md#compare-search-priorities) |

## Scope and reproduction

The handoff fixture tests the evaluator. It has deliberately simple policies
and public development cases. The other examples implement individual
measurements and decision rules for use with a lab's own adapter. The
[reversal](results/reversal.csv) and [verification](results/verification.csv)
tables contain the original observations. The [rerun tables](results/rerun/README.md)
keep those observations separate from the follow-up. The optional Python
adapters include a synthetic example for testing retrieval with local
engine installations. The Rust fixture requires neither engine.
Raw conversations, answer keys, model traces and engine binaries are excluded.

This exploratory pilot leaves the GMES kernel, official tracks, budgets,
submission format and scoring unchanged. Report results by reader and
system configuration. These cases do not support a system ranking.
