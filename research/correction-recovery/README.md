# Correction and recovery across agent handoffs

**Can an agent recognize that a well-supported memory is out of date, correct
its action and leave the next agent a usable record?**

The strongest result from twelve pilot rounds was a limit of source links.
Showing the owner's original words helped readers resist a stale reminder
in 139 of 144 assignments, up from 118 when the summary and quote were
retrieved separately. A later owner reversal could still be missing. The
linked reader failed all 22 assignments in which that reversal was absent
from the first four hits.

[Research findings and open questions](FINDINGS.md) · [Phase 3 proposal](../../suites/phase3_extensions.md)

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
tables contain aggregate outcomes of separate model experiments. Repeating
those experiments requires new conversations, a reader and memory systems.
Raw conversations, answer keys, model traces and engines are excluded.

This exploratory pilot leaves the GMES kernel, official tracks, budgets,
submission format and scoring unchanged. Report results by reader and
system configuration. These cases do not support a system ranking.
