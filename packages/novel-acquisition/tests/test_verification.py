from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from novel_acquisition.service import AcquisitionService
from novel_acquisition.verification import verify_book_dir, verify_live_sources

from test_spirit_adapter import make_spirit_cache


class VerificationTest(unittest.TestCase):

    def test_live_acceptance_rejects_two_books_from_same_site(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "distinct site keys"):
                verify_live_sources(
                    ["spirit://guidaye/book-a", "spirit://guidaye/book-b"],
                    output_root=Path(tmp) / "live",
                )

    def test_canonical_spirit_cache_passes_integrity_but_not_live_adapter_requirement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, with_debug=True)
            book_dir = AcquisitionService(root / "out").ingest(str(cache))
            generic = verify_book_dir(book_dir, min_chapters=2)
            self.assertEqual(generic["status"], "PASS")
            live = verify_book_dir(book_dir, min_chapters=2, require_live_spirit=True)
            self.assertEqual(live["status"], "FAIL")
            self.assertTrue(any("live Spirit adapter" in error for error in live["errors"]))

    def test_verifier_detects_raw_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, with_debug=True)
            book_dir = AcquisitionService(root / "out").ingest(str(cache))
            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
            raw_path = book_dir / manifest["chapters"][0]["raw_ref"]
            raw_path.write_bytes(b"tampered")
            result = verify_book_dir(book_dir, min_chapters=2)
            self.assertEqual(result["status"], "FAIL")
            self.assertTrue(any("SHA-256 mismatch" in error for error in result["errors"]))

    def test_live_acceptance_requires_two_distinct_sources_before_network_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "at least two"):
                verify_live_sources(["spirit://demo/book-1"], output_root=root)
            with self.assertRaisesRegex(ValueError, "distinct"):
                verify_live_sources(
                    ["spirit://demo/book-1", "spirit://demo/book-1"],
                    output_root=root,
                )


if __name__ == "__main__":
    unittest.main()
