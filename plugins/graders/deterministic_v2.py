#!/usr/bin/env python3
"""Blind-safe deterministic exact-match and state-verification grader plugin for GMES v1.0 / LongMemEval-V2."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from gmes import sha256_bytes, write_json
from gmes.readers import is_abstention_text

_A_FOLLOW_SKIP = (
    r"(?i:(?:a|an|the|and|or|is|was|are|were|been|has|have|had|would|should|"
    r"could|did|does|of|in|on|at|to|for|with|by|from|as|than|then|vs|versus)\b|[a-z](?![\w\-]))"
)
_A_ARTICLE_RE = re.compile(
    rf"(?<![\w\-/])([Aa])(?=[^\S\r\n]+[\"'`\u201c\u2018]*(?!{_A_FOLLOW_SKIP})[^\W_])"
)
_AN_THE_RE = re.compile(r"(?<![\w\-])(?:an|the)(?=\s+(?!(?:a|an|the)\b)[^\W_])")
_NON_DEC_DOT_RE = re.compile(r"(?<!\d)\.(?!\d)")
_PUNCT_RE = re.compile(r"[^\w\s.\-]", re.UNICODE)
_WS_RE = re.compile(r"\s+")
_NUM_BASE = r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
_FENCE_RE = re.compile(r"```([A-Za-z0-9_-]*)\s*(.*?)\s*```", re.S)
_BOXED_RE = re.compile(r"\\boxed\s*\{")
_TEX_WRAPPER_RE = re.compile(r"\\(?:text|mathrm|mathbf|textbf|texttt|textit|operatorname)\s*\{")
_TEX_SPACE_RE = re.compile(r"(?:^|(?<=[^\\]))((?:\\\\)*)(?:\\[,;: ]|\\q?quad(?![A-Za-z]))")
_TEX_THIN_NEG_RE = re.compile(r"(?:^|(?<=[^\\]))((?:\\\\)*)\\!")
_TEX_ESC_RE = re.compile(r"(?:^|(?<=[^\\]))((?:\\\\)*)\\([{}%$_&#])")


def _is_escaped(text: str, idx: int) -> bool:
    bs = 0
    j = idx - 1
    while j >= 0 and text[j] == "\\":
        bs += 1
        j -= 1
    return (bs % 2) == 1


def _build_brace_map(text: str) -> dict[int, int]:
    """Map every unescaped '{' index to its matching unescaped '}' index in a single O(N) pass."""
    pairs: dict[int, int] = {}
    stack: list[int] = []
    bs = 0
    for idx, ch in enumerate(text):
        if ch == "\\":
            bs += 1
            continue
        escaped = (bs % 2) == 1
        bs = 0
        if not escaped:
            if ch == "{":
                stack.append(idx)
            elif ch == "}" and stack:
                pairs[stack.pop()] = idx
    return pairs


def _extract_last_boxed(text: str) -> str | None:
    pairs = _build_brace_map(text)
    last: str | None = None
    pos = 0
    while pos < len(text):
        m = _BOXED_RE.search(text, pos)
        if m is None:
            break
        if _is_escaped(text, m.start()):
            pos = m.start() + 1
            continue
        close_idx = pairs.get(m.end() - 1)
        if close_idx is None:
            last = None
            pos = m.end()
            continue
        last = text[m.end() : close_idx]
        pos = close_idx + 1
    return last


def _unwrap_tex_commands(expr: str) -> str:
    cur = _TEX_SPACE_RE.sub(r"\1 ", expr)
    cur = _TEX_THIN_NEG_RE.sub(r"\1", cur)
    for _ in range(16):
        pairs = _build_brace_map(cur)
        out: list[str] = []
        pos = 0
        changed = False
        while pos < len(cur):
            m = _TEX_WRAPPER_RE.search(cur, pos)
            if m is None:
                out.append(cur[pos:])
                break
            if _is_escaped(cur, m.start()):
                out.append(cur[pos : m.start() + 1])
                pos = m.start() + 1
                continue
            close_idx = pairs.get(m.end() - 1)
            if close_idx is None:
                out.append(cur[pos : m.end()])
                pos = m.end()
                continue
            out.append(cur[pos : m.start()])
            out.append(cur[m.end() : close_idx])
            pos = close_idx + 1
            changed = True
        cur = "".join(out)
        if not changed:
            break
    cur = _TEX_SPACE_RE.sub(r"\1 ", cur)
    cur = _TEX_THIN_NEG_RE.sub(r"\1", cur)
    cur = _TEX_ESC_RE.sub(r"\1\2", cur)
    return cur.strip()


def unwrap_boxed(text: str) -> str:
    """Extract the last brace-balanced \\boxed{...} payload and unwrap nested TeX text macros."""
    raw = text or ""
    boxed = _extract_last_boxed(raw)
    if boxed is None:
        return raw
    cur = boxed.strip()
    for _ in range(8):
        m = _BOXED_RE.match(cur)
        if m is None:
            break
        pairs = _build_brace_map(cur)
        close_idx = pairs.get(m.end() - 1)
        if close_idx is None or close_idx + 1 != len(cur):
            break
        cur = cur[m.end() : close_idx].strip()
    return _unwrap_tex_commands(cur)


def _strip_a_article(match: re.Match[str]) -> str:
    if match.group(1) == "A":
        j = match.start() - 1
        while j >= 0 and match.string[j].isspace():
            j -= 1
        if j >= 0 and match.string[j].islower():
            return match.group(0)
    return " "


def normalize_text(text: str) -> str:
    s = _A_ARTICLE_RE.sub(_strip_a_article, (text or "").strip())
    s = _PUNCT_RE.sub(" ", s.casefold())
    s = _NON_DEC_DOT_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip()
    s = _AN_THE_RE.sub(" ", s)
    return _WS_RE.sub(" ", s).strip()


def _extract_json_value(text: str) -> Any:
    raw = (text or "").strip()
    fences = list(_FENCE_RE.finditer(raw))
    candidates = [m.group(2).strip() for m in fences if m.group(1).lower() == "json"]
    candidates += [m.group(2).strip() for m in fences if m.group(1).lower() != "json"]
    candidates.append(raw)
    decoder = json.JSONDecoder()
    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            pass
        for idx, ch in enumerate(cand):
            if ch in "{[":
                try:
                    val, _ = decoder.raw_decode(cand, idx)
                    return val
                except json.JSONDecodeError:
                    continue
    return None


def _state_matches(actual: Any, expected: Any, *, tolerance: float = 1e-6) -> bool:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        for k, v in expected.items():
            if k not in actual or not _state_matches(actual[k], v, tolerance=tolerance):
                return False
        return True
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False
        return all(_state_matches(a, e, tolerance=tolerance) for a, e in zip(actual, expected))
    if isinstance(expected, bool):
        return type(actual) is bool and actual is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return False
        return math.isclose(float(actual), float(expected), rel_tol=0.0, abs_tol=tolerance)
    if isinstance(expected, str):
        return isinstance(actual, str) and normalize_text(actual) == normalize_text(expected)
    return actual == expected


def _parse_reference_spec(reference: str, override: dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(override, dict) and override.get("mode"):
        return override
    text = (reference or "").strip()
    if text.startswith("{") or text.startswith("["):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and obj.get("mode") in ("exact", "numeric", "json_state", "set_match", "regex"):
                return obj
            if isinstance(obj, (dict, list)):
                return {"mode": "json_state", "expected": obj}
        except json.JSONDecodeError:
            pass
    return {"mode": "exact", "expected": text}


def grade_answer(answer: Any, reference: str, is_abstention: bool, rule_override: dict[str, Any] | None = None) -> bool:
    """Deterministically verify one blinded candidate answer against reference/state spec."""
    if not isinstance(answer, str) or not answer.strip():
        return False
    candidate = unwrap_boxed(answer)
    if not candidate.strip():
        return False
    if is_abstention:
        return is_abstention_text(candidate)
    if is_abstention_text(candidate):
        return False

    spec = _parse_reference_spec(reference, rule_override)
    mode = str(spec.get("mode") or "exact")

    if mode == "json_state":
        try:
            tol = float(spec.get("tolerance", 1e-6))
        except (TypeError, ValueError):
            return False
        if not math.isfinite(tol) or tol < 0:
            return False
        parsed = _extract_json_value(candidate)
        if parsed is None:
            return False
        return _state_matches(parsed, spec.get("expected"), tolerance=tol)

    if mode == "numeric":
        if "expected" not in spec or isinstance(spec["expected"], bool):
            return False
        try:
            expected = float(spec["expected"])
            tol = float(spec.get("tolerance", 1e-6))
        except (TypeError, ValueError):
            return False
        if not (math.isfinite(expected) and math.isfinite(tol) and tol >= 0):
            return False
        unit = str(spec.get("unit") or "").strip()
        if unit:
            right_b = r"(?![A-Za-z0-9_])" if (unit[-1].isalnum() or unit[-1] == "_") else r"(?:(?=\d)|(?![A-Za-z0-9_]))"
            unit_re = re.compile(rf"(?:(?<=\d)|(?<![A-Za-z0-9_])){re.escape(unit)}{right_b}", re.I)
            if not unit_re.search(candidate):
                return False
            num_pat = re.compile(rf"{_NUM_BASE}(?=(?:\s*{re.escape(unit)})?(?![A-Za-z0-9_]))", re.I)
        else:
            num_pat = re.compile(rf"{_NUM_BASE}(?![A-Za-z0-9_])")
        nums = [float(m.group(0).replace(",", "")) for m in num_pat.finditer(candidate)]
        if not nums:
            return False
        if spec.get("match_last"):
            return math.isclose(nums[-1], expected, rel_tol=0.0, abs_tol=tol)
        return len(nums) == 1 and math.isclose(nums[0], expected, rel_tol=0.0, abs_tol=tol)

    if mode == "set_match":
        exp_items = spec.get("expected")
        if not isinstance(exp_items, list) or not exp_items:
            return False
        want = {normalize_text(str(x)) for x in exp_items if normalize_text(str(x))}
        parsed = _extract_json_value(candidate)
        if isinstance(parsed, list):
            got_raw = [str(x) for x in parsed]
        else:
            got_raw = re.split(r"[,;\n]+|\band\b", candidate, flags=re.I)
        got = {normalize_text(x) for x in got_raw if normalize_text(x)}
        return got == want

    if mode == "regex":
        pattern = str(spec.get("pattern") or spec.get("expected") or "")
        flags = 0 if spec.get("case_sensitive") else re.I
        if not pattern:
            return False
        try:
            return bool(re.search(pattern, candidate, flags))
        except re.error:
            return False

    # Default: exact normalized string match (with optional aliases)
    want_set = {normalize_text(str(spec.get("expected", "")))}
    for alias in spec.get("aliases") or []:
        want_set.add(normalize_text(str(alias)))
    want_set.discard("")
    return normalize_text(candidate) in want_set


def grade_packet(
    packet_path: Path,
    out_path: Path,
    *,
    grader_id: str = "deterministic-v2",
    grader_lab: str = "PluginGrader",
    rules_path: Path | None = None,
) -> dict[str, Any]:
    """Read ONLY blind_packet.json (never key.private.json) and emit a schema-valid gmes.verdict.v1 file."""
    raw = packet_path.read_bytes()
    p_sha = sha256_bytes(raw)
    packet = json.loads(raw.decode("utf-8"))
    if packet.get("schema_version") != "gmes.blind_packet.v1":
        raise ValueError("Input file is not a valid gmes.blind_packet.v1 packet")

    rules: dict[str, dict[str, Any]] = {}
    if rules_path is not None:
        loaded = json.loads(rules_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            rules = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}

    verdict_rows = []
    for item in packet["items"]:
        iid = item["item_id"]
        override = rules.get(iid)
        scores = {
            lab: grade_answer(item["answers"].get(lab), item["reference"], bool(item["is_abstention"]), override)
            for lab in packet["labels"]
        }
        verdict_rows.append({"item_id": iid, "scores": scores})

    verdict = {
        "schema_version": "gmes.verdict.v1",
        "packet_sha256": p_sha,
        "grader_id": grader_id,
        "grader_lab": grader_lab,
        "grader_kind": "deterministic_plugin",
        "independent_no_trace_exposure": True,
        "verdicts": verdict_rows,
    }
    write_json(out_path, verdict)
    return verdict


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Deterministic blind-safe grader plugin for GMES v1.0 / LongMemEval-V2")
    p.add_argument("--packet", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rules", type=Path, default=None)
    p.add_argument("--grader-id", default="deterministic-v2")
    p.add_argument("--grader-lab", default="PluginGrader")
    a = p.parse_args(argv)
    v = grade_packet(a.packet, a.out, grader_id=a.grader_id, grader_lab=a.grader_lab, rules_path=a.rules)
    print(json.dumps({"grader_id": v["grader_id"], "grader_kind": v["grader_kind"], "items": len(v["verdicts"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
