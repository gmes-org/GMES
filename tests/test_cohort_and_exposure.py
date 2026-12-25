"""Tests for deterministic cohort selection, prior-exposure union, and blind envelopes."""
from __future__ import annotations
import json, tempfile, unittest
from pathlib import Path
from gmes.cohort import export_cohort, parse_iso_date

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "smoke_dataset.json"


class TestCohortAndExposure(unittest.TestCase):
    def test_parse_iso_date_formats(self) -> None:
        self.assertEqual(parse_iso_date("2023/05/30 (Tue) 22:17"), "2023-05-30T22:17:00Z")
        self.assertEqual(parse_iso_date("2024-06-01T10:00:00Z"), "2024-06-01T10:00:00Z")

    def test_union_prior_exposure_and_zero_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ex_a = root / "lab_a.json"
            ex_b = root / "lab_b.txt"
            ex_a.write_text(json.dumps({"excluded_ids": ["q_user_01"]}), encoding="utf-8")
            ex_b.write_text("# Lab B prior dev IDs\nq_miss_08_abs\n", encoding="utf-8")
            out = root / "cohort.jsonl"
            m1 = export_cohort(FIXTURE, out, cohort_id="test-v1", n=5, abs_quota=1, seed="seed-1", exclude_paths=[ex_a, ex_b])
            self.assertEqual(m1["n_assigned"], 5)
            self.assertEqual(m1["abs_quota"], 1)
            self.assertEqual(m1["exclusions_count"], 2)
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

            out2 = root / "cohort2.jsonl"
            m2 = export_cohort(FIXTURE, out2, cohort_id="test-v1", n=5, abs_quota=1, seed="seed-1", exclude_paths=[ex_a, ex_b])
            self.assertEqual(m1["manifest_sha256"], m2["manifest_sha256"])

    def test_insufficient_eligible_after_exclusion_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ex = Path(tmp) / "all_abs.json"
            ex.write_text(json.dumps(["q_miss_07_abs", "q_miss_08_abs"]), encoding="utf-8")
            with self.assertRaises(ValueError):
                export_cohort(FIXTURE, Path(tmp) / "c.jsonl", cohort_id="x", n=4, abs_quota=1, exclude_paths=[ex])


if __name__ == "__main__":
    unittest.main()
