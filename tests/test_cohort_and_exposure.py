"""Tests for deterministic cohort selection, multi-lab prior-exposure union, and blind envelopes."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from gmes import sha256_bytes, sha256_json
from gmes.cli import main as cli_main
from gmes.cohort import export_cohort, load_exclusion_sources, parse_iso_date
from gmes.runner import run_cohort

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "smoke_dataset.json"


def _make_large_lmes(n_ans: int = 300, n_abs: int = 40) -> list[dict]:
    cats = [
        "single-session-user", "single-session-assistant", "single-session-preference",
        "multi-session", "temporal-reasoning", "knowledge-update",
    ]
    rows = []
    for i in range(n_ans):
        cat = cats[i % len(cats)]
        rows.append({
            "question_id": f"lmes_q_{i:04d}",
            "question_type": cat,
            "question": f"What fact was stored in synthetic case {i}?",
            "question_date": "2024/06/01 (Sat) 10:00",
            "answer": f"Fact-{i}",
            "answer_session_ids": [f"answer_s_{i}"],
            "haystack_session_ids": [f"distractor_{i}", f"answer_s_{i}"],
            "haystack_dates": ["2024/04/01 (Mon) 09:00", "2024/05/01 (Wed) 11:00"],
            "haystack_sessions": [
                [{"role": "user", "content": f"Unrelated distractor note {i}."}],
                [{"role": "user", "content": f"The stored fact for case {i} is Fact-{i}."}],
            ],
        })
    for j in range(n_abs):
        rows.append({
            "question_id": f"lmes_abs_{j:04d}_abs",
            "question_type": cats[j % len(cats)],
            "question": f"What unmentioned secret exists for abstention case {j}?",
            "question_date": "2024/06/15 (Sat) 12:00",
            "answer": "Unknown (never mentioned)",
            "answer_session_ids": [],
            "haystack_session_ids": [f"abs_distractor_{j}"],
            "haystack_dates": ["2024/05/10 (Fri) 08:00"],
            "haystack_sessions": [[{"role": "user", "content": f"Routine message {j}."}]],
        })
    return rows


class TestCohortAndExposure(unittest.TestCase):
    def test_parse_iso_date_formats(self) -> None:
        self.assertEqual(parse_iso_date("2023/05/30 (Tue) 22:17"), "2023-05-30T22:17:00Z")
        self.assertEqual(parse_iso_date("2024-06-01T10:00:00Z"), "2024-06-01T10:00:00Z")

    def test_union_prior_exposure_and_zero_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ex_a = root / "lab_a.json"
            ex_b = root / "lab_b.txt"
            ex_a.write_text(json.dumps({"lab": "LabA", "excluded_ids": ["q_user_01"]}), encoding="utf-8")
            ex_b.write_text("# Lab B prior dev IDs\nq_miss_08_abs\n", encoding="utf-8")
            out = root / "cohort.jsonl"
            m1 = export_cohort(FIXTURE, out, cohort_id="test-v1", n=5, abs_quota=1, seed="seed-1", exclude_paths=[ex_a, ex_b])
            self.assertEqual(m1["n_assigned"], 5)
            self.assertEqual(m1["abs_quota"], 1)
            self.assertEqual(m1["exclusions_count"], 2)
            self.assertEqual(len(m1["exclusion_sources"]), 2)
            self.assertFalse(m1["confirmatory_eligible"])

            raw_jsonl = out.read_text(encoding="utf-8")
            self.assertNotIn("answer_", raw_jsonl)
            self.assertNotIn("q_user_01", raw_jsonl)
            self.assertNotIn("q_temp_02", raw_jsonl)
            golds = json.loads(out.with_suffix(".gold.private.json").read_text(encoding="utf-8"))
            src_ids = {g["source_question_id"] for g in golds}
            self.assertNotIn("q_user_01", src_ids)
            self.assertNotIn("q_miss_08_abs", src_ids)
            self.assertIn("q_miss_07_abs", src_ids)

            # Order invariance across reversed exclusion-file ordering
            out2 = root / "cohort2.jsonl"
            m2 = export_cohort(FIXTURE, out2, cohort_id="test-v1", n=5, abs_quota=1, seed="seed-1", exclude_paths=[ex_b, ex_a])
            self.assertEqual(m1["manifest_sha256"], m2["manifest_sha256"])
            self.assertEqual(out.read_bytes(), out2.read_bytes())

    def test_insufficient_eligible_after_exclusion_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ex = Path(tmp) / "all_abs.json"
            ex.write_text(json.dumps(["q_miss_07_abs", "q_miss_08_abs"]), encoding="utf-8")
            with self.assertRaises(ValueError):
                export_cohort(FIXTURE, Path(tmp) / "c.jsonl", cohort_id="x", n=4, abs_quota=1, exclude_paths=[ex])

    def test_phase1_n200_multilab_suite_and_manifest_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "synthetic_lmes.json"
            src.write_text(json.dumps(_make_large_lmes(300, 40)), encoding="utf-8", newline="\n")
            src_sha = sha256_bytes(src.read_bytes())

            # Base Phase 1 suite template pinned to our synthetic dataset digest
            phase1 = json.loads((REPO / "suites" / "phase1_core_lmes.json").read_text(encoding="utf-8"))
            self.assertTrue(phase1["confirmatory"])
            self.assertEqual(phase1["n_target"], 200)
            self.assertEqual(phase1["abs_quota"], 20)
            self.assertEqual(phase1["min_exclusion_labs"], 2)
            suite_file = root / "phase1_test.json"
            suite_file.write_text(json.dumps({**phase1, "source_sha256": src_sha}, indent=2), encoding="utf-8", newline="\n")

            # Three independent labs with overlapping IDs plus one zero-exposure declaration
            ex_t = root / "lab_one.json"
            ex_a = root / "lab_two.txt"
            ex_c = root / "lab_three.json"
            ex_t.write_text(json.dumps({"lab": "LabOne", "excluded_ids": [f"lmes_q_{i:04d}" for i in range(50)] + ["lmes_abs_0000_abs"]}), encoding="utf-8")
            ex_a.write_text("# LabTwo pilot IDs (overlaps 25 with LabOne)\n" + "\n".join([f"lmes_q_{i:04d}" for i in range(25, 75)] + ["lmes_abs_0001_abs"]) + "\n", encoding="utf-8")
            ex_c.write_text(json.dumps({"lab": "LabThree", "excluded_ids": []}), encoding="utf-8")

            # 1. CLI repeatable --exclude-file + --suite exports confirmatory N=200 unseen cohort
            out_a = root / "phase1_a.jsonl"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main([
                    "export", "--source", str(src), "--suite", str(suite_file),
                    "--exclude-file", str(ex_t), "--exclude-file", str(ex_a), "--exclude-file", str(ex_c),
                    "--out", str(out_a),
                ])
            self.assertEqual(rc, 0)
            manifest_a = json.loads(out_a.with_suffix(".manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest_a["confirmatory_eligible"])
            self.assertEqual(manifest_a["n_assigned"], 200)
            self.assertEqual(manifest_a["abs_quota"], 20)
            self.assertEqual(manifest_a["exclusions_count"], 77)  # 75 ans union + 2 abs
            self.assertEqual(manifest_a["suite_id"], "phase1-core-lmes-v1")
            self.assertEqual(len(manifest_a["exclusion_sources"]), 3)
            self.assertEqual(sum(manifest_a["category_counts"].values()), 200)
            # Every category is cleanly balanced (180 answerable / 6 = 30 each, plus _abs)
            self.assertTrue(all(v >= 30 for v in manifest_a["category_counts"].values()))
            # Zero local host paths leaked in exclusion_sources
            self.assertNotIn(str(root), json.dumps(manifest_a["exclusion_sources"]))

            # Verify zero excluded IDs leaked into selected golds
            golds = json.loads(out_a.with_suffix(".gold.private.json").read_text(encoding="utf-8"))
            union_ids, _ = load_exclusion_sources([ex_t, ex_a, ex_c])
            self.assertTrue(union_ids.isdisjoint({g["source_question_id"] for g in golds}))

            # 2. Order invariance across 3 labs' exclusion files
            out_b = root / "phase1_b.jsonl"
            manifest_b = export_cohort(src, out_b, suite_path=suite_file, exclude_paths=[ex_c, ex_a, ex_t])
            self.assertEqual(manifest_a["manifest_sha256"], manifest_b["manifest_sha256"])
            self.assertEqual(out_a.read_bytes(), out_b.read_bytes())

            # 3. Suite fail-closed guards: single lab, case-spoofed duplicate lab, wrong source sha256, n < 200
            with self.assertRaisesRegex(ValueError, "distinct labs"):
                export_cohort(src, root / "bad_1lab.jsonl", suite_path=suite_file, exclude_paths=[ex_t])
            ex_spoof = root / "lab_one_spoof.json"
            ex_spoof.write_text(json.dumps({"lab": "labone", "excluded_ids": ["lmes_q_0099"]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "distinct labs"):
                export_cohort(src, root / "bad_spoof.jsonl", suite_path=suite_file, exclude_paths=[ex_t, ex_spoof])
            bad_suite = root / "bad_sha_suite.json"
            bad_suite.write_text(json.dumps({**phase1, "source_sha256": "0" * 64}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                export_cohort(src, root / "bad_sha.jsonl", suite_path=bad_suite, exclude_paths=[ex_t, ex_a])
            with self.assertRaisesRegex(ValueError, "Confirmatory suite requires"):
                export_cohort(src, root / "bad_n.jsonl", suite_path=suite_file, n=50, exclude_paths=[ex_t, ex_a])

            # 4. Non-string garbage exclusion entries rejected fail-closed
            bad_excl = root / "bad_types.json"
            bad_excl.write_text(json.dumps({"lab": "Bad", "excluded_ids": [123, True]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must be strings"):
                load_exclusion_sources([bad_excl])

            # 5. Tampered manifest.json rejected fail-closed by run_cohort
            m_small = root / "small.jsonl"
            export_cohort(FIXTURE, m_small, cohort_id="tamper-v1", n=2, abs_quota=0)
            mpath = m_small.with_suffix(".manifest.json")
            tampered = json.loads(mpath.read_text(encoding="utf-8"))
            tampered["exclusions_count"] = 999
            mpath.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(ValueError, "manifest_sha256"):
                run_cohort(m_small, f"{sys.executable} {REPO / 'adapters' / 'bm25_track1a.py'}", root / "run_tamp", track="1A")

            # 6. PR #8 QA regressions: P0-1, P1-1..P1-4, P2-1, P2-2
            # P0-1: deleting manifest_sha256 or cohort_sha256 from manifest.json must fail closed
            tampered.pop("manifest_sha256", None)
            mpath.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(ValueError, "manifest_sha256"):
                run_cohort(m_small, f"{sys.executable} {REPO / 'adapters' / 'bm25_track1a.py'}", root / "run_del_msha", track="1A")
            tampered.pop("cohort_sha256", None)
            mpath.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(ValueError, "cohort.jsonl SHA-256"):
                run_cohort(m_small, f"{sys.executable} {REPO / 'adapters' / 'bm25_track1a.py'}", root / "run_del_csha", track="1A")

            # P1-1: whitespace-padded or whitespace-only filenames cannot spoof distinct labs
            f_a1 = root / "lab_ws.txt"
            f_a2 = root / "lab_ws .txt"
            f_blank = root / "   .txt"
            f_a1.write_text("lmes_q_0001\n", encoding="utf-8")
            f_a2.write_text("lmes_q_0002\n", encoding="utf-8")
            f_blank.write_text("lmes_q_0003\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "distinct labs"):
                export_cohort(src, root / "bad_ws.jsonl", suite_path=suite_file, exclude_paths=[f_a1, f_a2])
            with self.assertRaisesRegex(ValueError, "non-empty lab"):
                load_exclusion_sources([f_blank])

            # P1-2: 0-byte / whitespace-only .json exclusion files fail JSON parsing
            e_json = root / "empty.json"
            e_json.write_text("   \n", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                load_exclusion_sources([e_json])

            # P1-3: overriding pinned seed on confirmatory suite rejected; non-confirmatory suite stamps confirmatory_eligible=False
            with self.assertRaisesRegex(ValueError, "pinned seed"):
                export_cohort(src, root / "bad_seed.jsonl", suite_path=suite_file, seed="cherry-picked", exclude_paths=[ex_t, ex_a])
            nonconf_suite = root / "nonconf.json"
            nonconf_suite.write_text(json.dumps({**phase1, "confirmatory": False, "source_sha256": src_sha}), encoding="utf-8")
            m_nc = export_cohort(src, root / "nc.jsonl", suite_path=nonconf_suite, exclude_paths=[ex_t, ex_a])
            self.assertFalse(m_nc["confirmatory_eligible"])

            # P1-4: malformed sibling list key inside JSON exclusion object fails closed
            bad_sib = root / "bad_sib.json"
            bad_sib.write_text(json.dumps({"lab": "LabX", "excluded_ids": [], "question_ids": "lmes_q_0005"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid exclusion list"):
                load_exclusion_sources([bad_sib])

            # P2-1: identical bytes under two filenames yield identical manifest_sha256 regardless of CLI order
            c_a, c_b = root / "copy_a.json", root / "copy_b.json"
            payload_dup = json.dumps({"lab": "LabDup", "excluded_ids": ["q_user_01"]})
            c_a.write_text(payload_dup, encoding="utf-8")
            c_b.write_text(payload_dup, encoding="utf-8")
            m_ab = export_cohort(FIXTURE, root / "dup_ab.jsonl", cohort_id="dup-v1", n=4, exclude_paths=[c_a, c_b])
            m_ba = export_cohort(FIXTURE, root / "dup_ba.jsonl", cohort_id="dup-v1", n=4, exclude_paths=[c_b, c_a])
            self.assertEqual(m_ab["manifest_sha256"], m_ba["manifest_sha256"])

            # P2-2: UTF-8 BOM on .txt exclusion file stripped cleanly
            bom_txt = root / "bom.txt"
            bom_txt.write_bytes(b"\xef\xbb\xbfq_user_01\nq_temp_02\n")
            bom_ids, _ = load_exclusion_sources([bom_txt])
            self.assertIn("q_user_01", bom_ids)
            self.assertNotIn("\ufeffq_user_01", bom_ids)


if __name__ == "__main__":
    unittest.main()
