from __future__ import annotations

import unittest

from novel_acquisition.resolution import candidate_id, resolve_candidates


def make_candidate(
    *,
    site: str,
    book_id: str,
    title: str,
    author: str,
    priority: int,
) -> dict[str, object]:
    return {
        "title": title,
        "author": author,
        "site": site,
        "book_id": book_id,
        "priority": priority,
        "acquisition_locator": f"spirit://{site}/{book_id}",
        "rights_status": "unknown",
        "access_status": "unknown",
    }


class CandidateResolutionTest(unittest.TestCase):
    def test_candidate_id_is_stable_site_and_book_id(self) -> None:
        result = candidate_id(
            make_candidate(
                site="site-a",
                book_id="42",
                title="刀剑神皇",
                author="乱世狂刀",
                priority=1,
            )
        )

        self.assertEqual(result, "site-a:42")

    def test_exact_title_and_author_auto_selects_unique_candidate(self) -> None:
        candidates = [
            make_candidate(
                site="site-a",
                book_id="42",
                title="《刀剑神皇》",
                author="乱世狂刀",
                priority=2,
            ),
            make_candidate(
                site="site-b",
                book_id="9",
                title="刀剑神皇之异界",
                author="另一作者",
                priority=1,
            ),
        ]

        result = resolve_candidates(candidates, title="刀剑神皇", author="乱世狂刀")

        self.assertEqual(result.status, "selected")
        self.assertEqual(result.selected["candidate_id"], "site-a:42")
        self.assertIn("exact_title", result.selected["match_reasons"])
        self.assertIn("exact_author", result.selected["match_reasons"])

    def test_same_work_on_multiple_sources_is_ambiguous_without_source(self) -> None:
        candidates = [
            make_candidate(
                site="site-a",
                book_id="42",
                title="刀剑神皇",
                author="乱世狂刀",
                priority=1,
            ),
            make_candidate(
                site="site-b",
                book_id="99",
                title="刀剑神皇",
                author="乱世狂刀",
                priority=2,
            ),
        ]

        result = resolve_candidates(candidates, title="刀剑神皇", author="乱世狂刀")

        self.assertEqual(result.status, "ambiguous")
        self.assertIsNone(result.selected)
        self.assertEqual(
            [item["candidate_id"] for item in result.candidates],
            ["site-a:42", "site-b:99"],
        )

    def test_site_filter_resolves_same_work_source_ambiguity(self) -> None:
        candidates = [
            make_candidate(
                site="site-a",
                book_id="42",
                title="刀剑神皇",
                author="乱世狂刀",
                priority=1,
            ),
            make_candidate(
                site="site-b",
                book_id="99",
                title="刀剑神皇",
                author="乱世狂刀",
                priority=2,
            ),
        ]

        result = resolve_candidates(
            candidates,
            title="刀剑神皇",
            author="乱世狂刀",
            site="site-b",
        )

        self.assertEqual(result.status, "selected")
        self.assertEqual(result.selected["candidate_id"], "site-b:99")

    def test_explicit_candidate_must_be_present_in_discovery_results(self) -> None:
        candidates = [
            make_candidate(
                site="site-a",
                book_id="42",
                title="刀剑神皇",
                author="乱世狂刀",
                priority=1,
            )
        ]

        with self.assertRaisesRegex(ValueError, "not present"):
            resolve_candidates(
                candidates,
                title="刀剑神皇",
                candidate_id_value="missing:1",
            )

    def test_rights_unknown_does_not_remove_candidate(self) -> None:
        candidate = make_candidate(
            site="site-a",
            book_id="42",
            title="现代作品",
            author="作者",
            priority=1,
        )

        result = resolve_candidates([candidate], title="现代作品")

        self.assertEqual(result.status, "selected")
        self.assertEqual(result.candidates[0]["rights_status"], "unknown")


if __name__ == "__main__":
    unittest.main()
