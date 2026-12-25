"""Cryptographic blinding, SHA-256 verdict pre-commitments, and cross-lab reconciliation."""
from __future__ import annotations
from datetime import datetime, timezone
import json, random
from pathlib import Path
from typing import Any
from . import DISPOSITIONS, ERROR_DISPOSITIONS, sha256_bytes
from .readers import is_abstention_text

LABELS = "ABCDEFGH"


def create_blind_packet(read_dirs: list[Path], cohort_path: Path, gold_path: Path, out_dir: Path) -> dict[str, Any]:
    if not 2 <= len(read_dirs) <= len(LABELS):
        raise ValueError(f"Blinding requires 2 to {len(LABELS)} read directories")
    receipts = [json.loads((d / "receipt.json").read_text(encoding="utf-8")) for d in read_dirs]
    sigs = {(r["cohort_id"], r["track"], r["reader_profile_sha256"], r["n_assigned"]) for r in receipts}
    if len(sigs) != 1:
        raise ValueError("Compared runs must match cohort_id, track, reader_profile_sha256, and n_assigned")
    cohort_id, track, reader_sha, _ = next(iter(sigs))
    if not reader_sha:
        raise ValueError("Runs must use a locked reader profile before blinding")
    names = [r["system"]["name"] for r in receipts]
    if len(set(names)) != len(names):
        names = [f"{r['system']['name']}#{i + 1}" for i, r in enumerate(receipts)]
    ans_maps = {n: {a["case_id"]: a for a in json.loads((d / "answers.json").read_text(encoding="utf-8"))} for n, d in zip(names, read_dirs)}
    envs = {e["case_id"]: e for e in (json.loads(l) for l in cohort_path.read_text(encoding="utf-8").splitlines() if l.strip())}
    golds = {g["case_id"]: g for g in json.loads(gold_path.read_text(encoding="utf-8"))}
    rng, cids, labels = random.SystemRandom(), list(envs), list(LABELS[: len(names)])
    rng.shuffle(cids)
    items, key_items = [], []
    for idx, cid in enumerate(cids, start=1):
        iid, order, g = f"item_{idx:04d}", list(names), golds[cid]
        rng.shuffle(order)
        items.append({"item_id": iid, "question": envs[cid]["question"], "reference": g["reference"], "is_abstention": bool(g["is_abstention"]),
                      "answers": {labels[i]: ans_maps[s][cid]["answer"] for i, s in enumerate(order)}, "scores": {lab: None for lab in labels}})
        key_items.append({"item_id": iid, "case_id": cid, "is_abstention": bool(g["is_abstention"]), "order": order,
                          "dispositions": {s: ans_maps[s][cid]["disposition"] for s in order}})
    packet = {"schema_version": "gmes.blind_packet.v1", "cohort_id": cohort_id, "track": track, "reader_profile_sha256": reader_sha, "labels": labels, "items": items}
    out_dir.mkdir(parents=True, exist_ok=True)
    p_path = out_dir / "blind_packet.json"
    p_path.write_text(json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    p_sha = sha256_bytes(p_path.read_bytes())
    (out_dir / "key.private.json").write_text(json.dumps({"packet_sha256": p_sha, "cohort_id": cohort_id, "track": track, "systems": names, "read_dirs": [str(d.resolve()) for d in read_dirs], "items": key_items}, indent=2) + "\n", encoding="utf-8")
    return {"packet_sha256": p_sha, "items": len(items), "labels": labels}


def commit_verdict(verdict_path: Path, out_path: Path) -> dict[str, Any]:
    raw = verdict_path.read_bytes()
    v = json.loads(raw.decode("utf-8"))
    if v.get("schema_version") != "gmes.verdict.v1" or v.get("independent_no_trace_exposure") is not True:
        raise ValueError("Verdict must declare gmes.verdict.v1 and independent_no_trace_exposure=true")
    for row in v.get("verdicts", []):
        if not row.get("scores") or any(type(val) is not bool for val in row["scores"].values()):
            raise ValueError(f"Every score in {row.get('item_id')} must be boolean")
    commit = {"packet_sha256": v["packet_sha256"], "grader_id": v["grader_id"], "grader_lab": v["grader_lab"],
              "verdict_sha256": sha256_bytes(raw), "committed_utc": datetime.now(timezone.utc).isoformat()}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(commit, indent=2) + "\n", encoding="utf-8")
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
    v = json.loads(raw.decode("utf-8"))
    if v.get("packet_sha256") != p_sha or v.get("independent_no_trace_exposure") is not True:
        raise ValueError(f"{vp.name}: invalid packet_sha256 or independence flag")
    rows = v.get("verdicts") or []
    if {r["item_id"] for r in rows} != want_ids or len(rows) != len(want_ids):
        raise ValueError(f"{vp.name}: verdict item_ids mismatch")
    for r in rows:
        if set(r.get("scores") or {}) != want_labels or any(type(x) is not bool for x in r["scores"].values()):
            raise ValueError(f"{vp.name}: invalid boolean scores in {r['item_id']}")
    return v, sha256_bytes(raw)


