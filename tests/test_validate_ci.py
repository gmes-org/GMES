"""Tests for CI repository gates: <= 2,000 kernel LOC, schemas, zero em dashes, and submissions."""
from __future__ import annotations
import json, shutil, tempfile, unittest
from pathlib import Path
from gmes import CORE_LOC_LIMIT
from gmes.validate import validate_repo

REPO = Path(__file__).resolve().parents[1]


class TestValidateCI(unittest.TestCase):
    def test_live_repo_passes_all_ci_gates(self) -> None:
        ok, errs, info = validate_repo(REPO)
        self.assertTrue(ok, f"Repo validation failed: {errs}")
        self.assertLessEqual(info["core_loc"], CORE_LOC_LIMIT)
        wrong_domain = "gmes." + "org"
        legacy_repo = "tacticodotsi/" + "gmes"
        for p in sorted(REPO.rglob("*")):
            if not p.is_file() or any(x in p.parts for x in (".git", "__pycache__", ".pytest_cache", "tmp")):
                continue
            if p.suffix.lower() in (".md", ".json", ".yml", ".yaml", ".cff", ".py", ".toml", ".svg"):
                lowered = p.read_text(encoding="utf-8", errors="ignore").lower()
                self.assertNotIn(wrong_domain, lowered, f"Legacy domain in {p}")
                self.assertNotIn(legacy_repo, lowered, f"Legacy repo slug in {p}")

        self.assertIn("https://github.com/gmes-org/gmes", (REPO / "CITATION.cff").read_text(encoding="utf-8"))
        self.assertIn("https://github.com/gmes-org/gmes", (REPO / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertTrue((REPO / "assets" / "brand" / "banner.png").is_file())
        self.assertIn("assets/brand/banner.png", (REPO / "README.md").read_text(encoding="utf-8"))

        # Verify neutral sample receipts under examples/ pass receipt validation with zero local paths
        from gmes.validate import validate_receipt_obj
        sample_dir = REPO / "examples" / "smoke-open-baseline"
        self.assertTrue((sample_dir / "report.md").is_file())
        self.assertTrue((sample_dir / "report.json").is_file())
        for rp in sorted(sample_dir.glob("receipt_*.json")):
            text = rp.read_text(encoding="utf-8")
            self.assertNotIn("C:\\Users\\", text)
            self.assertEqual(validate_receipt_obj(json.loads(text), rp.name), [])

    def test_ci_gates_fail_closed_on_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "repo"
            shutil.copytree(REPO / "gmes", fake / "gmes")
            shutil.copytree(REPO / "schemas", fake / "schemas")
            shutil.copytree(REPO / "suites", fake / "suites")
            (fake / "submissions").mkdir()

            # 1. Em dash violation
            (fake / "BAD.md").write_text("No em dash \u2014 allowed\n", encoding="utf-8")
            ok, errs, _ = validate_repo(fake)
            self.assertFalse(ok)
            self.assertTrue(any("Em dashes" in e for e in errs))
            (fake / "BAD.md").unlink()

            # 2. Core LOC budget exceeded (> 2,000)
            (fake / "gmes" / "bloat.py").write_text("\n".join(f"x_{i} = {i}" for i in range(400)) + "\n", encoding="utf-8")
            ok, errs, _ = validate_repo(fake)
            self.assertFalse(ok)
            self.assertTrue(any("Core LOC budget exceeded" in e for e in errs))
            (fake / "gmes" / "bloat.py").unlink()

            # 3. Broken submission receipt (disposition sum != n_assigned)
            sub = fake / "submissions" / "c1" / "1B" / "bad-sys"
            sub.mkdir(parents=True)
            (sub / "receipt.json").write_text(json.dumps({"schema_version": "gmes.receipt.v1", "n_assigned": 5}), encoding="utf-8")
            ok, errs, _ = validate_repo(fake)
            self.assertFalse(ok)
            self.assertTrue(any("missing entry.json" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
