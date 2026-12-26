"""Tests for `gmes prepare` dataset bootstrap, real AGY stream-json reader, and OpenRouter reasoning."""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
import sys
import tempfile
import unittest
from unittest.mock import patch

from gmes import sha256_json
from gmes.cohort import export_cohort
from gmes.prepare import prepare_dataset
from gmes.readers import AGY_DENIED_TOOLS, make_reader_profile, read_run
from gmes.runner import run_cohort

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "smoke_dataset.json"


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class TestPrepareAndReaders(unittest.TestCase):
    def test_prepare_atomic_download_cache_reuse_and_checksum_fail_closed(self) -> None:
        payload = b'[{"question_id":"q1","question":"hi"}]'
        want_sha = hashlib.sha256(payload).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "data"
            with patch("gmes.prepare.urlopen", return_value=_FakeResponse(payload)) as mock_dl:
                res1 = prepare_dataset("longmemeval-s", dest, url_override="https://example.invalid/x.json", expected_sha256=want_sha)
                self.assertFalse(res1["cached"])
                self.assertEqual(res1["sha256"], want_sha)
                self.assertEqual(res1["bytes"], len(payload))
                self.assertEqual(mock_dl.call_count, 1)
                self.assertEqual(list(dest.glob("*.tmp")), [])

                # Second call reuses verified cached file without hitting network.
                res2 = prepare_dataset("longmemeval-s", dest, url_override="https://example.invalid/x.json", expected_sha256=want_sha)
                self.assertTrue(res2["cached"])
                self.assertEqual(mock_dl.call_count, 1)

            # Tampered existing file fails closed.
            (dest / "longmemeval_s_cleaned.json").write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError, "failed SHA-256"):
                prepare_dataset("longmemeval-s", dest, expected_sha256=want_sha)

            # Tampered download fails closed and leaves no partial temp or target file.
            dest2 = Path(tmp) / "data2"
            with patch("gmes.prepare.urlopen", return_value=_FakeResponse(b"wrong-bytes")):
                with self.assertRaisesRegex(ValueError, "failed SHA-256"):
                    prepare_dataset("longmemeval-s", dest2, url_override="https://example.invalid/bad.json", expected_sha256=want_sha)
            self.assertFalse((dest2 / "longmemeval_s_cleaned.json").exists())
            self.assertEqual(list(dest2.glob("*.tmp")), [])

            with self.assertRaises(ValueError):
                prepare_dataset("unknown-suite", dest2)

            # P1-1: file:// URL scheme and malformed sha256 rejected BEFORE urlopen
            with patch("gmes.prepare.urlopen") as mock_never:
                with self.assertRaisesRegex(ValueError, "http/https"):
                    prepare_dataset("longmemeval-s", dest2, url_override="file:///etc/passwd", expected_sha256=want_sha)
                with self.assertRaisesRegex(ValueError, "http/https"):
                    prepare_dataset("longmemeval-s", dest2, url_override="https:///etc/passwd", expected_sha256=want_sha)
                with self.assertRaisesRegex(ValueError, "Invalid expected SHA-256"):
                    prepare_dataset("longmemeval-s", dest2, url_override="https://example.invalid/x.json", expected_sha256="not-a-sha")
                self.assertEqual(mock_never.call_count, 0)

    def test_openrouter_reasoning_effort_payload_and_profile_hash(self) -> None:
        p_none = make_reader_profile("openrouter", "google/gemini-helium", provider="google-ai-studio")
        p_low = make_reader_profile("openrouter", "google/gemini-helium", provider="google-ai-studio", reasoning_effort="low")
        self.assertNotEqual(sha256_json(p_none), sha256_json(p_low))
        with self.assertRaises(ValueError):
            make_reader_profile("openrouter", "google/gemini-helium", reasoning_effort="extreme")
        # P1-3: reasoning_effort rejected on backends that do not apply it
        for bad_backend in ("mock", "ollama", "agy"):
            with self.assertRaisesRegex(ValueError, "only supported for openrouter/openai_compat"):
                make_reader_profile(bad_backend, "m", reasoning_effort="low")
        # P2-2: non-http/https OPENAI_COMPAT_BASE_URL rejected
        with tempfile.TemporaryDirectory() as tmp_compat:
            with patch.dict(os.environ, {"OPENAI_COMPAT_BASE_URL": "file:///etc/passwd"}):
                with self.assertRaisesRegex(ValueError, "http/https"):
                    read_run(Path(tmp_compat), Path(tmp_compat), Path(tmp_compat), backend="openai_compat", model="m")

        captured_bodies: list[dict] = []

        def _fake_open(req, timeout=120):
            captured_bodies.append(json.loads(req.data.decode("utf-8")))
            resp = {
                "model": "google/gemini-helium",
                "choices": [{"message": {"content": "Bright purple"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 5, "cost": 0.001},
            }
            return _FakeResponse(json.dumps(resp).encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "c.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="or-v1", n=2)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, root / "run", track="1B", system_name="OrSys")
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch("gmes.readers.urlopen", side_effect=_fake_open):
                rcpt = read_run(
                    root / "run",
                    cohort,
                    root / "rd",
                    backend="openrouter",
                    model="google/gemini-helium",
                    provider="google-ai-studio",
                    reasoning_effort="low",
                )
            self.assertEqual(rcpt["dispositions"]["pending_grade"], 2)
            self.assertEqual(captured_bodies[0]["reasoning"], {"effort": "low", "exclude": True})
            self.assertEqual(captured_bodies[0]["provider"], {"only": ["google-ai-studio"], "allow_fallbacks": False})
            saved_profile = json.loads((root / "rd" / "reader_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_profile["reasoning_effort"], "low")

    def test_agy_headless_stream_json_tool_audit_and_timeout(self) -> None:
        def _agy_events(*, model: str = "gemini-helium-low", step_type: str = "checkpoint", tool_name: str | None = None) -> str:
            step = {"step_type": step_type, "state": "DONE"}
            if tool_name:
                step["tool_name"] = tool_name
            events = [
                {"event": "init", "init": {"model": model}},
                {"event": "step_update", "step_update": step},
                {"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE"}},
                {"event": "result", "result": {"status": "SUCCESS", "num_turns": 1, "response": "Purple", "usage": {"prompt_tokens": 42, "completion_tokens": 3}}},
            ]
            return "\n".join(json.dumps(e) for e in events) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cohort = root / "c.jsonl"
            export_cohort(FIXTURE, cohort, cohort_id="agy-v1", n=2)
            cmd = f'"{sys.executable}" "{REPO / "adapters" / "bm25_packer_track1b.py"}"'
            run_cohort(cohort, cmd, root / "run", track="1B", system_name="AgySys")

            fake_agy = root / "fake_agy"
            fake_agy.write_text("", encoding="utf-8")

            # 1. Valid stream-json run verifies exact CLI flags, denied tools, scrubbed env, and JSON input.
            ok_proc = CompletedProcess([], 0, _agy_events(), "")
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy), "OPENROUTER_API_KEY": "secret"}), patch("gmes.readers.subprocess.run", return_value=ok_proc) as mock_run:
                rcpt = read_run(root / "run", cohort, root / "rd_ok", backend="agy", model="gemini-helium-low")
            self.assertEqual(rcpt["dispositions"]["pending_grade"], 2)
            call_args = mock_run.call_args.args[0]
            self.assertIn("--disable-slash-commands", call_args)
            self.assertIn("--input-format", call_args)
            self.assertIn("stream-json", call_args)
            settings_idx = call_args.index("--settings") + 1
            self.assertEqual(json.loads(call_args[settings_idx])["permissions"]["deny"], AGY_DENIED_TOOLS)
            self.assertNotIn("OPENROUTER_API_KEY", mock_run.call_args.kwargs["env"])
            sent_msg = json.loads(mock_run.call_args.kwargs["input"])
            self.assertEqual(sent_msg["event"], "user")
            saved_profile = json.loads((root / "rd_ok" / "reader_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_profile["permission_denials"], AGY_DENIED_TOOLS)

            # 2. Tool violation step maps strictly to disposition="tool_violation".
            tool_proc = CompletedProcess([], 0, _agy_events(step_type="tool", tool_name="read_file"), "")
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy)}), patch("gmes.readers.subprocess.run", return_value=tool_proc):
                rcpt_tv = read_run(root / "run", cohort, root / "rd_tv", backend="agy", model="gemini-helium-low")
            self.assertEqual(rcpt_tv["dispositions"]["tool_violation"], 2)

            # 3. Wrong model in init event fails closed as transport_error.
            wrong_proc = CompletedProcess([], 0, _agy_events(model="other-model"), "")
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy)}), patch("gmes.readers.subprocess.run", return_value=wrong_proc):
                rcpt_wm = read_run(root / "run", cohort, root / "rd_wm", backend="agy", model="gemini-helium-low")
            self.assertEqual(rcpt_wm["dispositions"]["transport_error"], 2)

            # 4. Timeout without result event maps cleanly to disposition="timeout".
            to_exc = TimeoutExpired(cmd=["agy"], timeout=180, output=b'{"event":"init","init":{"model":"gemini-helium-low"}}\n{"event":"step_update","trunc')
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy)}), patch("gmes.readers.subprocess.run", side_effect=to_exc):
                rcpt_to = read_run(root / "run", cohort, root / "rd_to", backend="agy", model="gemini-helium-low")
            self.assertEqual(rcpt_to["dispositions"]["timeout"], 2)

            # 5. P1-2: Timeout AFTER complete result + truncated trailing line recovers cleanly.
            to_rec = TimeoutExpired(cmd=["agy"], timeout=180, output=(_agy_events() + '{"event":"partial').encode("utf-8"))
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy)}), patch("gmes.readers.subprocess.run", side_effect=to_rec):
                rcpt_rec = read_run(root / "run", cohort, root / "rd_rec", backend="agy", model="gemini-helium-low")
            self.assertEqual(rcpt_rec["dispositions"]["pending_grade"], 2)

            # 6. P1-2: Non-string result.response rejected as transport_error (never coerced via str()).
            bad_resp_events = "\n".join(
                json.dumps(e)
                for e in [
                    {"event": "init", "init": {"model": "gemini-helium-low"}},
                    {"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE"}},
                    {"event": "result", "result": {"status": "SUCCESS", "num_turns": 1, "response": {"unexpected": 1}}},
                ]
            ) + "\n"
            with patch.dict(os.environ, {"AGY_BIN": str(fake_agy)}), patch("gmes.readers.subprocess.run", return_value=CompletedProcess([], 0, bad_resp_events, "")):
                rcpt_br = read_run(root / "run", cohort, root / "rd_br", backend="agy", model="gemini-helium-low")
            self.assertEqual(rcpt_br["dispositions"]["transport_error"], 2)

            # 7. P2-1: Cross-OS LF determinism (zero CRLF bytes written by cohort/read outputs).
            self.assertNotIn(b"\r\n", cohort.read_bytes())
            self.assertNotIn(b"\r\n", (root / "rd_ok" / "receipt.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
