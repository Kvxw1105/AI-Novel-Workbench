from __future__ import annotations

import unittest

from novel_acquisition.adapters.spirit_runner import _filter_book_info, _select_chapter_ids


class SpiritRunnerSamplingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.info = {
            "book_name": "Demo",
            "volumes": [
                {
                    "volume_name": "V1",
                    "chapters": [
                        {"chapterId": "c1", "title": "One", "accessible": True},
                        {"chapterId": "c2", "title": "Two", "accessible": False},
                    ],
                },
                {
                    "volume_name": "V2",
                    "chapters": [
                        {"chapterId": "c3", "title": "Three"},
                        {"chapterId": "c4", "title": "Four"},
                    ],
                },
            ],
        }

    def test_selects_first_accessible_chapters_across_volumes(self) -> None:
        self.assertEqual(_select_chapter_ids(self.info, 2), ["c1", "c3"])

    def test_filtered_metadata_preserves_only_selected_chapters_and_volumes(self) -> None:
        filtered = _filter_book_info(self.info, ["c1", "c3"])
        self.assertEqual(
            [c["chapterId"] for v in filtered["volumes"] for c in v["chapters"]],
            ["c1", "c3"],
        )
        self.assertEqual([v["volume_name"] for v in filtered["volumes"]], ["V1", "V2"])
        self.assertEqual(len(self.info["volumes"][0]["chapters"]), 2)


if __name__ == "__main__":
    unittest.main()
