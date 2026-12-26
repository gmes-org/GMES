"""One-command pinned dataset bootstrap with atomic write and SHA-256 verification."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from . import stream_sha256

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_CHUNK_BYTES = 1024 * 1024

PINNED_DATASETS: dict[str, dict[str, str]] = {
    "longmemeval-s": {
        "filename": "longmemeval_s_cleaned.json",
        "revision": "98d7416c24c778c2fee6e6f3006e7a073259d48f",
        "url": (
            "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/"
            "98d7416c24c778c2fee6e6f3006e7a073259d48f/longmemeval_s_cleaned.json"
        ),
        "sha256": "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442",
    }
}


def prepare_dataset(
    dataset: str = "longmemeval-s",
    dest_dir: Path = Path("data"),
    *,
    url_override: str | None = None,
    expected_sha256: str | None = None,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Download (or verify cached) pinned dataset atomically with strict SHA-256 verification."""
    if dataset not in PINNED_DATASETS:
        raise ValueError(f"Unknown dataset '{dataset}'. Supported: {', '.join(sorted(PINNED_DATASETS))}")

    spec = PINNED_DATASETS[dataset]
    want_sha = (expected_sha256 or spec["sha256"]).lower()
    if not _HEX64_RE.match(want_sha):
        raise ValueError(f"Invalid expected SHA-256 digest: {want_sha!r}")
    url = url_override or spec["url"]
    parsed_url = urlparse(url)
    if parsed_url.scheme not in ("https", "http") or not parsed_url.netloc:
        raise ValueError(f"Unsupported dataset URL (requires http/https with host): {url!r}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / spec["filename"]
    if target.exists() and not target.is_file():
        raise ValueError(f"Destination path exists and is not a regular file: {target}")

    if target.is_file():
        actual_sha, size = stream_sha256(target, _CHUNK_BYTES)
        if actual_sha != want_sha:
            raise ValueError(f"Existing local file {target} failed SHA-256 check (got {actual_sha}, expected {want_sha})")
        return {"dataset": dataset, "path": str(target), "sha256": actual_sha, "bytes": size, "cached": True}

    req = Request(url, headers={"User-Agent": "gmes-v1-reference-runner"})
    fd, tmp_name = tempfile.mkstemp(dir=str(dest_dir), prefix=".gmes-dl-", suffix=".tmp")
    tmp_path, digest, size = Path(tmp_name), hashlib.sha256(), 0
    try:
        with os.fdopen(fd, "wb") as out_fh, urlopen(req, timeout=timeout_s) as resp:
            while chunk := resp.read(_CHUNK_BYTES):
                out_fh.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        actual_sha = digest.hexdigest()
        if actual_sha != want_sha:
            raise ValueError(f"Downloaded dataset {dataset} failed SHA-256 check (got {actual_sha}, expected {want_sha})")
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return {"dataset": dataset, "path": str(target), "sha256": actual_sha, "bytes": size, "cached": False}
