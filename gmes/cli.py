"""Command-line interface for GMES v1.0 (`python -m gmes <command>`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from . import EXTRACTOR_TIERS, TRACKS
from .blinding import commit_verdict, create_blind_packet, reconcile_and_unblind
from .budget import DEFAULT_MAX_BYTES, DEFAULT_MAX_TOOL_CALLS, DEFAULT_MAX_TURNS, DEFAULT_TRACK1A_K
from .cohort import export_cohort
from .prepare import PINNED_DATASETS, prepare_dataset
from .readers import BACKENDS, REASONING_EFFORTS, read_run
from .runner import run_cohort
from .stats import build_report
from .validate import validate_repo


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gmes", description="GMES v1.0 reference runner (https://gmes.dev)")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("prepare", help="Download and SHA-256 verify a pinned benchmark dataset")
    pr.add_argument("--dataset", choices=sorted(PINNED_DATASETS), default="longmemeval-s")
    pr.add_argument("--out", type=Path, default=Path("data"))
    pr.add_argument("--url", default=None)
    pr.add_argument("--sha256", default=None)

    e = sub.add_parser("export", help="Export a deterministic blind cohort with multi-lab prior-exposure union")
    e.add_argument("--source", type=Path, required=True)
    e.add_argument("--suite", type=Path, default=None)
    e.add_argument("--cohort", default=None)
    e.add_argument("--n", type=int, default=None)
    e.add_argument("--abs-quota", type=int, default=None)
    e.add_argument("--seed", default=None)
    e.add_argument("--exclude", "--exclude-file", dest="exclude", type=Path, nargs="+", action="extend", default=[])
    e.add_argument("--out", type=Path, required=True)

    r = sub.add_parser("run", help="Run an adapter with physical two-stage JSONL causal isolation")
    r.add_argument("--cohort", type=Path, required=True)
    r.add_argument("--track", choices=TRACKS, required=True)
    r.add_argument("--adapter", required=True)
    r.add_argument("--name", default="reference-system")
    r.add_argument("--extractor-tier", choices=EXTRACTOR_TIERS, default="zero_llm")
    r.add_argument("--ingest-llm", default="none")
    r.add_argument("--embeddings", default="none")
    r.add_argument("--reranker", default="none")
    r.add_argument("--prior-exposure-declared", action="store_true")
    r.add_argument("--unmetered-cost", action="store_true")
    r.add_argument("--max-items", type=int, default=DEFAULT_TRACK1A_K)
    r.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    r.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS)
    r.add_argument("--max-tool-calls", type=int, default=DEFAULT_MAX_TOOL_CALLS)
    r.add_argument("--max-active-bytes", "--max-tool-bytes", dest="max_active_bytes", type=int, default=None)
    r.add_argument("--ingest-batch-size", type=int, default=0)
    r.add_argument("--reader-backend", choices=BACKENDS, default=None)
    r.add_argument("--reader-model", default="mock-grounded-v1")
    r.add_argument("--reader-provider", default=None)
    r.add_argument("--reader-reasoning-effort", choices=REASONING_EFFORTS, default=None)
    r.add_argument("--reader-max-tokens", type=int, default=1024)
    r.add_argument("--timeout", type=float, default=300.0)
    r.add_argument("--out", type=Path, required=True)

    rd = sub.add_parser("read", help="Generate cohort-locked reader answers from a retrieval run")
    rd.add_argument("--run", type=Path, required=True)
    rd.add_argument("--cohort", type=Path, required=True)
    rd.add_argument("--backend", choices=BACKENDS, default="mock")
    rd.add_argument("--model", default="mock-grounded-v1")
    rd.add_argument("--provider", default=None)
    rd.add_argument("--reasoning-effort", choices=REASONING_EFFORTS, default=None)
    rd.add_argument("--max-tokens", type=int, default=1024)
    rd.add_argument("--out", type=Path, required=True)

    b = sub.add_parser("blind", help="Create a cryptographically permuted blind review packet")
    b.add_argument("--reads", type=Path, nargs="+", required=True)
    b.add_argument("--cohort", type=Path, required=True)
    b.add_argument("--gold", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)

    c = sub.add_parser("commit", help="Compute SHA-256 pre-commitment for an independent verdict file")
    c.add_argument("--verdict", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)

    g = sub.add_parser("grade", help="Verify pre-commitments, reconcile graders, and unblind ITT dispositions")
    g.add_argument("--blind", type=Path, required=True)
    g.add_argument("--verdicts", type=Path, nargs="+", required=True)
    g.add_argument("--commits", type=Path, nargs="*", default=[])
    g.add_argument("--adjudicated", type=Path, default=None)
    g.add_argument("--out", type=Path, default=None)

    s = sub.add_parser("stats", help="Compute exact McNemar p-values, CIs, equivalence tiers, and report")
    s.add_argument("--graded", type=Path, required=True)
    s.add_argument("--unseen-verified", action="store_true")
    s.add_argument("--out", type=Path, required=True)

    v = sub.add_parser("validate", help="Run CI gates: <= 2,000 kernel LOC, stdlib AST, schemas, doc hygiene")
    v.add_argument("--repo", type=Path, default=Path("."))
    return p


def main(argv: Sequence[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if a.cmd == "prepare":
        print(json.dumps(prepare_dataset(a.dataset, a.out, url_override=a.url, expected_sha256=a.sha256)))
    elif a.cmd == "export":
        res = export_cohort(a.source, a.out, cohort_id=a.cohort, n=a.n, abs_quota=a.abs_quota, seed=a.seed, exclude_paths=a.exclude, suite_path=a.suite)
        print(json.dumps({"cohort_id": res["cohort_id"], "n": res["n_assigned"], "exclusions": res["exclusions_count"], "manifest_sha256": res["manifest_sha256"]}))
    elif a.cmd == "run":
        res = run_cohort(
            a.cohort, a.adapter, a.out, track=a.track, system_name=a.name, extractor_tier=a.extractor_tier,
            ingest_llm=a.ingest_llm, embeddings=a.embeddings, reranker=a.reranker,
            prior_exposure_declared=a.prior_exposure_declared, cost_metered=not a.unmetered_cost,
            timeout_s=a.timeout, max_items=a.max_items, max_bytes=a.max_bytes,
            max_turns=a.max_turns, max_tool_calls=a.max_tool_calls, max_active_bytes=a.max_active_bytes,
            ingest_batch_size=a.ingest_batch_size, reader_backend=a.reader_backend, reader_model=a.reader_model,
            reader_provider=a.reader_provider, reader_max_tokens=a.reader_max_tokens,
            reader_reasoning_effort=a.reader_reasoning_effort,
        )
        print(json.dumps({"system": res["system"]["name"], "track": res["track"], "dispositions": res["dispositions"], "anchor_ms": res["hardware"]["calibration_anchor_ms"]}))
    elif a.cmd == "read":
        res = read_run(
            a.run, a.cohort, a.out, backend=a.backend, model=a.model,
            provider=a.provider, max_tokens=a.max_tokens, reasoning_effort=a.reasoning_effort,
        )
        print(json.dumps({"reader_profile_sha256": res["reader_profile_sha256"], "dispositions": res["dispositions"]}))
    elif a.cmd == "blind":
        print(json.dumps(create_blind_packet(a.reads, a.cohort, a.gold, a.out)))
    elif a.cmd == "commit":
        print(json.dumps(commit_verdict(a.verdict, a.out)))
    elif a.cmd == "grade":
        res = reconcile_and_unblind(a.blind, a.verdicts, commit_paths=a.commits, adjudicated_path=a.adjudicated, out_path=a.out)
        print(json.dumps({"inter_rater": res["inter_rater"], "systems": {k: v["dispositions"] for k, v in res["systems"].items()}}))
    elif a.cmd == "stats":
        res = build_report(a.graded, a.out, unseen_verified=a.unseen_verified)
        print(json.dumps({"confirmatory": res["confirmatory"], "systems": [(s["name"], s["itt_accuracy"], s["equivalence_tier"]) for s in res["systems"]]}))
    elif a.cmd == "validate":
        ok, errs, info = validate_repo(a.repo)
        print(json.dumps({"ok": ok, "core_loc": info["core_loc"], "limit": info["core_loc_limit"], "errors": errs}))
        return 0 if ok else 1
    return 0
