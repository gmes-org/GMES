"""Offline RFC spike. Not imported by the benchmark runner."""
from hashlib import sha256
from pathlib import Path
import re
import tempfile
import unittest

FILE = Path(__file__).with_name("fixture_driver.py")
DRIVER_ID = "offline-fixture-v1"


def load_fixture(source, locked_id, locked_hash):
    # Production would resolve a fixed shipped path, never accept user source.
    if locked_id != DRIVER_ID or not isinstance(locked_hash, str) or not re.fullmatch("[0-9a-f]{64}", locked_hash):
        raise ValueError("invalid pinned driver")
    if sha256(source).hexdigest() != locked_hash:
        raise ValueError("driver identity mismatch")
    namespace = {}
    exec(compile(source, "<verified offline fixture>", "exec"), namespace)
    return namespace["exchange"]


class PinSpike(unittest.TestCase):
    def test_verified_bytes_not_reread(self):
        original = FILE.read_bytes()
        locked_hash = sha256(original).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "driver.py"
            driver.write_bytes(original)
            snapshot = driver.read_bytes()
            driver.write_bytes(b'raise AssertionError("unverified code was executed")')
            self.assertEqual(load_fixture(snapshot, DRIVER_ID, locked_hash)("x"), {"echo": "x"})
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                load_fixture(driver.read_bytes(), DRIVER_ID, locked_hash)

    def test_missing_malformed_or_wrong_identity_fails_before_execution(self):
        never_execute = b'raise AssertionError("unverified code was executed")'
        for driver, digest in [(DRIVER_ID, None), (DRIVER_ID, ""), (DRIVER_ID, "a"*63),
                               (DRIVER_ID, "A"*64), (DRIVER_ID, "0"*64), ("other", sha256(never_execute).hexdigest())]:
            with self.subTest(driver=driver, digest=digest), self.assertRaises(ValueError):
                load_fixture(never_execute, driver, digest)


if __name__ == "__main__":
    unittest.main()
