"""Exact two-sided McNemar p-values, Wilson/Newcombe CIs, and equivalence tiers."""
from __future__ import annotations
import json, math
from pathlib import Path
from typing import Any
from . import ERROR_DISPOSITIONS, PROTOCOL_VERSION

Z95 = 1.959963984540054
CORRECT_BUCKETS = frozenset({"scored_correct", "abstained_correct"})


def exact_mcnemar_p(a_only: int, b_only: int) -> float:
    """Exact two-sided binomial McNemar p-value (zero SciPy dependency)."""
    n = a_only + b_only
    if n <= 0:
        return 1.0
    k = min(a_only, b_only)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n))


def wilson_ci(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p, d = k / n, 1.0 + (z * z) / n
    c = (p + (z * z) / (2.0 * n)) / d
    h = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / d
    return round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)


def newcombe_paired_ci(both: int, a_only: int, b_only: int, neither: int, z: float = Z95) -> tuple[float, float]:
    """Newcombe (1998) Method 10 paired difference 95% CI in percentage points."""
    n = both + a_only + b_only + neither
    if n <= 0:
        return 0.0, 0.0
    p1, p2 = (both + a_only) / n, (both + b_only) / n
    l1, u1 = wilson_ci(both + a_only, n, z)
    l2, u2 = wilson_ci(both + b_only, n, z)
    denom = math.sqrt((both + a_only) * (b_only + neither) * (both + b_only) * (a_only + neither))
    phi = math.copysign(max(0.0, abs(both * neither - a_only * b_only) - n / 2.0) / denom, both * neither - a_only * b_only) if denom > 0 else 0.0
    d1, d2, e1, e2 = p1 - l1, u2 - p2, u1 - p1, p2 - l2
    lo = (p1 - p2) - math.sqrt(max(0.0, d1 * d1 - 2.0 * phi * d1 * d2 + d2 * d2))
    hi = (p1 - p2) + math.sqrt(max(0.0, e1 * e1 - 2.0 * phi * e1 * e2 + e2 * e2))
    return round(max(-100.0, 100.0 * lo), 2), round(min(100.0, 100.0 * hi), 2)


def holm_bonferroni(p_values: list[float]) -> list[float]:
    m, out, running = len(p_values), [0.0] * len(p_values), 0.0
    for rank, (orig_i, p) in enumerate(sorted(enumerate(p_values), key=lambda x: x[1])):
        running = max(running, min(1.0, p * (m - rank)))
        out[orig_i] = round(running, 6)
    return out


