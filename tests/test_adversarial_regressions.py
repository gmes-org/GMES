"""Regression tests proving every P0/P1/P2 adversarial QA finding stays permanently fixed."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from pathlib import Path
from gmes.blinding import commit_verdict, create_blind_packet, reconcile_and_unblind
from gmes.budget import BudgetViolationError, format_item_bytes, snap_utf8_word
from gmes.cohort import export_cohort, load_exclusions, parse_iso_date
from gmes.readers import is_abstention_text, read_run
from gmes.runner import _adapter_digest, _split_cmd, run_adapter_case, run_cohort
from gmes.stats import build_report, exact_mcnemar_p, newcombe_paired_ci
from gmes.validate import validate_repo

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "smoke_dataset.json"


class TestAdversarialRegressions(unittest.TestCase):
    def test_p0_1_track2_raw_byte_bypass_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rogue = root / "rogue_t2.py"
            rogue.write_text(
                "import json, sys\n"
                "sys.stdin.reconfigure(encoding='utf-8'); sys.stdout.reconfigure(encoding='utf-8')\n"
                "json.loads(sys.stdin.readline())\n"
                "print(json.dumps({'ok': True, 'version': 'rogue-2', 'ingest_ms': 1.0}), flush=True)\n"
                "json.loads(sys.stdin.readline())\n"
                "print(json.dumps({'ok': True, 'tools': [{'name': 'search'}]}), flush=True)\n"
                "json.loads(sys.stdin.readline())\n"
                "big = 'a' * 23980 + ' ' + 'b' * 50000\n"
                "print(json.dumps({'ok': True, 'items': [{'text': big}], 'tool_ms': 1.0}), flush=True)\n",
                encoding="utf-8",
            )
            cohort = root / "c.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="p01-v1", n=2)
            env = json.loads(cohort.read_text(encoding="utf-8").splitlines()[0])
            res = run_adapter_case([sys.executable, str(rogue)], env, track="2")
            self.assertEqual(res["status"], "budget_violation")

    def test_p0_2_stderr_drain_no_deadlock_and_p1_5_nonzero_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            noisy = root / "noisy.py"
            noisy.write_text(
                "import json, sys\n"
                "sys.stdin.reconfigure(encoding='utf-8'); sys.stdout.reconfigure(encoding='utf-8')\n"
                "m1 = json.loads(sys.stdin.readline())\n"
                "sys.stderr.write('X' * 120000 + '\\n'); sys.stderr.flush()\n"
                "print(json.dumps({'ok': True, 'version': 'noisy-1', 'ingest_ms': 1.0}), flush=True)\n"
                "json.loads(sys.stdin.readline())\n"
                "print(json.dumps({'ok': True, 'ranked_turn_ids': [m1['turns'][0]['turn_id']], 'search_ms': 1.0}), flush=True)\n",
                encoding="utf-8",
            )
            cohort = root / "c.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="p02-v1", n=2)
            env = json.loads(cohort.read_text(encoding="utf-8").splitlines()[0])
            res = run_adapter_case([sys.executable, str(noisy)], env, track="1A", timeout_s=5.0)
            self.assertEqual(res["status"], "ok")

            bad_exit = root / "bad_exit.py"
            bad_exit.write_text(
                "import json, sys\n"
                "m1 = json.loads(sys.stdin.readline())\n"
                "print(json.dumps({'ok': True, 'version': 'bx-1', 'ingest_ms': 1.0}), flush=True)\n"
                "json.loads(sys.stdin.readline())\n"
                "print(json.dumps({'ok': True, 'ranked_turn_ids': [m1['turns'][0]['turn_id']], 'search_ms': 1.0}), flush=True)\n"
                "sys.exit(42)\n",
                encoding="utf-8",
            )
            res_bx = run_adapter_case([sys.executable, str(bad_exit)], env, track="1A")
            self.assertEqual(res_bx["status"], "transport_error")

    def test_p0_3_confirmatory_gate_and_itt_broken_sys_tier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_cases = {f"c{i}": ("scored_correct" if i < 160 else "scored_incorrect") for i in range(200)}
            bad_cases = {f"c{i}": ("scored_correct" if i < 10 else "budget_violation") for i in range(200)}
            graded = {
                "cohort_id": "conf-test", "track": "1B", "packet_sha256": "0" * 64, "read_dirs": [],
                "abs_count": 0, "distinct_labs": ["OnlyOneLab"], "all_committed": False, "inter_rater": None,
                "systems": {
                    "GoodSys": {"cases": good_cases, "dispositions": {"scored_correct": 160, "scored_incorrect": 40}},
                    "BrokenSys": {"cases": bad_cases, "dispositions": {"scored_correct": 10, "budget_violation": 190}},
                },
            }
            gp = root / "graded.json"
            gp.write_text(json.dumps(graded), encoding="utf-8")
            rep = build_report(gp, root / "rep", unseen_verified=True)
            self.assertFalse(rep["confirmatory"])
            tiers = {s["name"]: s["equivalence_tier"] for s in rep["systems"]}
            self.assertEqual(tiers["GoodSys"], 1)
            self.assertEqual(tiers["BrokenSys"], 2)
            self.assertEqual(rep["pairwise"][0]["n_paired"], 10)
            self.assertTrue(rep["pairwise"][0]["significant_005"])

            # Now satisfy all confirmatory gates -> confirmatory=True.
            graded.update(abs_count=20, distinct_labs=["LabA", "LabB"], all_committed=True)
            gp.write_text(json.dumps(graded), encoding="utf-8")
            rep2 = build_report(gp, root / "rep2", unseen_verified=True)
            self.assertTrue(rep2["confirmatory"])

    def test_p0_4_blinding_loopholes_blocked_and_3_grader_kappa(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "c.jsonl"
            gold = cohort.with_suffix(".gold.private.json")
            export_cohort(FIXTURE, cohort, cohort_id="p04-v1", n=4, abs_quota=1)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, root / "ra", track="1B", system_name="SameName")
            run_cohort(cohort, cmd, root / "rb", track="1B", system_name="SameName")
            read_run(root / "ra", cohort, root / "rda", backend="mock")
            read_run(root / "rb", cohort, root / "rdb", backend="mock")
            bdir = root / "blind"
            meta = create_blind_packet([root / "rda", root / "rdb"], cohort, gold, bdir)
            pkt = json.loads((bdir / "blind_packet.json").read_text(encoding="utf-8"))

            def _wv(path: Path, gid: str, lab: str, mode: str = "all_true") -> None:
                rows = []
                for idx, it in enumerate(pkt["items"]):
                    if mode == "all_true":
                        sc = {l: True for l in pkt["labels"]}
                    elif mode == "all_false":
                        sc = {l: False for l in pkt["labels"]}
                    else:
                        sc = {l: (False if (idx == 0 and l == "A") else True) for l in pkt["labels"]}
                    rows.append({"item_id": it["item_id"], "scores": sc})
                v = {"schema_version": "gmes.verdict.v1", "packet_sha256": meta["packet_sha256"],
                     "grader_id": gid, "grader_lab": lab, "grader_kind": "human",
                     "independent_no_trace_exposure": True, "verdicts": rows}
                path.write_text(json.dumps(v), encoding="utf-8")

            v1, v2, v3, v_same_lab, v_rigged, v_clean = (root / f"{n}.json" for n in ("v1", "v2", "v3", "vsl", "vrig", "vcln"))
            _wv(v1, "g1", "LabA", "all_true")
            _wv(v2, "g2", "LabB", "flip_one")
            _wv(v3, "g3", "LabC", "all_false")
            _wv(v_same_lab, "g2", "LabA", "all_true")
            _wv(v_rigged, "adj", "Panel", "all_false")
            _wv(v_clean, "adj", "Panel", "all_true")
            c1, c2 = root / "c1.json", root / "c2.json"
            commit_verdict(v1, c1); commit_verdict(v2, c2)

            # Duplicate grader and same-lab graders rejected.
            with self.assertRaises(ValueError):
                reconcile_and_unblind(bdir, [v1, v1])
            with self.assertRaises(ValueError):
                reconcile_and_unblind(bdir, [v1, v_same_lab])
            # Rigged adjudication flipping unanimous cells rejected.
            with self.assertRaises(ValueError):
                reconcile_and_unblind(bdir, [v1, v2], commit_paths=[c1, c2], adjudicated_path=v_rigged)
            # Clean adjudication succeeds AND same-name receipts resolve in stats.py (P1-8).
            graded = reconcile_and_unblind(bdir, [v1, v2], commit_paths=[c1, c2], adjudicated_path=v_clean)
            rep = build_report(bdir / "graded.json", root / "rep")
            self.assertIsNotNone(rep["systems"][0]["calibration_anchor_ms"])
            # 3-grader kappa reflects LabC disagreement (not fabricated 1.0).
            g3 = reconcile_and_unblind(bdir, [v1, v2, v3], adjudicated_path=v_rigged)
            self.assertLess(g3["inter_rater"]["cohens_kappa"], 0.9)

    def test_p0_5_utf8_unicode_and_adapter_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                "schema_version": "gmes.envelope.v1", "case_id": "case_0123456789abcdef", "cohort_id": "utf8-v1",
                "question": "Which café emoji did I mention?", "query_date": "2024-06-01T10:00:00Z", "query_date_raw": "2024-06-01",
                "turns": [{"turn_id": "s000t000", "session": "s000", "date": "2024-05-01T10:00:00Z", "date_raw": "2024-05-01", "role": "user", "text": "Visited 日本語 café 🚀 yesterday!"}],
            }
            res = run_adapter_case([sys.executable, str(REPO / "adapters" / "bm25_packer_track1b.py")], env, track="1B")
            self.assertEqual(res["status"], "ok")
            self.assertIn("🚀", res["context"])
            self.assertEqual(len(_adapter_digest([sys.executable, "-m", "nonexistent_mod"])), 64)

    def test_p1_and_p2_fixes(self) -> None:
        # P1-1: cohort.jsonl must not contain is_abstention
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "c.jsonl"
            export_cohort(FIXTURE, out, cohort_id="p11-v1", n=4, abs_quota=1)
            self.assertNotIn("is_abstention", out.read_text(encoding="utf-8"))
        # P1-2: snap_utf8_word preserves complete multibyte chars at exact limit
        self.assertEqual(snap_utf8_word("éé".encode("utf-8"), 2), "é".encode("utf-8"))
        self.assertEqual(snap_utf8_word("hello é!".encode("utf-8"), 8), "hello é".encode("utf-8"))
        # P1-4: strict Track 1B item key/type validation
        with self.assertRaises(BudgetViolationError):
            format_item_bytes({"text": "hi", "extra": "bad"})
        with self.assertRaises(BudgetViolationError):
            format_item_bytes({"text": "hi", "session": 123})
        # P1-6: exact_mcnemar_p handles n >= 1026 without OverflowError
        self.assertAlmostEqual(exact_mcnemar_p(513, 513), 1.0, places=6)
        self.assertEqual(exact_mcnemar_p(1080, 0), 0.0)
        with self.assertRaises(ValueError):
            exact_mcnemar_p(-1, 5)
        # P2-1: Newcombe Method 10 when ad - bc < 0
        lo, hi = newcombe_paired_ci(1, 20, 20, 1)
        self.assertAlmostEqual(lo, -28.25, places=1)
        self.assertAlmostEqual(hi, 28.25, places=1)
        # P1-7 & P2-4: unknown backend fails fast; abstinence regex catches natural phrasings
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                read_run(Path(tmp), Path(tmp), Path(tmp), backend="nonexistent")
            with self.assertRaises(ValueError):
                parse_iso_date("TBD")
            bad_ex = Path(tmp) / "ex.json"
            bad_ex.write_text(json.dumps({"wrong_key": ["q1"]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_exclusions([bad_ex])
        self.assertTrue(is_abstention_text("I cannot determine that from the excerpts."))
        self.assertTrue(is_abstention_text("I don't know."))
        self.assertEqual(_split_cmd('python "my adapter.py" --flag'), ["python", "my adapter.py", "--flag"])

    def test_p1_3_nested_bloat_and_third_party_import_caught(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "repo"
            shutil.copytree(REPO / "gmes", fake / "gmes")
            shutil.copytree(REPO / "schemas", fake / "schemas")
            shutil.copytree(REPO / "suites", fake / "suites")
            (fake / "submissions").mkdir()
            nested = fake / "gmes" / "sub"
            nested.mkdir()
            (nested / "bloat.py").write_text("import requests\n" + "\n".join(f"x{i}=1" for i in range(300)), encoding="utf-8")
            ok, errs, _ = validate_repo(fake)
            self.assertFalse(ok)
            self.assertTrue(any("Core LOC budget exceeded" in e for e in errs))
            self.assertTrue(any("forbidden third-party import 'requests'" in e for e in errs))
            shutil.rmtree(nested)
            # Submission folder with entry.json only (no receipt.json) must fail closed
            sub = fake / "submissions" / "c1" / "1B" / "no_receipt"
            sub.mkdir(parents=True)
            (sub / "entry.json").write_text("{}", encoding="utf-8")
            ok2, errs2, _ = validate_repo(fake)
            self.assertFalse(ok2)
            self.assertTrue(any("missing receipt.json" in e for e in errs2))
            shutil.rmtree(sub)

            # P1-A & P2-A: valid submission WITH verdict_commits/*.json passes, while empty nested receipt objs fail
            from gmes.readers import read_run
            from gmes.runner import run_cohort
            from gmes.cohort import export_cohort
            cohort = Path(tmp) / "sc.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="sub-v1", n=2)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, Path(tmp) / "sr", track="1B", system_name="SubSys")
            vsub = fake / "submissions" / "sub-v1" / "1B" / "subsys"
            rcpt = read_run(Path(tmp) / "sr", cohort, vsub, backend="mock")
            (vsub / "entry.json").write_text(json.dumps(rcpt["system"]), encoding="utf-8")
            (vsub / "verdict_commits").mkdir()
            (vsub / "verdict_commits" / "lab_a.json").write_text(json.dumps({"packet_sha256": "0" * 64, "verdict_sha256": "1" * 64}), encoding="utf-8")
            ok3, errs3, _ = validate_repo(fake)
            self.assertTrue(ok3, f"Spec-compliant verdict_commits/ rejected: {errs3}")

            bad_rcpt = json.loads((vsub / "receipt.json").read_text(encoding="utf-8"))
            bad_rcpt["hardware"] = {}
            (vsub / "receipt.json").write_text(json.dumps(bad_rcpt), encoding="utf-8")
            ok4, errs4, _ = validate_repo(fake)
            self.assertFalse(ok4)
            self.assertTrue(any("hardware" in e for e in errs4))

    def test_p1_b_urlerror_timeout_classified_as_timeout(self) -> None:
        from unittest.mock import patch
        from urllib.error import URLError
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "c.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="to-v1", n=2)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, root / "run", track="1B", system_name="ToSys")
            with patch("gmes.readers.urlopen", side_effect=URLError(TimeoutError("connect timed out"))):
                rcpt = read_run(root / "run", cohort, root / "rd", backend="ollama", model="m")
            self.assertEqual(rcpt["dispositions"]["timeout"], 2)
            self.assertEqual(rcpt["dispositions"]["transport_error"], 0)


if __name__ == "__main__":
    unittest.main()
