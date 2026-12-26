"""Cryptographic blinding, SHA-256 verdict pre-commitments, and cross-lab reconciliation."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re
from typing import Any

from . import DISPOSITIONS, ERROR_DISPOSITIONS, GRADER_KINDS, sha256_bytes
from .readers import is_abstention_text

LABELS = "ABCDEFGH"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def create_blind_packet(
    read_dirs: list[Path], cohort_path: Path, gold_path: Path, out_dir: Path
) -> dict[str, Any]:
    """Permute compared reader outputs into a sealed blind packet + withheld `key.private.json`."""
    if not 2 <= len(read_dirs) <= len(LABELS):
        raise ValueError(f"Blinding requires 2 to {len(LABELS)} read directories")

    receipts = [json.loads((d / "receipt.json").read_text(encoding="utf-8")) for d in read_dirs]
    sigs = {
        (r["cohort_id"], r["track"], r["reader_profile_sha256"], r["n_assigned"], r["dataset_sha256"], r["manifest_sha256"])
        for r in receipts
    }
    if len(sigs) != 1:
        raise ValueError("Compared runs must match cohort, track, dataset, manifest, reader profile, and n_assigned")
    cohort_id, track, reader_sha, _, _, _ = next(iter(sigs))
    if not reader_sha:
        raise ValueError("Runs must use a locked reader profile before blinding")

    names = [r["system"]["name"] for r in receipts]
    if len(set(names)) != len(names):
        names = [f"{r['system']['name']}#{i + 1}" for i, r in enumerate(receipts)]
    sys_dirs = {name: str(d.resolve()) for name, d in zip(names, read_dirs)}
    ans_maps = {
        name: {a["case_id"]: a for a in json.loads((d / "answers.json").read_text(encoding="utf-8"))}
        for name, d in zip(names, read_dirs)
    }
    envs = {e["case_id"]: e for e in (json.loads(ln) for ln in cohort_path.read_text(encoding="utf-8").splitlines() if ln.strip())}
    golds = {g["case_id"]: g for g in json.loads(gold_path.read_text(encoding="utf-8"))}

    rng = random.SystemRandom()
    cids = list(envs)
    rng.shuffle(cids)
    labels = list(LABELS[: len(names)])
    items, key_items = [], []
    for idx, cid in enumerate(cids, start=1):
        iid, order, gold = f"item_{idx:04d}", list(names), golds[cid]
        rng.shuffle(order)
        items.append({
            "item_id": iid, "question": envs[cid]["question"], "reference": gold["reference"],
            "is_abstention": bool(gold["is_abstention"]),
            "answers": {labels[i]: ans_maps[s][cid]["answer"] for i, s in enumerate(order)},
            "scores": {lab: None for lab in labels},
        })
        key_items.append({
            "item_id": iid, "case_id": cid, "is_abstention": bool(gold["is_abstention"]), "order": order,
            "dispositions": {s: ans_maps[s][cid]["disposition"] for s in order},
        })

    packet = {
        "schema_version": "gmes.blind_packet.v1", "cohort_id": cohort_id, "track": track,
        "reader_profile_sha256": reader_sha, "labels": labels, "items": items,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    p_path = out_dir / "blind_packet.json"
    p_path.write_text(json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    p_sha = sha256_bytes(p_path.read_bytes())
    key_obj = {
        "packet_sha256": p_sha, "cohort_id": cohort_id, "track": track, "systems": names,
        "read_dirs": [sys_dirs[n] for n in names], "system_read_dirs": sys_dirs, "items": key_items,
    }
    (out_dir / "key.private.json").write_text(json.dumps(key_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"packet_sha256": p_sha, "items": len(items), "labels": labels}


def _check_verdict_meta(verdict: dict[str, Any], label: str) -> None:
    if verdict.get("schema_version") != "gmes.verdict.v1" or verdict.get("independent_no_trace_exposure") is not True:
        raise ValueError(f"{label}: invalid schema_version or independence flag")
    if verdict.get("grader_kind") not in GRADER_KINDS or not _HEX64.match(str(verdict.get("packet_sha256", ""))):
        raise ValueError(f"{label}: invalid grader_kind or packet_sha256")
    if not str(verdict.get("grader_id", "")).strip() or not str(verdict.get("grader_lab", "")).strip() or not verdict.get("verdicts"):
        raise ValueError(f"{label}: missing grader_id, grader_lab, or verdicts")


def commit_verdict(verdict_path: Path, out_path: Path) -> dict[str, Any]:
    """Validate an independent verdict file and emit a SHA-256 pre-commitment before unsealing."""
    raw = verdict_path.read_bytes()
    verdict = json.loads(raw.decode("utf-8"))
    _check_verdict_meta(verdict, verdict_path.name)
    for row in verdict["verdicts"]:
        if not row.get("scores") or any(type(val) is not bool for val in row["scores"].values()):
            raise ValueError(f"Every score in {row.get('item_id')} must be boolean")
    commit = {
        "packet_sha256": verdict["packet_sha256"], "grader_id": verdict["grader_id"],
        "grader_lab": verdict["grader_lab"], "verdict_sha256": sha256_bytes(raw),
        "committed_utc": datetime.now(timezone.utc).isoformat(),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(commit, indent=2) + "\n", encoding="utf-8", newline="\n")
    return commit


def _cohens_kappa(a: list[bool], b: list[bool]) -> float:
    n = len(a)
    if n == 0:
        return 1.0
    agree, pa, pb = sum(x == y for x, y in zip(a, b)) / n, sum(a) / n, sum(b) / n
    pe = pa * pb + (1.0 - pa) * (1.0 - pb)
    return 1.0 if abs(1.0 - pe) < 1e-12 else (agree - pe) / (1.0 - pe)


def _load_checked_verdict(vp: Path, p_sha: str, want_ids: set[str], want_labels: set[str]) -> tuple[dict[str, Any], str]:
    raw = vp.read_bytes()
    verdict = json.loads(raw.decode("utf-8"))
    _check_verdict_meta(verdict, vp.name)
    if verdict["packet_sha256"] != p_sha:
        raise ValueError(f"{vp.name}: packet_sha256 mismatch")
    rows = verdict["verdicts"]
    if {r["item_id"] for r in rows} != want_ids or len(rows) != len(want_ids):
        raise ValueError(f"{vp.name}: verdict item_ids mismatch")
    for row in rows:
        if set(row.get("scores") or {}) != want_labels or any(type(x) is not bool for x in row["scores"].values()):
            raise ValueError(f"{vp.name}: invalid boolean scores in {row['item_id']}")
    return verdict, sha256_bytes(raw)


def reconcile_and_unblind(
    blind_dir: Path,
    verdict_paths: list[Path],
    *,
    commit_paths: list[Path] = (),
    adjudicated_path: Path | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Verify SHA-256 pre-commitments, compute inter-rater agreement, and unblind ITT dispositions."""
    p_bytes = (blind_dir / "blind_packet.json").read_bytes()
    p_sha = sha256_bytes(p_bytes)
    packet = json.loads(p_bytes.decode("utf-8"))
    key = json.loads((blind_dir / "key.private.json").read_text(encoding="utf-8"))
    if key["packet_sha256"] != p_sha:
        raise ValueError("key.private.json packet_sha256 mismatch")

    want_ids, want_labels = {it["item_id"] for it in packet["items"]}, set(packet["labels"])
    commits: dict[tuple[str, str], dict[str, Any]] = {}
    for cp in commit_paths:
        c = json.loads(cp.read_text(encoding="utf-8"))
        ckey = (str(c.get("grader_lab", "")), str(c.get("grader_id", "")))
        if c.get("packet_sha256") != p_sha or ckey in commits:
            raise ValueError(f"{cp.name}: invalid or duplicate commit")
        commits[ckey] = c

    loaded, seen_graders, verified_commits = [], set(), 0
    for vp in verdict_paths:
        verdict, v_sha = _load_checked_verdict(vp, p_sha, want_ids, want_labels)
        gkey = (verdict["grader_lab"], verdict["grader_id"])
        if gkey in seen_graders:
            raise ValueError(f"Duplicate grader submission: {gkey}")
        seen_graders.add(gkey)
        if commits:
            if gkey not in commits or commits[gkey]["verdict_sha256"] != v_sha:
                raise ValueError(f"{vp.name}: missing or mismatched SHA-256 pre-commitment")
            verified_commits += 1
        loaded.append(verdict)

    if commits and len(commits) != len(loaded):
        raise ValueError("Commit count must match verdict count 1-to-1")
    distinct_labs = sorted({v["grader_lab"] for v in loaded})
    if len(loaded) >= 2 and len(distinct_labs) < 2:
        raise ValueError("Multi-grader reconciliation requires at least two distinct grader_lab values")

    key_by_iid = {k["item_id"]: k for k in key["items"]}
    inter_rater: dict[str, Any] | None = None
    unanimous_cells: dict[tuple[str, str], bool] = {}
    if len(loaded) >= 2:
        maps = [{r["item_id"]: r["scores"] for r in v["verdicts"]} for v in loaded]
        per_g: list[list[bool]] = [[] for _ in loaded]
        diffs: list[dict[str, Any]] = []
        for it in packet["items"]:
            iid, k_it = it["item_id"], key_by_iid[it["item_id"]]
            for idx_l, lab in enumerate(packet["labels"]):
                if k_it["dispositions"][k_it["order"][idx_l]] in ERROR_DISPOSITIONS:
                    continue
                vals = [m[iid][lab] for m in maps]
                for gi, val in enumerate(vals):
                    per_g[gi].append(val)
                if len(set(vals)) > 1:
                    diffs.append({"item_id": iid, "label": lab, "scores": vals})
                else:
                    unanimous_cells[(iid, lab)] = vals[0]
        kappas = [_cohens_kappa(per_g[i], per_g[j]) for i in range(len(loaded)) for j in range(i + 1, len(loaded))]
        n_cells = len(per_g[0]) if per_g else 0
        inter_rater = {
            "graders": [f"{v['grader_lab']}:{v['grader_id']}" for v in loaded],
            "raw_agreement": round((n_cells - len(diffs)) / n_cells, 4) if n_cells else 1.0,
            "cohens_kappa": round(sum(kappas) / len(kappas), 4) if kappas else 1.0,
            "disagreements": len(diffs),
        }
        if diffs and adjudicated_path is None:
            raise ValueError(f"{len(diffs)} unresolved grading disagreements; supply --adjudicated: {diffs[:5]}")

    final_v = _load_checked_verdict(adjudicated_path, p_sha, want_ids, want_labels)[0] if adjudicated_path else loaded[0]
    v_map = {r["item_id"]: r["scores"] for r in final_v["verdicts"]}
    for (iid, lab), want_val in unanimous_cells.items():
        if v_map[iid][lab] != want_val:
            raise ValueError(f"Adjudicated verdict illegally altered unanimous cell ({iid}, {lab})")

    pkt_ans = {it["item_id"]: it["answers"] for it in packet["items"]}
    per_system = {s: {"cases": {}, "dispositions": {k: 0 for k in DISPOSITIONS}} for s in key["systems"]}
    for k_it in key["items"]:
        iid, cid, is_abs = k_it["item_id"], k_it["case_id"], k_it["is_abstention"]
        for i, sys_name in enumerate(k_it["order"]):
            lab, pre_disp = packet["labels"][i], k_it["dispositions"][sys_name]
            if pre_disp in ERROR_DISPOSITIONS:
                disp = pre_disp
            else:
                ok = bool(v_map[iid][lab])
                if is_abs:
                    disp = "abstained_correct" if ok else "abstained_false_positive"
                elif ok:
                    disp = "scored_correct"
                elif is_abstention_text(pkt_ans[iid][lab] or ""):
                    disp = "abstained_missed"
                else:
                    disp = "scored_incorrect"
            per_system[sys_name]["cases"][cid] = disp
            per_system[sys_name]["dispositions"][disp] += 1

    graded = {
        "cohort_id": key["cohort_id"], "track": key["track"], "packet_sha256": p_sha,
        "read_dirs": key["read_dirs"],
        "system_read_dirs": key.get("system_read_dirs") or dict(zip(key["systems"], key["read_dirs"])),
        "abs_count": sum(1 for k in key["items"] if k["is_abstention"]),
        "distinct_labs": distinct_labs, "all_committed": bool(commits and verified_commits == len(loaded)),
        "inter_rater": inter_rater, "systems": per_system,
    }
    (out_path or (blind_dir / "graded.json")).write_text(json.dumps(graded, indent=2) + "\n", encoding="utf-8", newline="\n")
    return graded