def reconcile_and_unblind(blind_dir: Path, verdict_paths: list[Path], *, commit_paths: list[Path] = (), adjudicated_path: Path | None = None, out_path: Path | None = None) -> dict[str, Any]:
    p_bytes = (blind_dir / "blind_packet.json").read_bytes()
    p_sha, packet = sha256_bytes(p_bytes), json.loads(p_bytes.decode("utf-8"))
    key = json.loads((blind_dir / "key.private.json").read_text(encoding="utf-8"))
    if key["packet_sha256"] != p_sha:
        raise ValueError("key.private.json packet_sha256 mismatch")
    want_ids, want_labels = {it["item_id"] for it in packet["items"]}, set(packet["labels"])
    commits = {}
    for cp in commit_paths:
        c = json.loads(cp.read_text(encoding="utf-8"))
        if c.get("packet_sha256") != p_sha:
            raise ValueError(f"{cp.name}: commit packet_sha256 mismatch")
        commits[c["grader_id"]] = c
    loaded = []
    for vp in verdict_paths:
        v, v_sha = _load_checked_verdict(vp, p_sha, want_ids, want_labels)
        if commits:
            if v["grader_id"] not in commits:
                raise ValueError(f"{vp.name}: missing pre-commitment for grader {v['grader_id']}")
            if commits[v["grader_id"]]["verdict_sha256"] != v_sha:
                raise ValueError(f"{vp.name}: SHA-256 pre-commitment mismatch (tampered after commit)")
        loaded.append(v)

    inter_rater = None
    if len(loaded) >= 2:
        maps = [{r["item_id"]: r["scores"] for r in v["verdicts"]} for v in loaded]
        diffs, v0, v1 = [], [], []
        for it in packet["items"]:
            for lab in packet["labels"]:
                vals = [m[it["item_id"]][lab] for m in maps]
                v0.append(vals[0])
                v1.append(vals[1])
                if len(set(vals)) > 1:
                    diffs.append({"item_id": it["item_id"], "label": lab, "scores": vals})
        inter_rater = {
            "graders": [f"{v['grader_lab']}:{v['grader_id']}" for v in loaded],
            "raw_agreement": round((len(v0) - len(diffs)) / len(v0), 4),
            "cohens_kappa": round(_cohens_kappa(v0, v1), 4), "disagreements": len(diffs),
        }
        if diffs and adjudicated_path is None:
            raise ValueError(f"{len(diffs)} unresolved grading disagreements; supply --adjudicated: {diffs[:5]}")

    final_v = _load_checked_verdict(adjudicated_path, p_sha, want_ids, want_labels)[0] if adjudicated_path else loaded[0]
    v_map, pkt_ans = {r["item_id"]: r["scores"] for r in final_v["verdicts"]}, {it["item_id"]: it["answers"] for it in packet["items"]}
    per_system = {s: {"cases": {}, "dispositions": {k: 0 for k in DISPOSITIONS}} for s in key["systems"]}
    for k_it in key["items"]:
        iid, cid, is_abs = k_it["item_id"], k_it["case_id"], k_it["is_abstention"]
        for i, sys_name in enumerate(k_it["order"]):
            lab, pre = packet["labels"][i], k_it["dispositions"][sys_name]
            if pre in ERROR_DISPOSITIONS:
                disp = pre
            else:
                ok = bool(v_map[iid][lab])
                disp = ("abstained_correct" if ok else "abstained_false_positive") if is_abs else ("scored_correct" if ok else ("abstained_missed" if is_abstention_text(pkt_ans[iid][lab] or "") else "scored_incorrect"))
            per_system[sys_name]["cases"][cid] = disp
            per_system[sys_name]["dispositions"][disp] += 1
    graded = {"cohort_id": key["cohort_id"], "track": key["track"], "packet_sha256": p_sha, "read_dirs": key["read_dirs"], "inter_rater": inter_rater, "systems": per_system}
    (out_path or (blind_dir / "graded.json")).write_text(json.dumps(graded, indent=2) + "\n", encoding="utf-8")
    return graded
