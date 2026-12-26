"""Exact two-sided McNemar p-values, Wilson/Newcombe CIs, and equivalence tiers."""

from __future__ import annotations

from fractions import Fraction
import json
import math
from pathlib import Path
from typing import Any

from . import ERROR_DISPOSITIONS, PROTOCOL_VERSION

Z95 = 1.959963984540054
CORRECT_BUCKETS = frozenset({"scored_correct", "abstained_correct"})


def exact_mcnemar_p(a_only: int, b_only: int) -> float:
    """Exact two-sided binomial McNemar p-value (arbitrary precision, zero SciPy)."""
    if a_only < 0 or b_only < 0:
        raise ValueError("Discordant counts must be non-negative")
    n = a_only + b_only
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(a_only, b_only) + 1))
    return min(1.0, float(Fraction(2 * tail, 1 << n)))


def _wilson_raw(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def wilson_ci(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    lo, hi = _wilson_raw(k, n, z)
    return round(lo, 4), round(hi, 4)


def newcombe_paired_ci(both: int, a_only: int, b_only: int, neither: int, z: float = Z95) -> tuple[float, float]:
    """Newcombe (1998) Method 10 paired difference 95% CI in percentage points."""
    n = both + a_only + b_only + neither
    if n <= 0:
        return 0.0, 0.0
    p1, p2 = (both + a_only) / n, (both + b_only) / n
    l1, u1 = _wilson_raw(both + a_only, n, z)
    l2, u2 = _wilson_raw(both + b_only, n, z)
    denom = math.sqrt((both + a_only) * (b_only + neither) * (both + b_only) * (a_only + neither))
    det = both * neither - a_only * b_only
    phi = (max(0.0, det - n / 2.0) / denom if det > 0 else det / denom) if denom > 0 else 0.0
    d1, d2, e1, e2 = p1 - l1, u2 - p2, u1 - p1, p2 - l2
    lo = (p1 - p2) - math.sqrt(max(0.0, d1 * d1 - 2.0 * phi * d1 * d2 + d2 * d2))
    hi = (p1 - p2) + math.sqrt(max(0.0, e1 * e1 - 2.0 * phi * e1 * e2 + e2 * e2))
    return round(max(-100.0, 100.0 * lo), 2), round(min(100.0, 100.0 * hi), 2)


def holm_bonferroni(p_values: list[float]) -> list[float]:
    m, out, running = len(p_values), [0.0] * len(p_values), 0.0
    for rank, (orig_i, p_val) in enumerate(sorted(enumerate(p_values), key=lambda x: x[1])):
        running = max(running, min(1.0, p_val * (m - rank)))
        out[orig_i] = round(running, 6)
    return out


def _fmt_metric(val: float | None, prefix: str = "") -> str:
    if val is None:
        return "n/a"
    return f"{prefix}{val:.4f}" if prefix == "$" else f"{val:.1f}"


def build_report(graded_path: Path, out_dir: Path, *, unseen_verified: bool = False) -> dict[str, Any]:
    """Compute ITT accuracy, paired McNemar stats, equivalence tiers, and Markdown report."""
    graded = json.loads(graded_path.read_text(encoding="utf-8"))
    rcpts: dict[str, dict[str, Any]] = {}
    for name, d in (graded.get("system_read_dirs") or {}).items():
        if (Path(d) / "receipt.json").is_file():
            rcpts[name] = json.loads((Path(d) / "receipt.json").read_text(encoding="utf-8"))
    for d in graded.get("read_dirs", []):
        if (Path(d) / "receipt.json").is_file():
            rec = json.loads((Path(d) / "receipt.json").read_text(encoding="utf-8"))
            rcpts.setdefault(rec["system"]["name"], rec)

    sys_rows: list[dict[str, Any]] = []
    for name, sdata in graded["systems"].items():
        cases, disp = sdata["cases"], sdata["dispositions"]
        n = len(cases)
        corr = sum(1 for d in cases.values() if d in CORRECT_BUCKETS)
        r = rcpts.get(name, {})
        sys_rows.append({
            "name": name, "n_assigned": n, "itt_correct": corr,
            "itt_accuracy": round(corr / n, 4) if n else 0.0,
            "wilson_ci_95": list(wilson_ci(corr, n)), "equivalence_tier": 1, "dispositions": disp,
            "total_usd": (r.get("cost") or {}).get("total_usd"),
            "median_e2e_ms": (r.get("latency") or {}).get("median_e2e_ms"),
            "calibration_anchor_ms": (r.get("hardware") or {}).get("calibration_anchor_ms"),
        })
    sys_rows.sort(key=lambda x: (-x["itt_accuracy"], x["name"]))

    pairwise, raw_ps = [], []
    for i in range(len(sys_rows)):
        for j in range(i + 1, len(sys_rows)):
            sa, sb = sys_rows[i]["name"], sys_rows[j]["name"]
            ca, cb = graded["systems"][sa]["cases"], graded["systems"][sb]["cases"]
            all_ids = list(ca)
            n_paired = sum(ca[c] not in ERROR_DISPOSITIONS and cb[c] not in ERROR_DISPOSITIONS for c in all_ids)
            both = sum(ca[c] in CORRECT_BUCKETS and cb[c] in CORRECT_BUCKETS for c in all_ids)
            a_only = sum(ca[c] in CORRECT_BUCKETS and cb[c] not in CORRECT_BUCKETS for c in all_ids)
            b_only = sum(ca[c] not in CORRECT_BUCKETS and cb[c] in CORRECT_BUCKETS for c in all_ids)
            neither = len(all_ids) - both - a_only - b_only
            pv = exact_mcnemar_p(a_only, b_only)
            raw_ps.append(pv)
            pairwise.append({
                "system_a": sa, "system_b": sb, "n_paired": n_paired, "both": both, "a_only": a_only,
                "b_only": b_only, "neither": neither,
                "diff_pp": round(100.0 * (a_only - b_only) / len(all_ids), 2) if all_ids else 0.0,
                "newcombe_ci_95_pp": list(newcombe_paired_ci(both, a_only, b_only, neither)),
                "mcnemar_exact_p": round(pv, 6), "holm_adjusted_p": round(pv, 6), "significant_005": False,
            })

    p_lookup: dict[tuple[str, str], float] = {}
    for row, hp in zip(pairwise, holm_bonferroni(raw_ps)):
        row["holm_adjusted_p"] = hp
        row["significant_005"] = hp < 0.05
        p_lookup[(row["system_a"], row["system_b"])] = hp

    if sys_rows:
        tier, members = 1, []
        for row in sys_rows:
            if any(p_lookup.get((m, row["name"]), 1.0) < 0.05 for m in members):
                tier += 1
                members = [row["name"]]
            else:
                members.append(row["name"])
            row["equivalence_tier"] = tier

    n_assigned = sys_rows[0]["n_assigned"] if sys_rows else 0
    confirmatory = bool(
        unseen_verified and n_assigned >= 200 and int(graded.get("abs_count") or 0) > 0
        and len(graded.get("distinct_labs") or []) >= 2 and bool(graded.get("all_committed"))
    )
    report = {
        "schema_version": "gmes.report.v1", "protocol_version": PROTOCOL_VERSION,
        "cohort_id": graded["cohort_id"], "track": graded["track"], "n_assigned": n_assigned,
        "confirmatory": confirmatory, "inter_rater": graded.get("inter_rater"),
        "systems": sys_rows, "pairwise": pairwise,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    banner = (
        "CONFIRMATORY"
        if confirmatory
        else "NON-CONFIRMATORY DIAGNOSTIC (fails N>=200, _abs, unseen, or multi-lab pre-commit gate)"
    )
    lines = [
        f"# GMES v1.0 Report: `{report['cohort_id']}` (Track {report['track']})", "",
        f"> **Status:** {banner} | `N = {n_assigned}`", "",
        "| Tier | System | ITT Accuracy | 95% Wilson CI | Total USD | Median E2E ms | Anchor ms |",
        "| :---: | :--- | ---: | :---: | ---: | ---: | ---: |",
    ]
    for s in sys_rows:
        ci = f"[{100 * s['wilson_ci_95'][0]:.1f}%, {100 * s['wilson_ci_95'][1]:.1f}%]"
        lines.append(
            f"| T{s['equivalence_tier']} | {s['name']} | {100 * s['itt_accuracy']:.1f}% ({s['itt_correct']}/{s['n_assigned']}) "
            f"| {ci} | {_fmt_metric(s['total_usd'], '$')} | {_fmt_metric(s['median_e2e_ms'])} | {_fmt_metric(s['calibration_anchor_ms'])} |"
        )
    lines.extend([
        "", "## Pairwise ITT Exact McNemar Tests", "",
        "| Pair | N_paired | Both | A only | B only | Neither | Diff (pp) | 95% Paired CI (pp) | Exact p | Holm p | Sig |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |",
    ])
    for p in pairwise:
        pci = f"[{p['newcombe_ci_95_pp'][0]:+.2f}, {p['newcombe_ci_95_pp'][1]:+.2f}]"
        lines.append(
            f"| {p['system_a']} vs {p['system_b']} | {p['n_paired']} | {p['both']} | {p['a_only']} | {p['b_only']} "
            f"| {p['neither']} | {p['diff_pp']:+.2f} | {pci} | {p['mcnemar_exact_p']:.4f} | {p['holm_adjusted_p']:.4f} "
            f"| {'Yes' if p['significant_005'] else 'No'} |"
        )
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return report
