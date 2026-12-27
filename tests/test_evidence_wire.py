"""Golden byte examples for the proposed #17 change; no live reader calls."""
import unittest
from gmes.budget import format_item_bytes, pack_items


class TestEvidenceWire(unittest.TestCase):
    def test_field_and_body_boundaries(self):
        for sep in ("\n", "\r\n", "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(sep=repr(sep)):
                item = {"kind": "k" + sep + "label", "text": "one" + sep + sep + "  two" + sep}
                self.assertEqual(format_item_bytes(item), b"[k\n  label] one\n  \n    two\n")
        self.assertEqual(format_item_bytes({"text": ""}), b"[memory] \n")
        self.assertEqual(format_item_bytes({"text": "x\n\n"}), b"[memory] x\n  \n")

    def test_budget_counts_continuation_and_utf8(self):
        item = {"text": "x\r\n\u96ea"}
        expected = "[memory] x\n  \u96ea\n".encode()
        for limit in range(len(expected)+1):
            text, used, dropped = pack_items([item], max_bytes=limit)
            self.assertEqual((used, dropped), (len(text.encode()), len(expected)-used))
            self.assertTrue(expected.startswith(text.encode()))
            self.assertLessEqual(used, limit)
