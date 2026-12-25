"""Command-line interface for GMES v1.0 (`python -m gmes <command>`)."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from typing import Sequence
from . import EXTRACTOR_TIERS, TRACKS
from .blinding import commit_verdict, create_blind_packet, reconcile_and_unblind
from .budget import DEFAULT_MAX_BYTES, DEFAULT_MAX_TOOL_CALLS, DEFAULT_MAX_TURNS, DEFAULT_TRACK1A_K
from .cohort import export_cohort
from .readers import BACKENDS, read_run
from .runner import run_cohort
from .stats import build_report
from .validate import validate_repo


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gmes", description="GMES v1.0 reference runner (https://gmes.org)")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--source", type=Path, required=True); e.add_argument("--cohort", required=True)
    e.add_argument("--n", type=int, required=True); e.add_argument("--abs-quota", type=int, default=0)
    e.add_argument("--seed", default="gmes-v1-cohort"); e.add_argument("--exclude", type=Path, nargs="*", default=[])
    e.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("run")
    r.add_argument("--cohort", type=Path, required=True); r.add_argument("--track", choices=TRACKS, required=True)
    r.add_argument("--adapter", required=True); r.add_argument("--name", default="reference-system")
    r.add_argument("--extractor-tier", choices=EXTRACTOR_TIERS, default="zero_llm")
    r.add_argument("--ingest-llm", default="none"); r.add_argument("--embeddings", default="none")
    r.add_argument("--reranker", default="none"); r.add_argument("--prior-exposure-declared", action="store_true")
    r.add_argument("--unmetered-cost", action="store_true"); r.add_argument("--max-items", type=int, default=DEFAULT_TRACK1A_K)
    r.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES); r.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS)
    r.add_argument("--max-tool-calls", type=int, default=DEFAULT_MAX_TOOL_CALLS); r.add_argument("--max-active-bytes", type=int, default=None)
    r.add_argument("--timeout", type=float, default=300.0); r.add_argument("--out", type=Path, required=True)
    rd = sub.add_parser("read")
    rd.add_argument("--run", type=Path, required=True); rd.add_argument("--cohort", type=Path, required=True)
    rd.add_argument("--backend", choices=BACKENDS, default="mock"); rd.add_argument("--model", default="mock-grounded-v1")
    rd.add_argument("--provider", default=None); rd.add_argument("--max-tokens", type=int, default=1024); rd.add_argument("--out", type=Path, required=True)
    b = sub.add_parser("blind")
    b.add_argument("--reads", type=Path, nargs="+", required=True); b.add_argument("--cohort", type=Path, required=True)
    b.add_argument("--gold", type=Path, required=True); b.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("commit")
    c.add_argument("--verdict", type=Path, required=True); c.add_argument("--out", type=Path, required=True)
    g = sub.add_parser("grade")
    g.add_argument("--blind", type=Path, required=True); g.add_argument("--verdicts", type=Path, nargs="+", required=True)
    g.add_argument("--commits", type=Path, nargs="*", default=[]); g.add_argument("--adjudicated", type=Path, default=None)
    g.add_argument("--out", type=Path, default=None)
    s = sub.add_parser("stats")
    s.add_argument("--graded", type=Path, required=True); s.add_argument("--unseen-verified", action="store_true")
    s.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("validate")
    v.add_argument("--repo", type=Path, default=Path("."))
    return p


def main(argv: Sequence[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if a.cmd == "export":
        res = export_cohort(a.source, a.out, cohort_id=a.cohort, n=a.n, abs_quota=a.abs_quota, seed=a.seed, exclude_paths=a.exclude)
        print(json.dumps({"cohort_id": res["cohort_id"], "n": res["n_assigned"], "manifest_sha256": res["manifest_sha256"]}))
    elif a.cmd == "run":
        res = run_cohort(a.cohort, a.adapter, a.out, track=a.track, system_name=a.name, extractor_tier=a.extractor_tier,
                         ingest_llm=a.ingest_llm, embeddings=a.embeddings, reranker=a.reranker,
                         prior_exposure_declared=a.prior_exposure_declared, cost_metered=not a.unmetered_cost,
                         timeout_s=a.timeout, max_items=a.max_items, max_bytes=a.max_bytes,
                         max_turns=a.max_turns, max_tool_calls=a.max_tool_calls, max_active_bytes=a.max_active_bytes)
        print(json.dumps({"system": res["system"]["name"], "track": res["track"], "dispositions": res["dispositions"], "anchor_ms": res["hardware"]["calibration_anchor_ms"]}))
    elif a.cmd == "read":
        res = read_run(a.run, a.cohort, a.out, backend=a.backend, model=a.model, provider=a.provider, max_tokens=a.max_tokens)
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
