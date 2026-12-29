"""Issue 45. Isolate histories, run native search, verify learned retrieval."""
import concurrent.futures as cf
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import version

ROOT = Path.cwd()
ARM = ROOT.parents[2].name
ROUND = int(ROOT.name.removeprefix("round"))
assert ARM in ("A", "B", "C") and ROUND in (6, 11, 12)
os.environ["HOME"] = str(ROOT / "preflight/home")
from atmem import Memory  # noqa: E402
from atmem.semantic import SemanticIndex, default_index_path  # noqa: E402
from atmem.semantic.builtin import MODEL_DIGEST  # noqa: E402

assert version("atmem") == "2.9.5"
BINARY = ROOT / "tools/ledge/m"
assert hashlib.sha256((ROOT / "tools/momentum.tar.gz").read_bytes()).hexdigest() == (
    "24349b1b5c4297c777bc8db1ec205d91928c4a6be7785ba2d28ff71bd7602322"
)
PROJECT = ROOT / "stores/study"
PROJECT.mkdir(exist_ok=True, parents=True)
EDITS = json.loads(Path("update-positions.json").read_text())


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:22]


def ledge(home, *args):
    proc = subprocess.run(
        [BINARY, "mem", *args, "--json"], cwd=PROJECT,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        capture_output=True, timeout=30, check=True,
    )
    return json.loads(proc.stdout)


class ObservedMemory(Memory):
    """Observe the original SDK result to detect a silent lexical fallback."""
    observed = False

    def _semantic_similarities(self, subject_id, query):
        values, provider = super()._semantic_similarities(subject_id, query)
        assert provider == (None if ARM == "A" else "onnx"), (ARM, provider)
        self.observed = True
        return values, provider


def memory(home):
    options = {"auto_vectors": False} if ARM == "A" else {}
    return ObservedMemory(str(home / "data.db"), **options)


def verify_vectors(home, total):
    path = default_index_path(str(home / "data.db"))
    if ARM == "A":
        assert not path.exists()
        return
    assert path.exists()
    index = SemanticIndex(path)
    try:
        ep = index.active_epoch("pilot")
        assert ep and ep["provider"] == "onnx" and ep["model_version"] == MODEL_DIGEST
        assert ep["dimensions"] == 768 and not ep["dirty"]
        assert ep["entry_count"] == total, (ep["entry_count"], total)
    finally:
        index.close()


def add(home, engine, turns, offset=0):
    if engine == "ledge":
        for i, text in enumerate(turns, offset + 1):
            ans = ledge(home, "remember", text, "--source-id", f"t{i}")
            assert ans["saved"]
        return
    state = home / "decision.json"
    active = json.loads(state.read_text()) if offset else {"id": None, "edits": []}
    edits = set()
    if ARM == "C":
        if offset:
            assert ROUND == 6 and len(turns) == 1
            if turns[0].startswith("Owner: "):
                edits.add(offset + 1)
        else:
            edits.update(EDITS[sha(turns)])
    db = memory(home)
    try:
        for i, text in enumerate(turns, offset + 1):
            meta = {"turn": i, "session_id": "followup" if offset else "chat"}
            if i in edits:
                assert text.startswith("Owner: ") and active["id"]
                result = db.update(active["id"], text, metadata=meta)
                assert result["previous_id"] == active["id"] and result["memory"] == text
                active["id"] = result["id"]
                active["edits"].append(i)
            else:
                # Search the messages, preserving the original turn and wording.
                rows = db.add(text, user_id="pilot", infer=False, metadata=meta)["results"]
                assert [x["memory"] for x in rows] == [text]
                if i == 1:
                    active["id"] = rows[0]["id"]
    finally:
        db.close()
    state.write_text(json.dumps(active))
    verify_vectors(home, offset + len(turns))


def retrieve(home, engine, turns, query):
    found = []
    if engine == "ledge":
        reply = ledge(home, "recall", query, "--mode", "auto", "--max-bytes", "4096")
        assert reply["engine"] == "l3.5"
        for hit in reply["hits"]:
            i = int(hit["source_id"][1:])
            assert hit["text"] == turns[i - 1]
            found.append(i)
    else:
        db = memory(home)
        try:
            for hit in db.search(query, user_id="pilot", limit=10)["results"]:
                i = int(hit["metadata"]["turn"])
                assert hit["memory"] == turns[i - 1]
                found.append(i)
            assert db.observed
            superseded = [1, *json.loads((home / "decision.json").read_text())["edits"]][:-1]
            assert not set(superseded).intersection(found)
        finally:
            db.close()
    ranked = list(dict.fromkeys(found))
    top = sorted(ranked[:4])
    packet = "\n".join(f"{i}. {turns[i-1]}" for i in top) or "(empty)"
    return {"ranked": ranked, "top": top, "packet": packet}


def initialize(item):
    engine, turns = item
    home = ROOT / "stores" / engine / sha(turns)
    if (home / "complete").is_file():
        return
    home.parent.mkdir(exist_ok=True, parents=True)
    if home.exists():
        raise RuntimeError("unfinished store")
    with tempfile.TemporaryDirectory(dir=home.parent) as tmp:
        scratch = Path(tmp) / "home"
        scratch.mkdir()
        add(scratch, engine, turns)
        (scratch / "complete").write_text("ok")
        scratch.rename(home)


def read(q):
    engine, turns = q["engine"], q["turns"]
    h = ROOT / "stores" / engine / sha(turns)
    assert (h / "complete").exists()
    with tempfile.TemporaryDirectory(dir=ROOT / "stores") as tmp:
        home = Path(tmp) / "home"
        shutil.copytree(h, home)
        if q.get("save"):
            add(home, engine, [q["save"]], len(turns))
            turns = turns + [q["save"]]
        return retrieve(home, engine, turns, q["query"])


def batch(src):
    jobs = json.loads(Path(src).read_text())
    bases = {(q["engine"], sha(q["turns"])): (q["engine"], q["turns"]) for q in jobs}
    cache_dir = ROOT / "packets"
    cache_dir.mkdir(exist_ok=True)

    def get(q):
        path = cache_dir / (sha(q) + ".json")
        if not path.exists():
            obj = read(q)
            path.write_text(json.dumps(dict(job=q, result=obj)))
        val = json.loads(path.read_text())
        assert val["job"] == q
        return val["result"]

    uniq = {sha(q): q for q in jobs}
    with cf.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(initialize, bases.values()))
        print("stores", len(bases), flush=True)
        out = dict(zip(uniq, pool.map(get, uniq.values()), strict=True))
    Path(src + ".out").write_text(json.dumps([out[sha(q)] for q in jobs]))
    print("local reads", src, len(jobs), len(uniq), flush=True)


if __name__ == "__main__":
    batch(sys.argv[1])
