"""GMES v1.0 reference runner (Python 3.10+ stdlib only, <= 2,000 core LOC)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "gmes-v1.0"
CORE_LOC_LIMIT = 2000
TRACKS = ("1A", "1B", "2")
EXTRACTOR_TIERS = ("zero_llm", "standard_pinned_llm", "native_custom_llm")
GRADER_KINDS = ("human", "cross_model_panel", "ai_assisted_human", "deterministic_plugin")
DISPOSITIONS = (
    "scored_correct",
    "scored_incorrect",
    "abstained_correct",
    "abstained_false_positive",
    "abstained_missed",
    "timeout",
    "transport_error",
    "truncated_max_tokens",
    "budget_violation",
    "tool_violation",
    "pending_grade",
)
ERROR_DISPOSITIONS = frozenset(
    {"timeout", "transport_error", "truncated_max_tokens", "budget_violation", "tool_violation"}
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(obj: Any) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_bytes(canonical.encode("utf-8"))


def stream_sha256(path: Path, chunk_bytes: int = 1024 * 1024) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_bytes):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def write_json(path: Path, obj: Any, *, ensure_ascii: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=ensure_ascii) + "\n", encoding="utf-8", newline="\n")


def runner_sha256() -> str:
    digest = hashlib.sha256()
    pkg = Path(__file__).resolve().parent
    for path in sorted(pkg.rglob("*.py")):
        digest.update(path.relative_to(pkg).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()