def build_report(graded_path: Path, out_dir: Path, *, unseen_verified: bool = False) -> dict[str, Any]:
    graded = json.loads(graded_path.read_text(encoding="utf-8"))
    rcpts = {
        json.loads((Path(d) / "receipt.json").read_text(encoding="utf-8"))["system"]["name"]: json.loads((Path(d) / "receipt.json").read_text(encoding="utf-8"))
        for d in graded.get("read_dirs", []) if (Path(d) / "receipt.json").is_file()
    }
    sys_rows = []
    for name, sdata in graded["systems"].items():
        cases, disp = sdata["cases"], sdata["dispositions"]
        n, corr = len(cases), sum(1 for d in cases.values() if d in CORRECT_BUCKETS)
        r = rcpts.get(name, {})
        sys_rows.append({
            "name": name, "n_assigned": n, "itt_correct": corr, "itt_accuracy": round(corr / n, 4) if n else 0.0,
            "wilson_ci_95": list(wilson_ci(corr, n)), "equivalence_tier": 1, "dispositions": disp,
            "total_usd": (r.get("cost") or {}).get("total_usd"),
            "median_e2e_ms": (r.get("latency") or {}).get("median_e2e_ms"),
            "calibration_anchor_ms": (r.get("hardware") or {}).get("calibration_anchor_ms"),
        })
    sys_rows.sort(key=lambda x: (-x["itt_accuracy"], x["name"]))
    pairwise = []
    for i in range(len(sys_rows)):
        for j in range(i + 1, len(sys_rows)):
            sa, sb = sys_rows[i]["name"], sys_rows[j]["name"]
            ca, cb = graded["systems"][sa]["cases"], graded["systems"][sb]["cases"]
            pids = [c for c in ca if ca[c] not in ERROR_DISPOSITIONS and cb[c] not in ERROR_DISPOSITIONS]
            both = sum(ca[c] in CORRECT_BUCKETS and cb[c] in CORRECT_BUCKETS for c in pids)
            a_only = sum(ca[c] in CORRECT_BUCKETS and cb[c] not in CORRECT_BUCKETS for c in pids)
            b_only = sum(ca[c] not in CORRECT_BUCKETS and cb[c] in CORRECT_BUCKETS for c in pids)
            neither = len(pids) - both - a_only - b_only
            pv = round(exact_mcnemar_p(a_only, b_only), 6)
            pairwise.append({
                "system_a": sa, "system_b": sb, "n_paired": len(pids), "both": both, "a_only": a_only,
                "b_only": b_only, "neither": neither, "diff_pp": round(100.0 * (a_only - b_only) / len(pids), 2) if pids else 0.0,
                "newcombe_ci_95_pp": list(newcombe_paired_ci(both, a_only, b_only, neither)),
                "mcnemar_exact_p": pv, "holm_adjusted_p": pv, "significant_005": False,
            })
    p_lookup: dict[tuple[str, str], float] = {}
    for row, hp in zip(pairwise, holm_bonferroni([p["mcnemar_exact_p"] for p in pairwise])):
        row["holm_adjusted_p"], row["significant_005"] = hp, hp < 0.05
        p_lookup[(row["system_a"], row["system_b"])] = hp
    if sys_rows:
        tier, anchor = 1, sys_rows[0]["name"]
        for row in sys_rows:
            if row["name"] != anchor and p_lookup.get((anchor, row["name"]), 1.0) < 0.05:
                tier, anchor = tier + 1, row["name"]
            row["equivalence_tier"] = tier
    n_assigned = sys_rows[0]["n_assigned"] if sys_rows else 0
    confirmatory = bool(unseen_verified and n_assigned >= 200)
    report = {
        "schema_version": "gmes.report.v1", "protocol_version": PROTOCOL_VERSION, "cohort_id": graded["cohort_id"],
        "track": graded["track"], "n_assigned": n_assigned, "confirmatory": confirmatory,
        "inter_rater": graded.get("inter_rater"), "systems": sys_rows, "pairwise": pairwise,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    banner = "CONFIRMATORY" if confirmatory else "NON-CONFIRMATORY DIAGNOSTIC (N < 200 or unverified holdout)"
    lines = [
        f"# GMES v1.0 Report: `{report['cohort_id']}` (Track {report['track']})", "", f"> **Status:** {banner} | `N = {n_assigned}`", "",
        "| Tier | System | ITT Accuracy | 95% Wilson CI | Total USD | Median E2E ms | Anchor ms |", "| :---: | :--- | ---: | :---: | ---: | ---: | ---: |",
    ]
    for s in sys_rows:
        ci = f"[{100 * s['wilson_ci_95'][0]:.1f}%, {100 * s['wilson_ci_95'][1]:.1f}%]"
        fmt = lambda v, p: f"{p}{v:.4f}" if p == "$" and v is not None else (f"{v:.1f}" if v is not None else "n/a")
        lines.append(f"| T{s['equivalence_tier']} | {s['name']} | {100 * s['itt_accuracy']:.1f}% ({s['itt_correct']}/{s['n_assigned']}) | {ci} | {fmt(s['total_usd'], '$')} | {fmt(s['median_e2e_ms'], '')} | {fmt(s['calibration_anchor_ms'], '')} |")
    lines += ["", "## Pairwise Exact McNemar Tests", "", "| Pair | N_paired | Both | A only | B only | Neither | Diff (pp) | Exact p | Holm p | Sig |", "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |"]
    for p in pairwise:
        lines.append(f"| {p['system_a']} vs {p['system_b']} | {p['n_paired']} | {p['both']} | {p['a_only']} | {p['b_only']} | {p['neither']} | {p['diff_pp']:+.2f} | {p['mcnemar_exact_p']:.4f} | {p['holm_adjusted_p']:.4f} | {'Yes' if p['significant_005'] else 'No'} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report
