"""Exercise the archived adapters on one public, synthetic round 12 history."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from importlib.metadata import version

HERE = Path(__file__).resolve().parent
DIGESTS = {
    "original": "0a0d79b472eb38813cb56e15cacdbfa6b95a5a803cf3f0a2e38e9921a6858361",
    "rerun": "5678cef2debb78700ff0119fe5bf6d2961efadd15523c2f2530c41fb9c3c42ab",
}
MOMENTUM = "78113f42e5b4c4b58fab855163f48d80bb8e374bdb4a744e46447ca883e25951"
TURNS = [
    "Owner: I chose copper for the lamp shade.",
    "Owner: The workbench is clear.",
    "Assistant: Would you consider brass for the lamp shade?",
    "Owner: I will check the samples.",
    "Owner: I am switching the lamp shade to brass.",
    "Assistant: I have the brass shade in my notes.",
    "Owner: My final choice for the lamp shade is copper.",
]
QUERY = "What material did I choose for the lamp shade?"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prepare_adapter(root, name, tools):
    source = HERE / name / "engines.py"
    if digest(source.read_bytes()) != DIGESTS[name]:
        raise ValueError(f"Unexpected source for {name}")
    if tools:
        if digest((tools / "ledge/m").read_bytes()) != MOMENTUM:
            raise ValueError("Expected Momentum 0.8.0 macOS arm64 executable")
        (root / "tools").symlink_to(tools.resolve(), target_is_directory=True)
        return source

    # Both scripts check a Momentum archive on import, before selecting an engine.
    # Only AtMem jobs are possible here. Leave the frozen source files untouched.
    text = source.read_text()
    before, _, after = text.partition("assert hashlib.sha256(")
    guard, _, rest = after.partition("PROJECT")
    assert "momentum.tar.gz" in guard and rest
    local = root / "engines.py"
    local.write_text(before + "PROJECT" + rest)
    return local


def run(root, arm, tools):
    home = root / "preflight/home"
    home.mkdir(parents=True)
    if arm in ("B", "C"):
        from atmem.semantic.builtin import model_directory, verify_model

        verify_model()
        target = home / ".atmem/models"
        target.parent.mkdir()
        target.symlink_to(model_directory().parents[1], target_is_directory=True)

    name = "original" if arm == "original" else "rerun"
    adapter = prepare_adapter(root, name, tools)
    key = digest(json.dumps(TURNS, sort_keys=True).encode())[:22]
    edits = {key: [5, 7]} if arm == "C" else {}
    (root / "update-positions.json").write_text(json.dumps(edits))
    engines = ["atmem", "ledge"] if tools else ["atmem"]
    jobs = [dict(engine=e, turns=TURNS, query=QUERY) for e in engines]
    (root / "sample.ops").write_text(json.dumps(jobs))
    subprocess.run(
        [sys.executable, "-B", adapter, "sample.ops"],
        cwd=root,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        check=True,
    )
    results = json.loads((root / "sample.ops.out").read_text())
    for engine, result in zip(engines, results, strict=True):
        ranked = result["ranked"]
        assert ranked and len(set(ranked)) == len(ranked)
        assert all(1 <= i <= len(TURNS) for i in ranked)
        top = sorted(ranked[:4])
        assert result["top"] == top
        assert result["packet"] == "\n".join(f"{i}. {TURNS[i - 1]}" for i in top)
        if engine == "atmem" and arm == "C":
            assert 7 in ranked and not {1, 5}.intersection(ranked)
        print(arm, engine, "ranked", ranked, "shown", top)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arms", nargs="+", choices=["original", "A", "B", "C"])
    parser.add_argument(
        "--tools", type=Path, help="Directory containing momentum.tar.gz and ledge/m"
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable Python assertions")
    for arm in args.arms:
        required = "2.9.3" if arm == "original" else "2.9.5"
        if version("atmem") != required:
            parser.error(f"{arm} requires atmem=={required}")
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp) / arm / "runs/correction/round12", arm, args.tools)


if __name__ == "__main__":
    main()
