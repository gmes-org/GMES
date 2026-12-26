"""Tests for Milestone 2 PR C: Phase 2 converters (LoCoMo, LongMemEval-V2, BEAM) and deterministic grader plugin."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

from gmes.blinding import create_blind_packet
from gmes.cli import main as cli_main
from gmes.readers import read_run
from gmes.runner import run_cohort
from gmes.stats import build_report
from gmes.validate import validate_receipt_obj
from plugins.converters._dates import parse_utc_datetime
from plugins.converters.beam import convert_beam
from plugins.converters.locomo import convert_locomo, parse_locomo_date
from plugins.converters.longmemeval_v2 import convert_longmemeval_v2
from plugins.graders.deterministic_v2 import grade_answer, grade_packet, normalize_text, unwrap_boxed

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"
CASE_ID_RE = re.compile(r"^case_[0-9a-f]{8,24}$")
SESS_RE = re.compile(r"^s[0-9]{3,}$")
TURN_RE = re.compile(r"^s[0-9]{3,}t[0-9]{3,}$")
VALID_ROLES = {"user", "assistant", "system", "tool"}


def _assert_valid_envelope(tc: unittest.TestCase, env: dict) -> None:
    """Validate strict conformance with schemas/case_envelope.schema.json (additionalProperties: false)."""
    tc.assertEqual(env.get("schema_version"), "gmes.envelope.v1")
    tc.assertTrue(set(env) <= {"schema_version", "case_id", "cohort_id", "question", "query_date", "query_date_raw", "turns"})
    tc.assertRegex(env["case_id"], CASE_ID_RE)
    tc.assertTrue(2 <= len(env["cohort_id"]) <= 64)
    tc.assertTrue(len(env["question"]) >= 1 and len(env["query_date"]) >= 10)
    tc.assertTrue(isinstance(env["turns"], list) and len(env["turns"]) >= 1)
    for t in env["turns"]:
        tc.assertTrue(set(t) <= {"turn_id", "session", "date", "date_raw", "role", "text"})
        tc.assertRegex(t["turn_id"], TURN_RE)
        tc.assertRegex(t["session"], SESS_RE)
        tc.assertIn(t["role"], VALID_ROLES)
        tc.assertIsInstance(t["text"], str)


class TestPhase2Plugins(unittest.TestCase):
    def test_locomo_converter_cli_and_schema(self) -> None:
        self.assertEqual(parse_locomo_date("1:56 pm on 8 May, 2023"), "2023-05-08T13:56:00Z")
        self.assertEqual(parse_locomo_date("12:05 am on 1 Jan, 2024"), "2024-01-01T00:05:00Z")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "locomo.jsonl"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main([
                    "convert", "--suite", "locomo",
                    "--source", str(FIXTURES / "locomo_sample.json"),
                    "--cohort", "locomo-smoke-v1", "--out", str(out),
                ])
            self.assertEqual(rc, 0)

            envs = [json.loads(ln) for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(envs), 3)
            for env in envs:
                _assert_valid_envelope(self, env)
                # Numeric ordering: session_1 -> s000, session_2 -> s001, session_10 -> s002
                sess_seq = []
                for t in env["turns"]:
                    if not sess_seq or sess_seq[-1] != t["session"]:
                        sess_seq.append(t["session"])
                self.assertEqual(sess_seq, ["s000", "s001", "s002"])
                self.assertIn("ceramic bowl", env["turns"][1]["text"])

            raw_jsonl = out.read_text(encoding="utf-8")
            self.assertNotIn("D2:1", raw_jsonl)
            self.assertNotIn("adversarial_answer", raw_jsonl)
            self.assertNotIn("Japan", raw_jsonl)

            golds = json.loads(out.with_suffix(".gold.private.json").read_text(encoding="utf-8"))
            abs_golds = [g for g in golds if g["is_abstention"]]
            self.assertEqual(len(abs_golds), 1)
            self.assertEqual(abs_golds[0]["category"], "adversarial")
            self.assertIn("Unknown", abs_golds[0]["reference"])

            # Verify converted LoCoMo cohort executes cleanly through gmes run + read
            rcpt = run_cohort(out, f"{sys.executable} {REPO / 'adapters' / 'bm25_packer_track1b.py'}", root / "run_locomo", track="1B", system_name="bm25-locomo")
            self.assertEqual(validate_receipt_obj(rcpt, "locomo-rcpt"), [])
            self.assertEqual(rcpt["dispositions"]["pending_grade"], 3)

            # Verify multi-lab exclusion works on LoCoMo converter
            excl = root / "ex.txt"
            excl.write_text(f"{golds[0]['source_question_id']}\n", encoding="utf-8")
            m2 = convert_locomo(FIXTURES / "locomo_sample.json", root / "locomo2.jsonl", cohort_id="locomo-smoke-v1", exclude_paths=[excl])
            self.assertEqual(m2["n_assigned"], 2)
            self.assertEqual(m2["exclusions_count"], 1)

    def test_longmemeval_v2_converter_and_deterministic_grader_plugin_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "lmev2.jsonl"
            rc = cli_main([
                "convert", "--suite", "longmemeval-v2",
                "--source", str(FIXTURES / "longmemeval_v2_sample.jsonl"),
                "--cohort", "lmev2-smoke-v1", "--out", str(out),
            ])
            self.assertEqual(rc, 0)

            envs = [json.loads(ln) for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(envs), 3)
            all_roles = set()
            for env in envs:
                _assert_valid_envelope(self, env)
                all_roles.update(t["role"] for t in env["turns"])
            self.assertEqual(all_roles, VALID_ROLES)
            self.assertNotIn("verification", out.read_text(encoding="utf-8"))

            manifest = json.loads(out.with_suffix(".manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["suite_converter"], "longmemeval-v2")
            self.assertGreater(manifest["turn_role_counts"]["tool"], 0)
            self.assertGreater(manifest["turn_role_counts"]["system"], 0)

            # Run two adapters, blind, then grade via gmes grade --grader-plugin
            gold = out.with_suffix(".gold.private.json")
            run_cohort(out, f"{sys.executable} {REPO / 'adapters' / 'bm25_packer_track1b.py'}", root / "r1", track="1B", system_name="sys-a")
            run_cohort(out, f"{sys.executable} {REPO / 'adapters' / 'bm25_packer_track1b.py'} --max-items 1", root / "r2", track="1B", system_name="sys-b")
            read_run(root / "r1", out, root / "rd1", backend="mock")
            read_run(root / "r2", out, root / "rd2", backend="mock")
            blind_dir = root / "blind"
            create_blind_packet([root / "rd1", root / "rd2"], out, gold, blind_dir)

            # Reject path traversal grader_id fail-closed
            with self.assertRaisesRegex(ValueError, "Unsafe grader_id"):
                cli_main(["grade", "--blind", str(blind_dir), "--grader-plugin", str(REPO / "plugins" / "graders" / "deterministic_v2.py"), "--grader-id", "../evil"])

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_g = cli_main([
                    "grade", "--blind", str(blind_dir),
                    "--grader-plugin", str(REPO / "plugins" / "graders" / "deterministic_v2.py"),
                    "--grader-id", "det-v2", "--grader-lab", "AutomatedV2",
                ])
            self.assertEqual(rc_g, 0)
            verdict = json.loads((blind_dir / "verdict_det-v2.json").read_text(encoding="utf-8"))
            self.assertEqual(verdict["grader_kind"], "deterministic_plugin")
            self.assertTrue(verdict["independent_no_trace_exposure"])
            rep = build_report(blind_dir / "graded.json", root / "report")
            self.assertFalse(rep["confirmatory"])
            self.assertEqual(len(rep["systems"]), 2)

    def test_deterministic_grader_all_modes(self) -> None:
        # 1. json_state mode
        state_ref = json.dumps({"mode": "json_state", "expected": {"status": "healthy", "replicas": 3}})
        self.assertTrue(grade_answer('```json\n{"status": "Healthy", "replicas": 3, "extra": true}\n```', state_ref, False))
        self.assertFalse(grade_answer('{"status": "degraded", "replicas": 3}', state_ref, False))
        self.assertFalse(grade_answer('{"status": "healthy"}', state_ref, False))

        # 2. numeric mode (unit, tolerance, shotgun-guess rejection)
        num_ref = json.dumps({"mode": "numeric", "expected": 42.5, "tolerance": 0.1, "unit": "ms"})
        self.assertTrue(grade_answer("Measured latency is 42.52 ms.", num_ref, False))
        self.assertFalse(grade_answer("Measured latency is 42.5 seconds.", num_ref, False))
        self.assertFalse(grade_answer("Could be 10 ms, 42.5 ms, or 99 ms.", num_ref, False))

        # 3. set_match mode
        set_ref = json.dumps({"mode": "set_match", "expected": ["Seattle", "Portland"]})
        self.assertTrue(grade_answer("Portland and Seattle", set_ref, False))
        self.assertFalse(grade_answer("Portland, Seattle, and Austin", set_ref, False))

        # 4. regex and exact + aliases
        self.assertTrue(grade_answer("Ticket #ABC-402 resolved", json.dumps({"mode": "regex", "pattern": r"ABC-\d{3}"}), False))
        self.assertTrue(grade_answer("The bright purple!", json.dumps({"mode": "exact", "expected": "bright purple", "aliases": ["violet"]}), False))
        self.assertTrue(grade_answer("violet", json.dumps({"mode": "exact", "expected": "bright purple", "aliases": ["violet"]}), False))

        # 5. binary abstention symmetry
        self.assertTrue(grade_answer("Unknown", "Unknown (never mentioned)", True))
        self.assertFalse(grade_answer("Tokyo", "Unknown (never mentioned)", True))
        self.assertFalse(grade_answer("Unknown", "Seattle", False))

    def test_beam_streaming_converter_array_jsonl_dir_and_track2_streaming(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Streaming JSON array via gmes convert --suite beam
            out_arr = root / "beam_arr.jsonl"
            rc = cli_main([
                "convert", "--suite", "beam",
                "--source", str(FIXTURES / "beam_sample.json"),
                "--cohort", "beam-arr-v1", "--out", str(out_arr),
            ])
            self.assertEqual(rc, 0)
            envs = [json.loads(ln) for ln in out_arr.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(envs), 2)
            for env in envs:
                _assert_valid_envelope(self, env)

            # 2. Streaming JSONL with >1,000 sessions (verifying unbounded s1000t000 regex & streaming run)
            big_jsonl = root / "beam_1005.jsonl"
            big_rec = {
                "chat_id": "beam_10m_sim",
                "sessions": [
                    {"session_id": f"sess_{i}", "date": "2024-01-01T00:00:00Z", "turns": [{"role": "user", "text": f"Log entry {i} for signal alpha{i}."}]}
                    for i in range(1005)
                ],
                "question_id": "beam_big_q1",
                "question": "What signal appeared in log entry 1004?",
                "answer": "alpha1004",
                "answer_session_ids": ["sess_1004"],
            }
            big_jsonl.write_text(json.dumps(big_rec) + "\n", encoding="utf-8", newline="\n")
            out_big = root / "beam_big_out.jsonl"
            m_big = convert_beam(big_jsonl, out_big, cohort_id="beam-10m-sim-v1")
            self.assertEqual(m_big["max_turns_per_case"], 1005)
            self.assertEqual(m_big["recommended_ingest_batch_size"], 250)
            big_env = json.loads(out_big.read_text(encoding="utf-8").splitlines()[0])
            _assert_valid_envelope(self, big_env)
            self.assertEqual(big_env["turns"][-1]["session"], "s1004")
            self.assertEqual(big_env["turns"][-1]["turn_id"], "s1004t000")

            # Run converted BEAM cohort directly through Track 2 interactive + streaming ingest_batch!
            rcpt_beam = run_cohort(
                out_big, f"{sys.executable} {REPO / 'adapters' / 'mock_active_track2.py'}", root / "run_beam_t2",
                track="2", system_name="beam-t2-stream", ingest_batch_size=250, reader_backend="mock",
            )
            self.assertEqual(validate_receipt_obj(rcpt_beam, "beam-rcpt"), [])
            self.assertEqual(rcpt_beam["dispositions"]["pending_grade"], 1)
            beam_out = json.loads((root / "run_beam_t2" / "outputs.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(beam_out["ingest_batches"], 5)  # ceil(1005 / 250)

            # 3. Directory of single-object JSON files
            dir_src = root / "beam_dir"
            dir_src.mkdir()
            (dir_src / "part_01.json").write_text(json.dumps(json.loads((FIXTURES / "beam_sample.json").read_text(encoding="utf-8"))[0]), encoding="utf-8")
            m_dir = convert_beam(dir_src, root / "beam_dir_out.jsonl", cohort_id="beam-dir-v1", n=2, abs_quota=1)
            self.assertEqual(m_dir["n_assigned"], 2)
            self.assertEqual(m_dir["abs_quota"], 1)

    def test_pr9_qa_regressions_p0_p1_p2(self) -> None:
        from plugins.converters.longmemeval_v2 import _format_turn_text

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # P0-1 & P2-2: on-the-fly --grader-plugin stays diagnostic (all_committed=False), rejects --commits, rejects leading-hyphen grader_id
            out_lme = root / "lme.jsonl"
            convert_longmemeval_v2(FIXTURES / "longmemeval_v2_sample.jsonl", out_lme, cohort_id="p0-check-v1")
            run_cohort(out_lme, f"{sys.executable} {REPO / 'adapters' / 'bm25_packer_track1b.py'}", root / "r1", track="1B", system_name="sa")
            run_cohort(out_lme, f"{sys.executable} {REPO / 'adapters' / 'bm25_packer_track1b.py'} --max-items 1", root / "r2", track="1B", system_name="sb")
            read_run(root / "r1", out_lme, root / "rd1", backend="mock")
            read_run(root / "r2", out_lme, root / "rd2", backend="mock")
            blind_dir = root / "blind"
            create_blind_packet([root / "rd1", root / "rd2"], out_lme, out_lme.with_suffix(".gold.private.json"), blind_dir)
            det_plugin = REPO / "plugins" / "graders" / "deterministic_v2.py"

            with self.assertRaisesRegex(ValueError, "Unsafe grader_id"):
                cli_main(["grade", "--blind", str(blind_dir), "--grader-plugin", str(det_plugin), "--grader-id=--out"])
            with self.assertRaisesRegex(ValueError, "Confirmatory --commits"):
                cli_main(["grade", "--blind", str(blind_dir), "--grader-plugin", str(det_plugin), "--commits", str(root / "c.json")])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["grade", "--blind", str(blind_dir), "--grader-plugin", str(det_plugin), "--grader-id", "det1", "--grader-lab", "AutoLab"])
            self.assertEqual(rc, 0)
            graded = json.loads((blind_dir / "graded.json").read_text(encoding="utf-8"))
            self.assertFalse(graded["all_committed"])

            # P1-1: p95 alphanumeric token ignored, attached 42.5ms accepted, "params" substring rejected
            num_spec = json.dumps({"mode": "numeric", "expected": 42.5, "tolerance": 0.1, "unit": "ms"})
            self.assertTrue(grade_answer("Measured p95 latency is 42.5 ms after caching.", num_spec, False))
            self.assertTrue(grade_answer("Measured p95 latency is 42.5ms.", num_spec, False))
            self.assertFalse(grade_answer("System params: 42.5 seconds", num_spec, False))

            # P1-2: trailing sentence periods stripped cleanly across exact, set_match, json_state while preserving decimals
            self.assertTrue(grade_answer("Beagle.", "Beagle", False))
            self.assertTrue(grade_answer("Cobalt blue.", "Cobalt blue", False))
            self.assertTrue(grade_answer("Portland and Seattle.", json.dumps({"mode": "set_match", "expected": ["Seattle", "Portland"]}), False))
            self.assertTrue(grade_answer('{"status": "healthy."}', json.dumps({"mode": "json_state", "expected": {"status": "healthy"}}), False))

            # P1-3: strict BEAM JSON array stream rejects truncated arrays, trailing commas, missing commas, trailing garbage
            one_rec = json.dumps(json.loads((FIXTURES / "beam_sample.json").read_text(encoding="utf-8"))[0])
            for name, bad_payload in [
                ("trunc.json", "[" + one_rec),
                ("trail_comma.json", "[" + one_rec + ","),
                ("trail_garbage.json", "[" + one_rec + "] GARBAGE"),
                ("no_comma.json", "[" + one_rec + one_rec + "]"),
            ]:
                fp = root / name
                fp.write_text(bad_payload, encoding="utf-8")
                with self.assertRaises(ValueError, msg=f"Should reject {name}"):
                    convert_beam(fp, root / f"out_{name}.jsonl", cohort_id="bad-beam-v1")

            # P1-4: duplicate question_id and invalid abs_quota rejected even when n=None
            dup_loc = root / "dup_locomo.json"
            loc_data = json.loads((FIXTURES / "locomo_sample.json").read_text(encoding="utf-8"))
            dup_loc.write_text(json.dumps([loc_data[0], loc_data[0]]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate question_id"):
                convert_locomo(dup_loc, root / "dloc.jsonl", cohort_id="dup-loc-v1")
            with self.assertRaisesRegex(ValueError, "abs_quota"):
                convert_locomo(FIXTURES / "locomo_sample.json", root / "abs_loc.jsonl", cohort_id="abs-loc-v1", abs_quota=5)
            dup_v2 = root / "dup_v2.jsonl"
            v2_line = (FIXTURES / "longmemeval_v2_sample.jsonl").read_text(encoding="utf-8").splitlines()[0]
            dup_v2.write_text(v2_line + "\n" + v2_line + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate question_id"):
                convert_longmemeval_v2(dup_v2, root / "dv2.jsonl", cohort_id="dup-v2-v1")
            with self.assertRaisesRegex(ValueError, "abs_quota"):
                convert_beam(FIXTURES / "beam_sample.json", root / "bad_babs.jsonl", cohort_id="babs-v1", abs_quota=-1)

            # P1-5: null content falls back to tool_output, and plural tool_calls serialized cleanly
            t1 = _format_turn_text({"role": "tool", "tool_name": "kubectl", "content": None, "tool_output": {"status": "healthy"}})
            self.assertIn("healthy", t1)
            t2 = _format_turn_text({"role": "assistant", "content": None, "tool_calls": [{"name": "kubectl", "arguments": {"cmd": "scale"}}]})
            self.assertIn("kubectl", t2)

            # P2-1: multiple fenced blocks prefer json fence; malformed specs return False cleanly
            multi_fence = "```bash\nkubectl get pods\n```\n```json\n{\"status\": \"healthy\", \"replicas\": 3}\n```"
            self.assertTrue(grade_answer(multi_fence, json.dumps({"mode": "json_state", "expected": {"status": "healthy", "replicas": 3}}), False))
            self.assertFalse(grade_answer("42.5", json.dumps({"mode": "numeric"}), False))
            self.assertFalse(grade_answer('{"x": 1}', json.dumps({"mode": "json_state", "expected": {"x": 1}, "tolerance": -1}), False))
            self.assertFalse(grade_answer("hello", json.dumps({"mode": "regex", "pattern": "[unclosed"}), False))

    def test_deterministic_grader_boxed_unwrapping_all_modes(self) -> None:
        # Direct unwrap_boxed unit checks: simple, nested braces, TeX text macros, multi-boxed, unclosed, unboxed
        self.assertEqual(unwrap_boxed(r"\boxed{42}"), "42")
        self.assertEqual(unwrap_boxed(r"Final answer: $\boxed{\text{foo, bar}}$."), "foo, bar")
        self.assertEqual(unwrap_boxed(r"\boxed{\textbf{\text{Cobalt blue}}}"), "Cobalt blue")
        self.assertEqual(unwrap_boxed(r"\boxed{\boxed{42}}"), "42")
        self.assertEqual(unwrap_boxed(r"Draft \boxed{10}, corrected to \boxed{42}."), "42")
        self.assertEqual(unwrap_boxed(r"\boxed{42.5\,\mathrm{ms}}"), "42.5 ms")
        self.assertEqual(unwrap_boxed(r"Incomplete \boxed{42"), r"Incomplete \boxed{42")
        self.assertEqual(unwrap_boxed(r"Escaped \\boxed{42}"), r"Escaped \\boxed{42}")
        self.assertEqual(unwrap_boxed("Plain unboxed 42"), "Plain unboxed 42")

        # 1. exact mode: simple, nested \text, aliases, and unboxed
        exact_spec = json.dumps({"mode": "exact", "expected": "foo, bar", "aliases": ["baz"]})
        self.assertTrue(grade_answer(r"Therefore \boxed{\text{foo, bar}}.", exact_spec, False))
        self.assertTrue(grade_answer(r"\boxed{Option A}", "Option A", False))
        self.assertTrue(grade_answer("foo, bar", exact_spec, False))
        self.assertFalse(grade_answer(r"\boxed{}", "Option A", False))

        # 2. numeric mode: chain-of-thought reasoning with final boxed numeric & unit, plus shotgun rejection inside box
        num_spec = json.dumps({"mode": "numeric", "expected": 42.5, "tolerance": 0.1, "unit": "ms"})
        self.assertTrue(grade_answer(r"Initially 80 ms, after cache it dropped to \boxed{42.5\text{ ms}}.", num_spec, False))
        self.assertTrue(grade_answer(r"Final latency: $\boxed{42.5\,\mathrm{ms}}$", num_spec, False))
        self.assertTrue(grade_answer(r"\boxed{42}", json.dumps({"mode": "numeric", "expected": 42}), False))
        self.assertFalse(grade_answer(r"\boxed{10 ms, 42.5 ms, or 99 ms}", num_spec, False))
        self.assertFalse(grade_answer(r"\boxed{42.5 seconds}", num_spec, False))

        # 3. set_match mode: nested \text{...} and boxed JSON list
        set_spec = json.dumps({"mode": "set_match", "expected": ["foo", "bar"]})
        self.assertTrue(grade_answer(r"Items are \boxed{\text{foo, bar}}.", set_spec, False))
        self.assertTrue(grade_answer(r"\boxed{\text{bar} \text{ and } \text{foo}}", set_spec, False))
        self.assertTrue(grade_answer(r'\boxed{["bar", "foo"]}', set_spec, False))
        self.assertFalse(grade_answer(r"\boxed{\text{foo, bar, baz}}", set_spec, False))

        # 4. json_state mode: raw nested braces and LaTeX-escaped braces inside \boxed{...}
        state_spec = json.dumps({"mode": "json_state", "expected": {"status": "healthy", "replicas": 3}})
        self.assertTrue(grade_answer(r'Prior {"status":"degraded","replicas":2}. Final: \boxed{{"status": "healthy", "replicas": 3}}', state_spec, False))
        self.assertTrue(grade_answer(r'\boxed{\{"status": "healthy", "replicas": 3\}}', state_spec, False))
        self.assertFalse(grade_answer(r'\boxed{{"status": "degraded", "replicas": 3}}', state_spec, False))

        # 5. regex mode: anchored pattern matches unwrapped boxed answer; wrong boxed answer rejected despite prose mention
        rx_spec = json.dumps({"mode": "regex", "pattern": r"^ABC-\d{3}$"})
        self.assertTrue(grade_answer(r"Resolved ticket: \boxed{ABC-402}", rx_spec, False))
        self.assertFalse(grade_answer(r"Saw ABC-402 earlier, final \boxed{XYZ-999}", json.dumps({"mode": "regex", "pattern": r"ABC-\d{3}"}), False))

        # 6. _abs symmetry with boxed answers
        self.assertTrue(grade_answer(r"Checked all logs. \boxed{Unknown}", "Unknown (never mentioned)", True))
        self.assertTrue(grade_answer(r"\boxed{\text{Unknown}}", "Unknown (never mentioned)", True))
        self.assertFalse(grade_answer(r"I do not know, guessing \boxed{Tokyo}", "Unknown (never mentioned)", True))
        self.assertFalse(grade_answer(r"After review: \boxed{Unknown}", "Beagle", False))
        self.assertTrue(grade_answer(r"Not mentioned in s000, found in s001: \boxed{Beagle}", "Beagle", False))

    def test_phase2_converters_causal_timestamp_invariant(self) -> None:
        """All three Phase 2 converters guarantee query_date >= max(turn.date) and fail closed on causal leaks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Verify default fixtures across all three converters satisfy query_date >= max(turn.date)
            loc_out = root / "loc_fix.jsonl"
            v2_out = root / "v2_fix.jsonl"
            beam_out = root / "beam_fix.jsonl"
            convert_locomo(FIXTURES / "locomo_sample.json", loc_out, cohort_id="causal-loc-v1")
            convert_longmemeval_v2(FIXTURES / "longmemeval_v2_sample.jsonl", v2_out, cohort_id="causal-v2-v1")
            convert_beam(FIXTURES / "beam_sample.json", beam_out, cohort_id="causal-beam-v1")

            for out_path in (loc_out, v2_out, beam_out):
                envs = [json.loads(ln) for ln in out_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                self.assertGreater(len(envs), 0)
                for env in envs:
                    q_dt = parse_utc_datetime(env["query_date"])
                    max_t_dt = max(parse_utc_datetime(t["date"]) for t in env["turns"])
                    self.assertGreaterEqual(q_dt, max_t_dt, msg=f"{out_path.name} {env['case_id']} violated causality")

            # 2. Out-of-order session dates + missing question_date: never emit query_date < max(turn.date) or 1970-01-01
            loc_ooo = json.loads((FIXTURES / "locomo_sample.json").read_text(encoding="utf-8"))
            loc_ooo[0]["conversation"]["session_2_date_time"] = "9:15 am on 20 July, 2023"  # later than session_10 (14 June)
            loc_ooo_path = root / "loc_ooo.json"
            loc_ooo_path.write_text(json.dumps(loc_ooo), encoding="utf-8")
            loc_ooo_out = root / "loc_ooo.jsonl"
            convert_locomo(loc_ooo_path, loc_ooo_out, cohort_id="causal-loc-ooo")
            for env in (json.loads(ln) for ln in loc_ooo_out.read_text(encoding="utf-8").splitlines() if ln.strip()):
                self.assertGreaterEqual(parse_utc_datetime(env["query_date"]), max(parse_utc_datetime(t["date"]) for t in env["turns"]))
                self.assertTrue(env["query_date"].startswith("2023-07-21"))

            v2_nodate = [json.loads(ln) for ln in (FIXTURES / "longmemeval_v2_sample.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
            v2_nodate[0].pop("question_date", None)
            v2_nodate_path = root / "v2_nodate.jsonl"
            v2_nodate_path.write_text("\n".join(json.dumps(r) for r in v2_nodate) + "\n", encoding="utf-8")
            v2_nodate_out = root / "v2_nodate_out.jsonl"
            convert_longmemeval_v2(v2_nodate_path, v2_nodate_out, cohort_id="causal-v2-nodate")
            for env in (json.loads(ln) for ln in v2_nodate_out.read_text(encoding="utf-8").splitlines() if ln.strip()):
                self.assertFalse(env["query_date"].startswith("1970-01-01"))
                self.assertGreaterEqual(parse_utc_datetime(env["query_date"]), max(parse_utc_datetime(t["date"]) for t in env["turns"]))

            beam_ooo = json.loads((FIXTURES / "beam_sample.json").read_text(encoding="utf-8"))
            beam_ooo[0]["chat_history"][0]["date"] = "2024-06-01T12:00:00Z"  # earlier index, later timestamp
            for q in beam_ooo[0]["probing_questions"]:
                q.pop("question_date", None)
            beam_ooo_path = root / "beam_ooo.json"
            beam_ooo_path.write_text(json.dumps(beam_ooo), encoding="utf-8")
            beam_ooo_out = root / "beam_ooo_out.jsonl"
            convert_beam(beam_ooo_path, beam_ooo_out, cohort_id="causal-beam-ooo")
            for env in (json.loads(ln) for ln in beam_ooo_out.read_text(encoding="utf-8").splitlines() if ln.strip()):
                self.assertEqual(env["query_date"], "2024-06-01T12:00:00Z")
                self.assertGreaterEqual(parse_utc_datetime(env["query_date"]), max(parse_utc_datetime(t["date"]) for t in env["turns"]))

            # 3. Same-day date-only question_date aligns cleanly to max(turn.date) on that day
            v2_same_day = [json.loads((FIXTURES / "longmemeval_v2_sample.jsonl").read_text(encoding="utf-8").splitlines()[0])]
            v2_same_day[0]["question_date"] = "2025-02-08"
            v2_sd_path = root / "v2_sd.jsonl"
            v2_sd_path.write_text(json.dumps(v2_same_day[0]) + "\n", encoding="utf-8")
            v2_sd_out = root / "v2_sd_out.jsonl"
            convert_longmemeval_v2(v2_sd_path, v2_sd_out, cohort_id="causal-v2-sd")
            sd_env = json.loads(v2_sd_out.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(sd_env["query_date"], "2025-02-08T15:30:00Z")

            # 4. Explicit causal leak (question_date < max(turn.date)) fails closed across all three converters
            loc_bad = json.loads((FIXTURES / "locomo_sample.json").read_text(encoding="utf-8"))
            loc_bad[0]["qa"][0]["question_date"] = "1:00 pm on 1 May, 2023"
            loc_bad_path = root / "loc_bad.json"
            loc_bad_path.write_text(json.dumps(loc_bad), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "causal timestamp violation"):
                convert_locomo(loc_bad_path, root / "loc_bad.jsonl", cohort_id="causal-loc-bad")

            v2_bad = [json.loads((FIXTURES / "longmemeval_v2_sample.jsonl").read_text(encoding="utf-8").splitlines()[0])]
            v2_bad[0]["question_date"] = "2025-02-05T00:00:00Z"
            v2_bad_path = root / "v2_bad.jsonl"
            v2_bad_path.write_text(json.dumps(v2_bad[0]) + "\n", encoding="utf-8")
            v2_bad_out = root / "v2_bad_out.jsonl"
            with self.assertRaisesRegex(ValueError, "causal timestamp violation"):
                convert_longmemeval_v2(v2_bad_path, v2_bad_out, cohort_id="causal-v2-bad")
            self.assertFalse(v2_bad_out.exists())

            beam_bad = json.loads((FIXTURES / "beam_sample.json").read_text(encoding="utf-8"))
            beam_bad[0]["probing_questions"][0]["question_date"] = "2024-02-01T00:00:00Z"
            beam_bad_path = root / "beam_bad.json"
            beam_bad_path.write_text(json.dumps(beam_bad), encoding="utf-8")
            beam_bad_out = root / "beam_bad_out.jsonl"
            with self.assertRaisesRegex(ValueError, "causal timestamp violation"):
                convert_beam(beam_bad_path, beam_bad_out, cohort_id="causal-beam-bad")
            self.assertFalse(beam_bad_out.exists())

    def test_pr10_qa_regressions_p1_p2(self) -> None:
        import time
        from plugins.graders.deterministic_v2 import _unwrap_tex_commands

        # P1-1: O(N) brace pairing stays fast on repeated unclosed \boxed{ and \text{ tags
        t0 = time.perf_counter()
        self.assertEqual(unwrap_boxed(r"\boxed{" * 4000), r"\boxed{" * 4000)
        self.assertEqual(_unwrap_tex_commands(r"\text{" * 4000), r"\text{" * 4000)
        self.assertEqual(unwrap_boxed(r"\boxed{" + r"\text{x}" * 2000 + "}"), "x" * 2000)
        self.assertLess(time.perf_counter() - t0, 1.0)

        # P1-2: TeX escapes (\_, \&, \#, \ , \quad, \qquad) handled cleanly across exact, json_state, numeric, regex
        self.assertTrue(grade_answer(r"\boxed{\text{billing\_api}}", "billing_api", False))
        self.assertTrue(grade_answer(r"\boxed{\text{R\&D}}", "R&D", False))
        self.assertTrue(grade_answer(r'\boxed{\{"service": "billing\_api"\}}', json.dumps({"mode": "json_state", "expected": {"service": "billing_api"}}), False))
        self.assertTrue(grade_answer(r"\boxed{42.5\quad\mathrm{ms}}", json.dumps({"mode": "numeric", "expected": 42.5, "unit": "ms"}), False))
        self.assertTrue(grade_answer(r"\boxed{42.5\qquad\mathrm{ms}}", json.dumps({"mode": "numeric", "expected": 42.5, "unit": "ms"}), False))
        self.assertTrue(grade_answer(r"\boxed{\#42}", json.dumps({"mode": "regex", "pattern": r"^#42$"}), False))
        self.assertTrue(grade_answer(r"\boxed{42.5\ \mathrm{ms}}", json.dumps({"mode": "regex", "pattern": r"^42\.5 ms$"}), False))

        # P1-3 & P1-A: Prefix/symbol units ($, %) work in numeric mode without backtracking mid-number before k/M suffixes
        self.assertTrue(grade_answer(r"\boxed{\$42.50}", json.dumps({"mode": "numeric", "expected": 42.5, "unit": "$"}), False))
        self.assertTrue(grade_answer(r"\boxed{98.5\%}", json.dumps({"mode": "numeric", "expected": 98.5, "unit": "%"}), False))
        self.assertFalse(grade_answer(r"\boxed{42.50}", json.dumps({"mode": "numeric", "expected": 42.5, "unit": "$"}), False))
        self.assertFalse(grade_answer("$425k", json.dumps({"mode": "numeric", "expected": 42, "unit": "$"}), False))
        self.assertFalse(grade_answer("$425M", json.dumps({"mode": "numeric", "expected": 42, "unit": "$"}), False))
        self.assertFalse(grade_answer("$42.50k", json.dumps({"mode": "numeric", "expected": 42.5, "unit": "$"}), False))
        self.assertFalse(grade_answer(r"\boxed{params 42.5}", json.dumps({"mode": "numeric", "expected": 42.5, "unit": "ms"}), False))

        # P2-1: Truncated unclosed trailing \boxed{ does not silently inherit an earlier discarded box
        self.assertEqual(unwrap_boxed(r"Draft \boxed{42}, wait no, final is \boxed{99"), r"Draft \boxed{42}, wait no, final is \boxed{99")
        self.assertFalse(grade_answer(r"Draft \boxed{42}, wait no, final is \boxed{99", json.dumps({"mode": "numeric", "expected": 42}), False))

        # P2-2: Excluding a corrupt-timestamp LoCoMo row allows clean conversion of remaining rows
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            loc_bad = json.loads((FIXTURES / "locomo_sample.json").read_text(encoding="utf-8"))
            loc_bad[0]["qa"][0]["question_date"] = "1:00 pm on 1 May, 2023"
            loc_bad_path = root / "loc_bad_excl.json"
            loc_bad_path.write_text(json.dumps(loc_bad), encoding="utf-8")
            excl = root / "ex_bad.txt"
            excl.write_text("locomo_conv-01_q0000\n", encoding="utf-8")
            m = convert_locomo(loc_bad_path, root / "loc_ok.jsonl", cohort_id="p22-loc-v1", exclude_paths=[excl])
            self.assertEqual(m["n_assigned"], 2)

        # P2-3: Python 3.10-safe fractional seconds (.5Z, nanoseconds) and +HHMM / -HHMM offsets
        self.assertEqual(parse_utc_datetime("2025-02-08T22:00:00.5Z").strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "2025-02-08T22:00:00.500000Z")
        self.assertEqual(parse_utc_datetime("2025-02-08T22:00:00.123456789Z").strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "2025-02-08T22:00:00.123456Z")
        self.assertEqual(parse_utc_datetime("2025-02-08T22:00:00+0200").strftime("%Y-%m-%dT%H:%M:%SZ"), "2025-02-08T20:00:00Z")
        self.assertEqual(parse_utc_datetime("2025-02-08T22:00:00.5-0530").strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "2025-02-09T03:30:00.500000Z")

    def test_deterministic_grader_preserves_choice_a_and_article_invariance(self) -> None:
        # 1. Bare single-letter A (boxed, unboxed, punctuated) preserved and distinct from B / An / The
        self.assertEqual(normalize_text("A"), "a")
        self.assertEqual(normalize_text("An"), "an")
        self.assertEqual(normalize_text("The"), "the")
        self.assertTrue(grade_answer(r"\boxed{A}", "A", False))
        self.assertTrue(grade_answer(r"\boxed{\text{A}}", "A", False))
        self.assertTrue(grade_answer("A", "A", False))
        self.assertTrue(grade_answer("a", "A", False))
        self.assertTrue(grade_answer("(A)", "A", False))
        self.assertTrue(grade_answer("A.", "A", False))
        self.assertFalse(grade_answer("A", "B", False))
        self.assertFalse(grade_answer("A", "An", False))
        self.assertFalse(grade_answer("A", "The", False))
        self.assertFalse(grade_answer("An", "The", False))

        # 2. Multi-word choice labels do not collapse Option A -> option or A B -> b
        self.assertTrue(grade_answer("Option A", "Option A", False))
        self.assertTrue(grade_answer("The Option A.", "Option A", False))
        self.assertFalse(grade_answer("Option A", "Option B", False))
        self.assertFalse(grade_answer("Option A", "Option", False))
        self.assertTrue(grade_answer("The answer is A", "answer is A", False))
        self.assertFalse(grade_answer("answer is A", "answer is B", False))
        self.assertFalse(grade_answer("Option A is correct", "Option is correct", False))
        self.assertFalse(grade_answer("A B", "B", False))
        self.assertFalse(grade_answer("A and B", "and B", False))
        self.assertTrue(grade_answer("Option A (Paris)", "Option A (Paris)", False))
        self.assertFalse(grade_answer("Option A (Paris)", "Option (Paris)", False))

        # 3. set_match preserves A in lists and delimited strings
        set_ac = json.dumps({"mode": "set_match", "expected": ["A", "C"]})
        self.assertTrue(grade_answer("A, C", set_ac, False))
        self.assertTrue(grade_answer(r"\boxed{A, C}", set_ac, False))
        self.assertTrue(grade_answer("A and C", set_ac, False))
        self.assertTrue(grade_answer('["A", "C"]', set_ac, False))
        self.assertFalse(grade_answer("C", set_ac, False))
        self.assertFalse(grade_answer("A, B, C", set_ac, False))

        # 4. json_state preserves single-letter A string values cleanly
        js_a = json.dumps({"mode": "json_state", "expected": {"choice": "A"}})
        self.assertTrue(grade_answer('{"choice": "A"}', js_a, False))
        self.assertFalse(grade_answer('{"choice": "The"}', js_a, False))
        self.assertFalse(grade_answer('{"choice": ""}', js_a, False))

        # 5. Normal English article invariance (including quotes, parens, smart quotes, newlines)
        self.assertTrue(grade_answer("the cat", "cat", False))
        self.assertTrue(grade_answer("a cat", "the cat", False))
        self.assertTrue(grade_answer("A cat", "cat", False))
        self.assertTrue(grade_answer("A CAT", "cat", False))
        self.assertTrue(grade_answer("An apple", "apple", False))
        self.assertTrue(grade_answer("the Paris agreement", "Paris agreement", False))
        self.assertTrue(grade_answer("a t-shirt", "t-shirt", False))
        self.assertTrue(grade_answer("a can of beans", "can of beans", False))
        self.assertTrue(grade_answer('the "cat"', "cat", False))
        self.assertTrue(grade_answer('the "cat"', '"the cat"', False))
        self.assertTrue(grade_answer("the 'Paris agreement'", "Paris agreement", False))
        self.assertTrue(grade_answer('a "t-shirt"', "t-shirt", False))
        self.assertTrue(grade_answer('a "ceramic bowl"', "ceramic bowl", False))
        self.assertTrue(grade_answer('a "cat"', '"a cat"', False))
        self.assertTrue(grade_answer("the (bright) purple", "bright purple", False))
        self.assertTrue(grade_answer("the \u201ccat\u201d", "cat", False))
        self.assertTrue(grade_answer("the\ncat", "cat", False))
        self.assertFalse(grade_answer("a cat", "the dog", False))

        # 6. Mid-sentence uppercase A preserved (medical/scientific terms & multi-word choices)
        for cand, wrong in [
            ("Vitamin A deficiency", "Vitamin deficiency"),
            ("Type A blood", "Type blood"),
            ("Hepatitis A virus", "Hepatitis virus"),
            ("Option A wins", "Option wins"),
            ("Option A says Paris", "Option says Paris"),
            ("Choice A matches", "Choice matches"),
            ("Plan A failed", "Plan failed"),
        ]:
            self.assertFalse(grade_answer(cand, wrong, False), msg=f"Should not collapse {cand!r} -> {wrong!r}")
            self.assertTrue(grade_answer(cand, cand, False))

        # 7. Chained / repeated articles never collapse into bare A / An / The
        for bad_chain, bare in [
            ("the a", "A"),
            ("an a", "A"),
            ("the the", "The"),
            ("a the", "The"),
            ("the an", "An"),
            ("a an", "An"),
        ]:
            self.assertFalse(grade_answer(bad_chain, bare, False), msg=f"Should reject {bad_chain!r} vs {bare!r}")


if __name__ == "__main__":
    unittest.main()
