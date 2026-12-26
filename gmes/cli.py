"""Command-line interface for GMES v1.0 (`python -m gmes <command>`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Sequence

from . import EXTRACTOR_TIERS, TRACKS
from .blinding import commit_verdict, create_blind_packet, reconcile_and_unblind
from .budget import DEFAULT_MAX_BYTES, DEFAULT_MAX_TOOL_CALLS, DEFAULT_MAX_TURNS, DEFAULT_TRACK1A_K
from .cohort import export_cohort
from .prepare import PINNED_DATASETS, prepare_dataset
from .readers import BACKENDS, REASONING_EFFORTS, read_run
from .runner import run_cohort
from .stats import build_report
from .validate import validate_repo

_CONVERTERS = {"locomo": "locomo.py", "longmemeval-v2": "longmemeval_v2.py", "beam": "beam.py"}
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_EXCL_ARG = (("--exclude", "--exclude-file"), {"dest": "exclude", "type": Path, "nargs": "+", "action": "extend", "default": []})


def _add(p: argparse.ArgumentParser, specs: list[tuple[tuple[str, ...], dict[str, Any]]]) -> None:
    for flags, kw in specs:
        p.add_argument(*flags, **kw)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gmes", description="GMES v1.0 reference runner (https://gmes.dev)")
    sub = p.add_subparsers(dest="cmd", required=True)
    _add(sub.add_parser("prepare", help="Fetch and SHA-256 verify a pinned dataset"), [
        (("--dataset",), {"choices": sorted(PINNED_DATASETS), "default": "longmemeval-s"}),
        (("--out",), {"type": Path, "default": Path("data")}), (("--url",), {"default": None}), (("--sha256",), {"default": None}),
    ])
    _add(sub.add_parser("convert", help="Convert external benchmarks via plugins/converters/"), [
        (("--suite",), {"choices": sorted(_CONVERTERS), "default": None}), (("--plugin",), {"type": Path, "default": None}),
        (("--source",), {"type": Path, "required": True}), (("--cohort",), {"required": True}), (("--n",), {"type": int, "default": None}),
        (("--abs-quota",), {"type": int, "default": 0}), (("--seed",), {"default": "gmes-v1-cohort"}), _EXCL_ARG, (("--out",), {"type": Path, "required": True}),
    ])
    _add(sub.add_parser("export", help="Export a blind cohort with multi-lab exclusions"), [
        (("--source",), {"type": Path, "required": True}), (("--suite",), {"type": Path, "default": None}), (("--cohort",), {"default": None}),
        (("--n",), {"type": int, "default": None}), (("--abs-quota",), {"type": int, "default": None}), (("--seed",), {"default": None}),
        _EXCL_ARG, (("--out",), {"type": Path, "required": True}),
    ])
    _add(sub.add_parser("run", help="Run an adapter with physical two-stage causal isolation"), [
        (("--cohort",), {"type": Path, "required": True}), (("--track",), {"choices": TRACKS, "required": True}), (("--adapter",), {"required": True}),
        (("--name",), {"default": "reference-system"}), (("--extractor-tier",), {"choices": EXTRACTOR_TIERS, "default": "zero_llm"}),
        (("--ingest-llm",), {"default": "none"}), (("--embeddings",), {"default": "none"}), (("--reranker",), {"default": "none"}),
        (("--prior-exposure-declared",), {"action": "store_true"}), (("--unmetered-cost",), {"action": "store_true"}),
        (("--max-items",), {"type": int, "default": DEFAULT_TRACK1A_K}), (("--max-bytes",), {"type": int, "default": DEFAULT_MAX_BYTES}),
        (("--max-turns",), {"type": int, "default": DEFAULT_MAX_TURNS}), (("--max-tool-calls",), {"type": int, "default": DEFAULT_MAX_TOOL_CALLS}),
        (("--max-active-bytes", "--max-tool-bytes"), {"dest": "max_active_bytes", "type": int, "default": None}),
        (("--ingest-batch-size",), {"type": int, "default": 0}), (("--reader-backend",), {"choices": BACKENDS, "default": None}),
        (("--reader-model",), {"default": "mock-grounded-v1"}), (("--reader-provider",), {"default": None}),
        (("--reader-reasoning-effort",), {"choices": REASONING_EFFORTS, "default": None}),
        (("--reader-max-tokens",), {"type": int, "default": 1024}), (("--timeout",), {"type": float, "default": 300.0}),
        (("--out",), {"type": Path, "required": True}),
    ])
    _add(sub.add_parser("read", help="Generate cohort-locked reader answers"), [
        (("--run",), {"type": Path, "required": True}), (("--cohort",), {"type": Path, "required": True}), (("--backend",), {"choices": BACKENDS, "default": "mock"}),
        (("--model",), {"default": "mock-grounded-v1"}), (("--provider",), {"default": None}),
        (("--reasoning-effort",), {"choices": REASONING_EFFORTS, "default": None}), (("--max-tokens",), {"type": int, "default": 1024}),
        (("--out",), {"type": Path, "required": True}),
    ])
    _add(sub.add_parser("blind", help="Create a cryptographically permuted blind packet"), [
        (("--reads",), {"type": Path, "nargs": "+", "required": True}), (("--cohort",), {"type": Path, "required": True}),
        (("--gold",), {"type": Path, "required": True}), (("--out",), {"type": Path, "required": True}),
    ])
    _add(sub.add_parser("commit", help="Compute SHA-256 pre-commitment for a verdict"), [(("--verdict",), {"type": Path, "required": True}), (("--out",), {"type": Path, "required": True})])
    _add(sub.add_parser("grade", help="Reconcile graders and unblind ITT dispositions"), [
        (("--blind",), {"type": Path, "required": True}), (("--verdicts",), {"type": Path, "nargs": "*", "default": []}),
        (("--commits",), {"type": Path, "nargs": "*", "default": []}), (("--grader-plugin",), {"type": Path, "default": None}),
        (("--grader-id",), {"default": "deterministic-v2"}), (("--grader-lab",), {"default": "PluginGrader"}),
        (("--adjudicated",), {"type": Path, "default": None}), (("--out",), {"type": Path, "default": None}),
    ])
    _add(sub.add_parser("stats", help="Compute exact McNemar stats and report"), [
        (("--graded",), {"type": Path, "required": True}), (("--unseen-verified",), {"action": "store_true"}), (("--out",), {"type": Path, "required": True}),
    ])
    _add(sub.add_parser("validate", help="Run CI gates: <= 2,000 LOC, stdlib AST, schemas"), [(("--repo",), {"type": Path, "default": Path(".")})])
    return p


def _run_plugin(script: Path, args: list[str]) -> int:
    if not script.is_file():
        raise FileNotFoundError(f"Plugin script not found: {script}")
    return subprocess.run([sys.executable, str(script), *args], check=False).returncode


def main(argv: Sequence[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if a.cmd == "prepare":
        print(json.dumps(prepare_dataset(a.dataset, a.out, url_override=a.url, expected_sha256=a.sha256)))
    elif a.cmd == "convert":
        if bool(a.suite) == bool(a.plugin):
            raise ValueError("Specify exactly one of --suite or --plugin")
        script = a.plugin or (Path(__file__).resolve().parents[1] / "plugins" / "converters" / _CONVERTERS[a.suite])
        pargs = ["--source", str(a.source), "--cohort", a.cohort, "--out", str(a.out), "--abs-quota", str(a.abs_quota), "--seed", a.seed]
        pargs += (["--n", str(a.n)] if a.n is not None else []) + [x for ex in a.exclude for x in ("--exclude-file", str(ex))]
        return _run_plugin(script, pargs)
    elif a.cmd == "export":
        res = export_cohort(a.source, a.out, cohort_id=a.cohort, n=a.n, abs_quota=a.abs_quota, seed=a.seed, exclude_paths=a.exclude, suite_path=a.suite)
        print(json.dumps({"cohort_id": res["cohort_id"], "n": res["n_assigned"], "exclusions": res["exclusions_count"], "manifest_sha256": res["manifest_sha256"]}))
    elif a.cmd == "run":
        res = run_cohort(
            a.cohort, a.adapter, a.out, track=a.track, system_name=a.name, extractor_tier=a.extractor_tier,
            ingest_llm=a.ingest_llm, embeddings=a.embeddings, reranker=a.reranker, prior_exposure_declared=a.prior_exposure_declared,
            cost_metered=not a.unmetered_cost, timeout_s=a.timeout, max_items=a.max_items, max_bytes=a.max_bytes,
            max_turns=a.max_turns, max_tool_calls=a.max_tool_calls, max_active_bytes=a.max_active_bytes,
            ingest_batch_size=a.ingest_batch_size, reader_backend=a.reader_backend, reader_model=a.reader_model,
            reader_provider=a.reader_provider, reader_max_tokens=a.reader_max_tokens, reader_reasoning_effort=a.reader_reasoning_effort,
        )
        print(json.dumps({"system": res["system"]["name"], "track": res["track"], "dispositions": res["dispositions"], "anchor_ms": res["hardware"]["calibration_anchor_ms"]}))
    elif a.cmd == "read":
        res = read_run(a.run, a.cohort, a.out, backend=a.backend, model=a.model, provider=a.provider, max_tokens=a.max_tokens, reasoning_effort=a.reasoning_effort)
        print(json.dumps({"reader_profile_sha256": res["reader_profile_sha256"], "dispositions": res["dispositions"]}))
    elif a.cmd == "blind":
        print(json.dumps(create_blind_packet(a.reads, a.cohort, a.gold, a.out)))
    elif a.cmd == "commit":
        print(json.dumps(commit_verdict(a.verdict, a.out)))
    elif a.cmd == "grade":
        verdicts, commits = list(a.verdicts), list(a.commits)
        if a.grader_plugin is not None:
            if commits:
                raise ValueError("Confirmatory --commits cannot be combined with on-the-fly --grader-plugin; run plugin + gmes commit before grading")
            if not _SAFE_ID_RE.match(a.grader_id) or ".." in a.grader_id:
                raise ValueError(f"Unsafe grader_id: {a.grader_id!r}")
            pv = a.blind / f"verdict_{a.grader_id}.json"
            if (rc := _run_plugin(a.grader_plugin, ["--packet", str(a.blind / "blind_packet.json"), "--out", str(pv), "--grader-id", a.grader_id, "--grader-lab", a.grader_lab])) != 0:
                return rc
            verdicts.insert(0, pv)
        if not verdicts:
            raise ValueError("grade requires --verdicts or --grader-plugin")
        res = reconcile_and_unblind(a.blind, verdicts, commit_paths=commits, adjudicated_path=a.adjudicated, out_path=a.out)
        print(json.dumps({"inter_rater": res["inter_rater"], "systems": {k: v["dispositions"] for k, v in res["systems"].items()}}))
    elif a.cmd == "stats":
        res = build_report(a.graded, a.out, unseen_verified=a.unseen_verified)
        print(json.dumps({"confirmatory": res["confirmatory"], "systems": [(s["name"], s["itt_accuracy"], s["equivalence_tier"]) for s in res["systems"]]}))
    elif a.cmd == "validate":
        ok, errs, info = validate_repo(a.repo)
        print(json.dumps({"ok": ok, "core_loc": info["core_loc"], "limit": info["core_loc_limit"], "errors": errs}))
        return 0 if ok else 1
    return 0
