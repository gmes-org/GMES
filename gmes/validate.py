"""Repository integrity validator: <= 1,200 core LOC gate, schema check, doc hygiene, submissions."""
from __future__ import annotations
import json, re
from pathlib import Path
from typing import Any
from . import CORE_LOC_LIMIT, DISPOSITIONS, EXTRACTOR_TIERS, PROTOCOL_VERSION, TRACKS

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SKIP = frozenset({".git", "__pycache__", ".pytest_cache", "tmp", "runs", "data", ".venv", "venv"})
_EXTS = frozenset({".md", ".json", ".yml", ".yaml", ".cff", ".py", ".toml"})
_EM_DASH = "\u2014"


def count_core_loc(repo_root: Path) -> tuple[int, dict[str, int]]:
    per = {p.name: len(p.read_text(encoding="utf-8").splitlines()) for p in sorted((repo_root / "gmes").glob("*.py"))}
    return sum(per.values()), per


def find_em_dashes(repo_root: Path) -> list[str]:
    return [
        str(p.relative_to(repo_root)) for p in sorted(repo_root.rglob("*"))
        if p.is_file() and p.suffix.lower() in _EXTS and not (_SKIP & set(p.relative_to(repo_root).parts))
        and _EM_DASH in p.read_text(encoding="utf-8", errors="ignore")
    ]


def validate_schemas(repo_root: Path) -> list[str]:
    files = sorted((repo_root / "schemas").glob("*.schema.json"))
    if not files:
        return ["No *.schema.json files found in schemas/"]
    errs: list[str] = []
    for p in files:
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            errs.append(f"{p.name}: invalid JSON ({exc})")
            continue
        if obj.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
            errs.append(f"{p.name}: $schema must be Draft 2020-12")
        if not str(obj.get("$id", "")).startswith("https://gmes.org/schemas/v1/"):
            errs.append(f"{p.name}: $id must start with https://gmes.org/schemas/v1/")
        if not obj.get("required") or not isinstance(obj.get("properties"), dict):
            errs.append(f"{p.name}: missing required/properties definitions")
    for sf in sorted((repo_root / "suites").glob("*.json")):
        try:
            json.loads(sf.read_text(encoding="utf-8"))
        except Exception as exc:
            errs.append(f"suites/{sf.name}: invalid JSON ({exc})")
    return errs


def validate_receipt_obj(r: dict[str, Any], label: str = "receipt.json") -> list[str]:
    errs: list[str] = []
    if r.get("schema_version") != "gmes.receipt.v1" or r.get("protocol_version") != PROTOCOL_VERSION or r.get("track") not in TRACKS:
        errs.append(f"{label}: invalid schema_version, protocol_version, or track")
    for k in ("dataset_sha256", "manifest_sha256", "runner_sha256", "adapter_sha256"):
        if not _HEX64_RE.match(str(r.get(k, ""))):
            errs.append(f"{label}: invalid sha256 in {k}")
    if (r.get("system") or {}).get("extractor_tier") not in EXTRACTOR_TIERS:
        errs.append(f"{label}: invalid system.extractor_tier")
    disp = r.get("dispositions") or {}
    if any(k not in disp for k in DISPOSITIONS):
        errs.append(f"{label}: missing disposition buckets")
    elif sum(int(disp[k]) for k in DISPOSITIONS) != int(r.get("n_assigned", -1)):
        errs.append(f"{label}: disposition sum != n_assigned")
    return errs


def validate_submissions(repo_root: Path) -> list[str]:
    errs: list[str] = []
    sroot = repo_root / "submissions"
    if not sroot.is_dir():
        return errs
    for rpath in sorted(sroot.rglob("receipt.json")):
        folder, rel = rpath.parent, str(rpath.parent.relative_to(repo_root))
        for req in ("entry.json", "answers.json"):
            if not (folder / req).is_file():
                errs.append(f"{rel}: missing {req}")
        try:
            rcpt = json.loads(rpath.read_text(encoding="utf-8"))
            errs.extend(validate_receipt_obj(rcpt, f"{rel}/receipt.json"))
            if (folder / "entry.json").is_file():
                ent = json.loads((folder / "entry.json").read_text(encoding="utf-8"))
                for f in ("name", "version", "extractor_tier", "reproducible_command"):
                    if not str(ent.get(f) or "").strip():
                        errs.append(f"{rel}/entry.json: missing {f}")
            if (folder / "answers.json").is_file() and len(json.loads((folder / "answers.json").read_text(encoding="utf-8"))) != int(rcpt.get("n_assigned", -1)):
                errs.append(f"{rel}/answers.json: count mismatch with n_assigned")
        except Exception as exc:
            errs.append(f"{rel}: parse error ({exc})")
    return errs


def validate_repo(repo_root: Path) -> tuple[bool, list[str], dict[str, Any]]:
    errs: list[str] = []
    total_loc, per_file = count_core_loc(repo_root)
    if total_loc > CORE_LOC_LIMIT:
        errs.append(f"Core LOC budget exceeded: {total_loc} > {CORE_LOC_LIMIT}")
    em_hits = find_em_dashes(repo_root)
    if em_hits:
        errs.append(f"Em dashes (U+2014) found in: {', '.join(em_hits)}")
    errs.extend(validate_schemas(repo_root))
    errs.extend(validate_submissions(repo_root))
    return (len(errs) == 0), errs, {"core_loc": total_loc, "core_loc_limit": CORE_LOC_LIMIT, "files": per_file}
