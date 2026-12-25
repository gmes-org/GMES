"""Repository integrity validator: <= 1,200 core LOC, stdlib-only AST, schemas, doc hygiene, submissions."""
from __future__ import annotations
import ast, json, re, sys
from pathlib import Path
from typing import Any
from . import CORE_LOC_LIMIT, DISPOSITIONS, EXTRACTOR_TIERS, PROTOCOL_VERSION, TRACKS

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SKIP = frozenset({".git", "__pycache__", ".pytest_cache", "tmp", "runs", "data", ".venv", "venv"})
_EXTS = frozenset({".md", ".json", ".yml", ".yaml", ".cff", ".py", ".toml", ".svg"})
_EM_DASH = "\u2014"
_STDLIB = frozenset(sys.stdlib_module_names) | {"gmes", "__future__"}


def count_core_loc(repo_root: Path) -> tuple[int, dict[str, int]]:
    pkg = repo_root / "gmes"
    per = {p.relative_to(pkg).as_posix(): len(p.read_text(encoding="utf-8").splitlines()) for p in sorted(pkg.rglob("*.py"))}
    return sum(per.values()), per


def check_core_stdlib_only(repo_root: Path) -> list[str]:
    errs: list[str] = []
    for p in sorted((repo_root / "gmes").rglob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] not in _STDLIB:
                        errs.append(f"{p.name}: forbidden third-party import '{a.name}'")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".")[0] not in _STDLIB:
                    errs.append(f"{p.name}: forbidden third-party import '{node.module}'")
    return errs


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
        if not str(obj.get("$id", "")).startswith("https://gmes.dev/schemas/v1/"):
            errs.append(f"{p.name}: $id must start with https://gmes.dev/schemas/v1/")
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
    if not isinstance(r.get("cohort_id"), str) or len(r["cohort_id"]) < 2 or not isinstance(r.get("n_assigned"), int) or isinstance(r.get("n_assigned"), bool) or r["n_assigned"] < 1:
        errs.append(f"{label}: invalid cohort_id or n_assigned")
    for k in ("dataset_sha256", "manifest_sha256", "runner_sha256", "adapter_sha256"):
        if not _HEX64_RE.match(str(r.get(k, ""))):
            errs.append(f"{label}: invalid sha256 in {k}")
    rp = r.get("reader_profile_sha256")
    if rp is not None and not _HEX64_RE.match(str(rp)):
        errs.append(f"{label}: invalid reader_profile_sha256")
    req_nested = {
        "system": ("name", "version", "extractor_tier", "ingest_llm", "embeddings", "reproducible_command", "prior_exposure_declared"),
        "hardware": ("platform", "machine", "python", "jobs", "calibration_anchor_ms"),
        "cost": ("ingest_usd", "read_usd", "total_usd", "cost_metered", "ingest_llm_tokens", "search_llm_tokens", "reader_prompt_tokens", "reader_output_tokens"),
        "latency": ("median_ingest_ms", "median_search_ms", "median_e2e_ms"),
        "budget": ("max_bytes", "mean_context_bytes", "truncated_cases", "mean_tool_calls"),
        "dispositions": (),
    }
    for k, subkeys in req_nested.items():
        if not isinstance(r.get(k), dict) or any(sk not in r[k] for sk in subkeys):
            errs.append(f"{label}: missing object or required fields in '{k}'")
    if (r.get("system") or {}).get("extractor_tier") not in EXTRACTOR_TIERS:
        errs.append(f"{label}: invalid system.extractor_tier")
    disp = r.get("dispositions") or {}
    if any(k not in disp or type(disp[k]) is not int or disp[k] < 0 for k in DISPOSITIONS):
        errs.append(f"{label}: missing or negative/non-int disposition bucket")
    elif isinstance(r.get("n_assigned"), int) and sum(disp[k] for k in DISPOSITIONS) != r["n_assigned"]:
        errs.append(f"{label}: disposition sum != n_assigned")
    return errs


def validate_submissions(repo_root: Path) -> list[str]:
    errs, sroot = [], repo_root / "submissions"
    if not sroot.is_dir():
        return errs
    folders = sorted({(p.parent.parent if p.parent.name == "verdict_commits" else p.parent) for p in sroot.rglob("*.json")})
    for folder in folders:
        rel = str(folder.relative_to(repo_root))
        for req in ("entry.json", "receipt.json", "answers.json"):
            if not (folder / req).is_file():
                errs.append(f"{rel}: missing {req}")
        if not all((folder / req).is_file() for req in ("entry.json", "receipt.json", "answers.json")):
            continue
        try:
            rcpt = json.loads((folder / "receipt.json").read_text(encoding="utf-8"))
            ent = json.loads((folder / "entry.json").read_text(encoding="utf-8"))
            ans = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
            errs.extend(validate_receipt_obj(rcpt, f"{rel}/receipt.json"))
            for f in ("name", "version", "extractor_tier", "reproducible_command"):
                if not str(ent.get(f) or "").strip() or ent.get(f) != (rcpt.get("system") or {}).get(f):
                    errs.append(f"{rel}/entry.json: missing or mismatched {f}")
            if not isinstance(ent.get("prior_exposure_declared"), bool):
                errs.append(f"{rel}/entry.json: prior_exposure_declared must be boolean")
            if not isinstance(ans, list) or len(ans) != rcpt.get("n_assigned") or any(not isinstance(a, dict) or not a.get("case_id") or a.get("disposition") not in DISPOSITIONS for a in ans):
                errs.append(f"{rel}/answers.json: invalid records or count mismatch")
        except Exception as exc:
            errs.append(f"{rel}: parse error ({exc})")
    return errs


def validate_repo(repo_root: Path) -> tuple[bool, list[str], dict[str, Any]]:
    errs: list[str] = []
    total_loc, per_file = count_core_loc(repo_root)
    if total_loc > CORE_LOC_LIMIT:
        errs.append(f"Core LOC budget exceeded: {total_loc} > {CORE_LOC_LIMIT}")
    errs.extend(check_core_stdlib_only(repo_root))
    em_hits = find_em_dashes(repo_root)
    if em_hits:
        errs.append(f"Em dashes (U+2014) found in: {', '.join(em_hits)}")
    errs.extend(validate_schemas(repo_root))
    errs.extend(validate_submissions(repo_root))
    return (len(errs) == 0), errs, {"core_loc": total_loc, "core_loc_limit": CORE_LOC_LIMIT, "files": per_file}
