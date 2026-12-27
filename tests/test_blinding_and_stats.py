"""Tests for end-to-end blinding, SHA-256 pre-commitments, exact McNemar p, and equivalence tiers."""
from __future__ import annotations
import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from gmes.blinding import commit_verdict, create_blind_packet, reconcile_and_unblind
from gmes.cohort import export_cohort
from gmes.readers import read_run
from gmes.runner import run_cohort
from gmes.stats import build_report, exact_mcnemar_p, holm_bonferroni, newcombe_paired_ci, wilson_ci
from plugins.converters.longmemeval_v2 import _load_records

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "smoke_dataset.json"


class TestBlindingAndStats(unittest.TestCase):
    def test_changed_reader_checkout_stops_before_inference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "cohort.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="identity", n=6, abs_quota=1)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, root / "run", track="1B", system_name="Example")
            for backend in ("mock", "ollama"):
                with self.subTest(backend=backend), patch("gmes.readers.runner_sha256", return_value="0" * 64), \
                     patch("gmes.readers._mock_answer") as mock_answer, patch("gmes.readers.call_reader_prompt") as transport:
                    with self.assertRaisesRegex(ValueError, "runner version"):
                        read_run(root / "run", cohort, root / "read", backend=backend)
                    mock_answer.assert_not_called()
                    transport.assert_not_called()
                    self.assertFalse((root / "read").exists())

    def test_identical_invalid_runner_ids_cannot_be_compared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dirs = [root / "a", root / "b"]
            for d in dirs:
                d.mkdir()
            for fields in ({}, *({"runner_sha256": v} for v in (None, "", "x" * 64, "a" * 63, "a" * 64 + "\n", 10**63))):
                with self.subTest(fields=fields):
                    for d in dirs:
                        (d / "receipt.json").write_text(json.dumps(fields), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "runner version"):
                        create_blind_packet(dirs, root / "cohort", root / "gold", root / "blind")
                    self.assertFalse((root / "blind").exists())

    def test_exact_mcnemar_golden_values(self) -> None:
        self.assertEqual(exact_mcnemar_p(0, 0), 1.0)
        self.assertEqual(exact_mcnemar_p(5, 5), 1.0)
        self.assertAlmostEqual(exact_mcnemar_p(8, 2), 112 / 1024, places=10)
        self.assertAlmostEqual(exact_mcnemar_p(10, 0), 2 / 1024, places=10)
        self.assertEqual(holm_bonferroni([0.01, 0.04, 0.20]), [0.03, 0.08, 0.2])
        lo, hi = wilson_ci(80, 100)
        self.assertTrue(0.70 < lo < 0.72 and 0.86 < hi < 0.88)
        plo, phi = newcombe_paired_ci(34, 8, 2, 6)
        self.assertTrue(plo < 0.0 < phi)

    def test_unicode_line_separators_in_chat_text(self) -> None:
        """Chat text may contain U+2028, U+2029 or U+0085; only a newline ends a JSONL record."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
            for row in rows:
                for session in row["haystack_sessions"]:
                    for msg in session:
                        msg["content"] += " one\u2028two\u2029three\u0085four"
            source, cohort = root / "source.json", root / "cohort.jsonl"
            source.write_text(json.dumps(rows), encoding="utf-8")
            export_cohort(source, cohort, cohort_id="unicode-v1", n=6, abs_quota=1)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            for name in ("a", "b"):
                run_cohort(cohort, cmd, root / f"run_{name}", track="1B", system_name=name)
                read_run(root / f"run_{name}", cohort, root / f"read_{name}", backend="mock")
            meta = create_blind_packet([root / "read_a", root / "read_b"], cohort, cohort.with_suffix(".gold.private.json"), root / "blind")
            self.assertEqual(meta["items"], 6)

            records = root / "records.jsonl"
            records.write_text(json.dumps({"text": "one\u2028two"}, ensure_ascii=False) + "\n", encoding="utf-8")
            self.assertEqual(_load_records(records), [{"text": "one\u2028two"}])

    def test_full_e2e_blind_commit_reconcile_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "cohort.jsonl"
            gold = cohort.with_suffix(".gold.private.json")
            export_cohort(FIXTURE, cohort, cohort_id="e2e-v1", n=6, abs_quota=1)

            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, root / "run_a", track="1B", system_name="AlphaMem")
            run_cohort(cohort, cmd, root / "run_b", track="1B", system_name="BetaMem")
            read_run(root / "run_a", cohort, root / "read_a", backend="mock")
            read_run(root / "run_b", cohort, root / "read_b", backend="mock")

            receipt_path = root / "read_b" / "receipt.json"
            receipt_text = receipt_path.read_text(encoding="utf-8")
            receipt_path.write_text(json.dumps({**json.loads(receipt_text), "runner_sha256": "0" * 64}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "runner version"):
                create_blind_packet([root / "read_a", root / "read_b"], cohort, gold, root / "blind_mixed")
            receipt_path.write_text(receipt_text, encoding="utf-8")

            bdir = root / "blind"
            meta = create_blind_packet([root / "read_a", root / "read_b"], cohort, gold, bdir)
            pkt_text = (bdir / "blind_packet.json").read_text(encoding="utf-8")
            self.assertNotIn("AlphaMem", pkt_text)
            self.assertNotIn("BetaMem", pkt_text)
            self.assertNotIn("q_user_01", pkt_text)
            pkt = json.loads(pkt_text)

            def _make_verdict(path: Path, gid: str, lab: str, flip_first: bool = False) -> None:
                rows = []
                for idx, it in enumerate(pkt["items"]):
                    scores = {}
                    for l in pkt["labels"]:
                        ans = (it["answers"][l] or "").lower()
                        ok = ans.startswith("unknown") if it["is_abstention"] else (not ans.startswith("unknown") and bool(ans))
                        if flip_first and idx == 0 and l == "A":
                            ok = not ok
                        scores[l] = ok
                    rows.append({"item_id": it["item_id"], "scores": scores})
                v = {"schema_version": "gmes.verdict.v1", "packet_sha256": meta["packet_sha256"], "grader_id": gid,
                     "grader_lab": lab, "grader_kind": "human", "independent_no_trace_exposure": True, "verdicts": rows}
                path.write_text(json.dumps(v, indent=2) + "\n", encoding="utf-8")

            v1, v2, v_diff = root / "v1.json", root / "v2.json", root / "v_diff.json"
            _make_verdict(v1, "g1", "LabA")
            _make_verdict(v2, "g2", "LabB")
            _make_verdict(v_diff, "g3", "LabC", flip_first=True)
            c1, c2 = root / "c1.json", root / "c2.json"
            commit_verdict(v1, c1)
            commit_verdict(v2, c2)

            # Disagreement without adjudication must fail closed.
            with self.assertRaises(ValueError):
                reconcile_and_unblind(bdir, [v1, v_diff])

            # Agreed committed verdicts unblind cleanly and generate non-confirmatory report.
            graded = reconcile_and_unblind(bdir, [v1, v2], commit_paths=[c1, c2])
            self.assertEqual(graded["inter_rater"]["raw_agreement"], 1.0)
            self.assertEqual(graded["inter_rater"]["disagreements"], 0)
            rep = build_report(bdir / "graded.json", root / "report")
            self.assertFalse(rep["confirmatory"])
            self.assertEqual(rep["systems"][0]["equivalence_tier"], 1)
            self.assertEqual(rep["systems"][1]["equivalence_tier"], 1)
            self.assertTrue((root / "report" / "report.md").is_file())
            self.assertGreaterEqual(rep["systems"][0]["dispositions"]["abstained_correct"], 1)

            # Post-commit tampering must fail closed.
            v2.write_text(v2.read_text(encoding="utf-8") + " ", encoding="utf-8")
            with self.assertRaises(ValueError):
                reconcile_and_unblind(bdir, [v1, v2], commit_paths=[c1, c2])


if __name__ == "__main__":
    unittest.main()
