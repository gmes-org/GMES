"""GMES v1.0 reference runner (Python 3.10+ stdlib only, <= 1,200 core LOC)."""
from __future__ import annotations
import hashlib, json
from pathlib import Path
from typing import Any

PROTOCOL_VERSION, CORE_LOC_LIMIT = "gmes-v1.0", 1200
TRACKS = ("1A", "1B", "2")
EXTRACTOR_TIERS = ("zero_llm", "standard_pinned_llm", "native_custom_llm")
GRADER_KINDS = ("human", "cross_model_panel", "ai_assisted_human")
DISPOSITIONS = (
    "scored_correct", "scored_incorrect", "abstained_correct", "abstained_false_positive",
    "abstained_missed", "timeout", "transport_error", "truncated_max_tokens",
    "budget_violation", "tool_violation", "pending_grade",
)
ERROR_DISPOSITIONS = frozenset({"timeout", "transport_error", "truncated_max_tokens", "budget_violation", "tool_violation"})


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(obj: Any) -> str:
    return sha256_bytes(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def runner_sha256() -> str:
    h, pkg = hashlib.sha256(), Path(__file__).resolve().parent
    for p in sorted(pkg.rglob("*.py")):
        h.update(p.relative_to(pkg).as_posix().encode("utf-8") + b"\0" + p.read_bytes())
    return h.hexdigest()
