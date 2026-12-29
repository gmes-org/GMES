# AtMem and LEDGE research adapters

These are the local Python integrations used for the
[correction and recovery experiments](../FINDINGS.md). They operate on
role-prefixed conversation turns. They contain no reader, answer keys or
official GMES track logic.

| Adapter snapshot | AtMem | Automatic vectors | Owner corrections |
| --- | --- | --- | --- |
| [Original, rounds 5 through 12](original/engines.py) | 2.9.3 | Off | Add each message |
| [Rerun A](rerun/engines.py) | 2.9.5 | Off | Add each message |
| [Rerun B](rerun/engines.py) | 2.9.5 | On | Add each message |
| [Rerun C](rerun/engines.py) | 2.9.5 | On | Update the current owner decision |

The original integration followed the message path in the
[Recall Relay local adapter](https://github.com/aetna000/recall-relay/blob/16309f64043b8c9b27452f161ae082808d3d23ae/adapters/atmem_local.py).
It set `auto_vectors=False` on both write and read. No separate vector index
was built. All configurations used isolated SQLite histories, `user_id="pilot"`,
one-based turn metadata, and `infer=False` on additions to preserve conversation
text. B and C left vector creation and search at AtMem defaults. Fact extraction
remained disabled, since it can skip or rewrite messages.

B and C used the built-in 768-dimensional Nomic Embed Text v1.5 model.
The rerun checks the active ONNX model digest, dimension, entry count and
index freshness. It also observes the provider at search time so a silent
fallback fails the run. These checks depend on AtMem 2.9.5 internals.

LEDGE 3.5 used Momentum CLI 0.8.0 on macOS arm64. Each history had a separate
home. The adapter wrote each message with `m mem remember` and a turn-specific
source ID, then called `m mem recall --mode auto --max-bytes 4096 --json`.
It checked that the reported engine was `l3.5`. AtMem requested 10 results.
Both adapters validated the returned text, selected the first four distinct
turns in native rank order and presented them chronologically. The deeper
round 12 read used up to ten distinct ranked turns on the full history.

## Try the synthetic check

Run from this directory with Python 3.12 and assertions enabled. The example
uses separate environments for the two releases. The download installs the
pinned model in the default AtMem home. B and C require that model and the
ONNX provider. An active Ollama installation serving `nomic-embed-text` can
change AtMem's automatic selection. In that case use a clean machine or
environment where that service is unavailable.

```sh
python3.12 -m venv .venv/295
.venv/295/bin/python -m pip install atmem==2.9.5
.venv/295/bin/python smoke.py A
.venv/295/bin/atmem semantic download
.venv/295/bin/python smoke.py B C

python3.12 -m venv .venv/293
.venv/293/bin/python -m pip install atmem==2.9.3
.venv/293/bin/python smoke.py original
```

[smoke.py](smoke.py) creates fresh temporary stores for a seven-turn lamp
example. It checks turn IDs and packet text. C must retrieve the last decision
and exclude the two superseded versions. This checks the adapter independently
of the private study materials. No reader API calls are made.

Both archived scripts check the Momentum archive before selecting an engine.
For AtMem alone the example verifies the script digest and omits just that
archive check in a temporary copy. To exercise the untouched scripts and
both engines, add `--tools /path/to/tools` to the smoke command. Supply
the original archive and executable at the paths below. No vendor binary
is distributed here.

| Path under tools | SHA-256 |
| --- | --- |
| `momentum.tar.gz` | `24349b1b5c4297c777bc8db1ec205d91928c4a6be7785ba2d28ff71bd7602322` |
| `ledge/m` | `78113f42e5b4c4b58fab855163f48d80bb8e374bdb4a744e46447ca883e25951` |

## Run a new batch

The rerun reads its configuration from the current working directory,
for example `B/runs/correction/round12/`. Use a fresh directory per arm and
round. Each needs `tools/` as above, a `preflight/home/` for the local SDK
(with `.atmem/models` for B and C), and `update-positions.json`. Use an
empty JSON object for A and B. The original script requires only `tools/`.
The source files can stay in this directory.

Pass a JSON array filename to `python /path/to/engines.py jobs.json`.
Each object has an `engine` of `atmem` or `ledge`, a list of role-prefixed
strings in `turns`, and a `query` string. Round 6 optionally adds one
`save` message to a copy before querying. The adapter writes `jobs.json.out`
in request order with `ranked`, `top` and `packet` fields. The local
`stores/` and `packets/` caches contain input text. Keep them private and
start fresh when changing any settings.

For C, map each history to the one-based positions of later owner
decisions. The first turn establishes the original record. Each update
targets its current ID and retains the returned replacement ID. The
following Python fragment constructs the entry for the synthetic example.

```python
import hashlib
import json
from smoke import TURNS

key = hashlib.sha256(json.dumps(TURNS, sort_keys=True).encode()).hexdigest()[:22]
positions = {key: [5, 7]}
```

- Round 6 updated turn 4 only when it contained the owner's quote.
  An owner reversal in `save` updated the active record. A summary alone
  or an assistant reminder was added as a separate message.
- Round 11 used the annotated owner decision turns after the first, including
  the final decision even when it reaffirmed an earlier choice.
- Round 12 updated turns 5 and 7 when present. The shortened histories
  contained four or six turns.

The caller provided these positions from the story design. The readers
received only the chosen evidence. C tests the effect of known update
relationships and cannot measure automatic detection of corrections.
