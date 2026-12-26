"""Tests for Milestone 2 PR A: streaming batched ingest and Track 2 interactive read-only tool loop."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import patch

from gmes.blinding import commit_verdict, create_blind_packet, reconcile_and_unblind
from gmes.cohort import export_cohort
from gmes.runner import run_adapter_case, run_cohort
from gmes.stats import build_report
from gmes.validate import validate_receipt_obj

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "smoke_dataset.json"
TRACK2_ADAPTER = f"{sys.executable} {REPO / 'adapters' / 'mock_active_track2.py'}"
TRACK1A_ADAPTER = f"{sys.executable} {REPO / 'adapters' / 'bm25_track1a.py'}"


def _http_json(obj: dict) -> io.BytesIO:
    return io.BytesIO(json.dumps(obj).encode("utf-8"))


class TestStreamingAndTrack2Loop(unittest.TestCase):
    def test_streaming_batched_ingest_causal_isolation_and_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "cohort.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="stream-v1", n=3, abs_quota=1)
            log_path = root / "stage1_seen.jsonl"
            spy = root / "spy_stream_adapter.py"
            spy.write_text(
                "\n".join([
                    "import json, sys",
                    "from pathlib import Path",
                    "sys.stdin.reconfigure(encoding='utf-8')",
                    "sys.stdout.reconfigure(encoding='utf-8')",
                    f"log = Path({str(log_path)!r})",
                    "turns = []",
                    "batches = 0",
                    "for raw in sys.stdin:",
                    "    if not raw.strip(): continue",
                    "    m = json.loads(raw)",
                    "    op = m.get('op')",
                    "    if op == 'ingest_batch':",
                    "        with log.open('a', encoding='utf-8') as f: f.write(json.dumps(m) + '\\n')",
                    "        turns.extend(m['turns'])",
                    "        batches += 1",
                    "        print(json.dumps({'ok': True, 'ingest_ms': 1.5, 'ingest_llm_tokens': 10, 'ingest_embedding_calls': 2, 'ingest_usd': 0.001}), flush=True)",
                    "    elif op == 'ingest_done':",
                    "        with log.open('a', encoding='utf-8') as f: f.write(json.dumps(m) + '\\n')",
                    "        assert m['total_batches'] == batches and m['total_turns'] == len(turns)",
                    "        print(json.dumps({'ok': True, 'version': 'spy-stream-1.0', 'ingest_ms': 2.0, 'ingest_llm_tokens': 5, 'ingest_embedding_calls': 1, 'ingest_usd': 0.0005}), flush=True)",
                    "    elif op == 'query':",
                    "        print(json.dumps({'ok': True, 'items': [{'text': turns[0]['text'], 'session': turns[0]['session'], 'date': turns[0]['date'], 'kind': turns[0]['role']}], 'search_ms': 0.5, 'search_llm_tokens': 0, 'search_usd': 0.0}), flush=True)",
                    "    elif op == 'close':",
                    "        break",
                ]) + "\n",
                encoding="utf-8",
            )

            rcpt = run_cohort(
                cohort, f"{sys.executable} {spy}", root / "run_stream",
                track="1B", system_name="spy-stream", ingest_batch_size=1,
            )
            self.assertEqual(rcpt["dispositions"]["pending_grade"], 3)
            self.assertEqual(validate_receipt_obj(rcpt, "stream-receipt"), [])

            # Verify zero Stage 1 causal leakage in every ingest_batch and ingest_done message
            seen_msgs = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertGreaterEqual(len(seen_msgs), 6)
            for msg in seen_msgs:
                for forbidden in ("question", "query_date", "query_date_raw", "case_id"):
                    self.assertNotIn(forbidden, msg)

            # Verify summed batch + done telemetry and schema-valid outputs.jsonl
            outputs = [json.loads(ln) for ln in (root / "run_stream" / "outputs.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
            envs = [json.loads(ln) for ln in cohort.read_text(encoding="utf-8").splitlines() if ln.strip()]
            for env, out in zip(envs, outputs):
                n_b = len(env["turns"])
                self.assertEqual(out["ingest_batches"], n_b)
                self.assertEqual(out["ingest_llm_tokens"], n_b * 10 + 5)
                self.assertEqual(out["ingest_embedding_calls"], n_b * 2 + 1)
                self.assertAlmostEqual(out["ingest_ms"], n_b * 1.5 + 2.0, places=3)
                self.assertAlmostEqual(out["ingest_usd"], n_b * 0.001 + 0.0005, places=6)

            # Verify backwards compatibility for single-shot-only Track 1A adapter (ingest_batch_size=0)
            rcpt_1a = run_cohort(cohort, TRACK1A_ADAPTER, root / "run_1a", track="1A", system_name="bm25-1a")
            self.assertEqual(rcpt_1a["dispositions"]["pending_grade"], 3)

    def test_track2_interactive_mock_e2e_blind_grade_stats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "cohort.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="t2-live-v1", n=8, abs_quota=2)
            gold = cohort.with_suffix(".gold.private.json")

            # Passing --reader-backend on non-Track-2 must fail closed
            with self.assertRaisesRegex(ValueError, "Track 2"):
                run_cohort(cohort, TRACK1A_ADAPTER, root / "bad_1a", track="1A", reader_backend="mock")

            r_a = run_cohort(
                cohort, TRACK2_ADAPTER, root / "t2_a", track="2", system_name="active-stream",
                ingest_batch_size=2, max_turns=4, max_tool_calls=6, max_active_bytes=24000,
                reader_backend="mock", reader_model="mock-grounded-v1",
            )
            r_b = run_cohort(
                cohort, TRACK2_ADAPTER, root / "t2_b", track="2", system_name="active-single",
                ingest_batch_size=0, max_turns=4, max_tool_calls=6, max_active_bytes=24000,
                reader_backend="mock", reader_model="mock-grounded-v1",
            )
            self.assertEqual(validate_receipt_obj(r_a, "t2-a"), [])
            self.assertEqual(validate_receipt_obj(r_b, "t2-b"), [])
            self.assertEqual(r_a["dispositions"]["pending_grade"], 8)
            self.assertGreater(r_a["budget"]["mean_tool_calls"], 0)
            self.assertGreaterEqual(r_a["budget"]["mean_reader_turns"], 2.0)
            self.assertEqual(r_a["reader_profile_sha256"], r_b["reader_profile_sha256"])

            # Verify Track 2 interactive outputs plug directly into blind -> commit -> grade -> stats
            outs_a = [json.loads(ln) for ln in (root / "t2_a" / "outputs.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertTrue(any(any(t["tool"] == "timeline" for t in o.get("tool_trace", [])) for o in outs_a))
            self.assertTrue(all("tool_llm_tokens" in t and "tool_usd" in t for o in outs_a for t in o.get("tool_trace", [])))

            blind_dir = root / "blind"
            info = create_blind_packet([root / "t2_a", root / "t2_b"], cohort, gold, blind_dir)
            pkt = json.loads((blind_dir / "blind_packet.json").read_text(encoding="utf-8"))
            for lab, gid in (("LabA", "g1"), ("LabB", "g2")):
                v = {
                    "schema_version": "gmes.verdict.v1", "packet_sha256": info["packet_sha256"],
                    "grader_id": gid, "grader_lab": lab, "grader_kind": "human",
                    "independent_no_trace_exposure": True,
                    "verdicts": [{"item_id": it["item_id"], "scores": {l: True for l in pkt["labels"]}} for it in pkt["items"]],
                }
                vp = root / f"v_{gid}.json"
                vp.write_text(json.dumps(v) + "\n", encoding="utf-8", newline="\n")
                commit_verdict(vp, blind_dir / f"c_{gid}.json")
            reconcile_and_unblind(blind_dir, [root / "v_g1.json", root / "v_g2.json"], commit_paths=[blind_dir / "c_g1.json", blind_dir / "c_g2.json"])
            rep = build_report(blind_dir / "graded.json", root / "report")
            self.assertEqual(rep["track"], "2")
            self.assertEqual(len(rep["systems"]), 2)

            # Different max_turns produces a different reader_profile_sha256 and cannot be blinded together
            r_c = run_cohort(
                cohort, TRACK2_ADAPTER, root / "t2_c", track="2", system_name="active-diff-turns",
                max_turns=3, max_tool_calls=6, max_active_bytes=24000, reader_backend="mock",
            )
            self.assertNotEqual(r_a["reader_profile_sha256"], r_c["reader_profile_sha256"])
            with self.assertRaisesRegex(ValueError, "reader profile"):
                create_blind_packet([root / "t2_a", root / "t2_c"], cohort, gold, root / "blind_bad")

    def test_track2_interactive_openrouter_and_native_tool_sterility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "cohort.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="t2-or-v1", n=1, abs_quota=0)

            # 1. Clean 2-turn interactive OpenRouter run
            turns_resp = [
                {
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"action": "tool_call", "calls": [{"tool": "search", "arguments": {"query": "bicycle", "limit": 3}}]})}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0005},
                },
                {
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"action": "answer", "answer": "Bright purple"})}}],
                    "usage": {"prompt_tokens": 150, "completion_tokens": 12, "cost": 0.0007},
                },
            ]
            idx = {"i": 0}

            def _fake_ok(req, timeout=120):
                body = json.loads(req.data.decode("utf-8"))
                self.assertNotIn("tools", body)
                r = turns_resp[idx["i"]]
                idx["i"] += 1
                return _http_json(r)

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_ok):
                rcpt = run_cohort(
                    cohort, TRACK2_ADAPTER, root / "or_ok", track="2", system_name="t2-or",
                    reader_backend="openrouter", reader_model="google/gemini-helium", reader_reasoning_effort="low",
                )
            self.assertEqual(rcpt["dispositions"]["pending_grade"], 1)
            self.assertEqual(rcpt["cost"]["reader_prompt_tokens"], 250)
            self.assertEqual(rcpt["cost"]["reader_output_tokens"], 32)
            self.assertAlmostEqual(rcpt["cost"]["read_usd"], 0.0012, places=6)
            ans = json.loads((root / "or_ok" / "answers.json").read_text(encoding="utf-8"))
            self.assertEqual(ans[0]["answer"], "Bright purple")

            # 2. Native tool_calls returned by provider triggers immediate tool_violation
            def _fake_native_tool(req, timeout=120):
                return _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "tool_calls", "message": {"content": "", "tool_calls": [{"id": "1", "function": {"name": "web_search"}}]}}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 10, "cost": 0.0002},
                })

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_native_tool):
                rcpt_nt = run_cohort(
                    cohort, TRACK2_ADAPTER, root / "or_nt", track="2", system_name="t2-or-nt",
                    reader_backend="openrouter", reader_model="google/gemini-helium",
                )
            self.assertEqual(rcpt_nt["dispositions"]["tool_violation"], 1)
            ans_nt = json.loads((root / "or_nt" / "answers.json").read_text(encoding="utf-8"))
            self.assertIsNone(ans_nt[0]["answer"])

            # 3. finish_reason == "length" maps cleanly to truncated_max_tokens
            def _fake_len(req, timeout=120):
                return _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "length", "message": {"content": '{"action":"answer","answer":"trunc'}}],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 1024, "cost": 0.001},
                })

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_len):
                rcpt_ln = run_cohort(
                    cohort, TRACK2_ADAPTER, root / "or_ln", track="2", system_name="t2-or-ln",
                    reader_backend="openrouter", reader_model="google/gemini-helium",
                )
            self.assertEqual(rcpt_ln["dispositions"]["truncated_max_tokens"], 1)

    def test_track2_adversarial_violations_and_agy_sterility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "cohort.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="t2-adv-v1", n=1, abs_quota=0)
            env = json.loads(cohort.read_text(encoding="utf-8").splitlines()[0])

            # 1. Unauthorized tool call ("bash") -> tool_violation
            def _fake_bash(req, timeout=120):
                return _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"action":"tool_call","tool":"bash","arguments":{"cmd":"id"}}'}}],
                })

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_bash):
                r1 = run_cohort(cohort, TRACK2_ADAPTER, root / "adv_bash", track="2", reader_backend="openrouter", reader_model="google/gemini-helium")
            self.assertEqual(r1["dispositions"]["tool_violation"], 1)

            # 2. Exceeding max_tool_calls=1 -> tool_violation
            def _fake_two_calls(req, timeout=120):
                return _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"action": "tool_call", "calls": [{"tool": "search", "arguments": {"query": "a"}}, {"tool": "timeline", "arguments": {}}]})}}],
                })

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_two_calls):
                r2 = run_cohort(cohort, TRACK2_ADAPTER, root / "adv_calls", track="2", max_tool_calls=1, reader_backend="openrouter", reader_model="google/gemini-helium")
            self.assertEqual(r2["dispositions"]["tool_violation"], 1)

            # 3. Requesting tool_call on final turn (max_turns=1) -> tool_violation
            def _fake_one_call(req, timeout=120):
                return _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"action":"tool_call","tool":"search","arguments":{"query":"a"}}'}}],
                })

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_one_call):
                r3 = run_cohort(cohort, TRACK2_ADAPTER, root / "adv_final", track="2", max_turns=1, reader_backend="openrouter", reader_model="google/gemini-helium")
            self.assertEqual(r3["dispositions"]["tool_violation"], 1)

            # 4. Adapter declaring read_only=False -> tool_violation
            bad_rw = root / "rw_adapter.py"
            bad_rw.write_text(
                "import json, sys\n"
                "for ln in sys.stdin:\n"
                "    m = json.loads(ln)\n"
                "    if m['op'] == 'ingest': print(json.dumps({'ok': True, 'version': 'rw-1'}), flush=True)\n"
                "    elif m['op'] == 'list_tools': print(json.dumps({'ok': True, 'tools': [{'name': 'mutate', 'read_only': False}]}), flush=True)\n"
                "    elif m['op'] == 'close': break\n",
                encoding="utf-8",
            )
            rec_rw = run_adapter_case([sys.executable, str(bad_rw)], env, track="2")
            self.assertEqual(rec_rw["status"], "tool_violation")

            # 5. Track 2 cumulative raw bytes overflow -> budget_violation
            r_bgt = run_cohort(
                cohort, TRACK2_ADAPTER, root / "adv_bgt", track="2",
                max_active_bytes=40, reader_backend="mock",
            )
            self.assertEqual(r_bgt["dispositions"]["budget_violation"], 1)

            # 6. AGY native tool step during Track 2 interactive loop -> tool_violation
            fake_agy = root / "fake_agy.cmd"
            fake_agy.write_text("@echo off\n", encoding="utf-8")
            bad_agy_out = "\n".join(json.dumps(e) for e in [
                {"event": "init", "init": {"model": "gemini-helium-low"}},
                {"event": "step_update", "step_update": {"step_type": "tool_call", "tool_name": "run_command"}},
                {"event": "result", "result": {"status": "SUCCESS", "num_turns": 1, "response": '{"action":"answer","answer":"x"}'}},
            ]) + "\n"
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy)}), patch("gmes.readers.subprocess.run", return_value=CompletedProcess([], 0, bad_agy_out, "")):
                r_agy = run_cohort(cohort, TRACK2_ADAPTER, root / "adv_agy", track="2", reader_backend="agy", reader_model="gemini-helium-low")
            self.assertEqual(r_agy["dispositions"]["tool_violation"], 1)

            # 7. Reader timeout during Track 2 interactive loop maps cleanly to disposition="timeout"
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=TimeoutError("read timed out")):
                r_to = run_cohort(cohort, TRACK2_ADAPTER, root / "adv_to", track="2", reader_backend="openrouter", reader_model="google/gemini-helium")
            self.assertEqual(r_to["dispositions"]["timeout"], 1)

            # 8. inspect_session tool executes cleanly under interactive reader control
            inspect_resps = [
                _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"action":"tool_call","calls":[{"tool":"inspect_session","arguments":{"session":"s000","limit":2}}]}'}}],
                }),
                _http_json({
                    "model": "google/gemini-helium",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"action":"answer","answer":"Observed session s000"}'}}],
                }),
            ]
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=inspect_resps):
                r_ins = run_cohort(cohort, TRACK2_ADAPTER, root / "adv_ins", track="2", reader_backend="openrouter", reader_model="google/gemini-helium")
            self.assertEqual(r_ins["dispositions"]["pending_grade"], 1)
            ins_out = json.loads((root / "adv_ins" / "outputs.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(ins_out["tool_trace"][0]["tool"], "inspect_session")


if __name__ == "__main__":
    unittest.main()
