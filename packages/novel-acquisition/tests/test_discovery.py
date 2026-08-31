from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from novel_acquisition.discovery import DiscoveryService, SpiritSearchProvider, normalize_spirit_result


class FakeSpiritSearchProvider(SpiritSearchProvider):
    def _run_search(self, query, *, sites, limit, per_site_limit, timeout):
        return [
            {"site":"demo-a","book_id":"book-1","book_url":"https://example.invalid/book-1","cover_url":"","title":"三体","author":"刘慈欣","latest_chapter":"","update_date":"","word_count":"","priority":1},
            {"site":"demo-b","book_id":"book-2","book_url":"https://example.invalid/book-2","cover_url":"","title":"三体","author":"刘慈欣","latest_chapter":"","update_date":"","word_count":"","priority":2},
        ]


class DiscoveryTest(unittest.TestCase):
    def test_spirit_result_is_normalized_without_copyright_gate(self) -> None:
        result=normalize_spirit_result({"site":"demo","book_id":"42","book_url":"https://example.invalid/42","title":"现代版权作品","author":"作者","priority":3})
        self.assertEqual(result.rights_status,"unknown"); self.assertEqual(result.access_status,"unknown"); self.assertEqual(result.acquisition_locator,"spirit://demo/42")

    def test_discovery_service_returns_modern_book_candidates(self) -> None:
        payload=DiscoveryService([FakeSpiritSearchProvider()]).search("三体",limit=10)
        self.assertEqual(payload["result_count"],2); self.assertEqual(payload["results"][0]["title"],"三体"); self.assertEqual(payload["results"][0]["rights_status"],"unknown"); self.assertEqual(payload["errors"],[])

    def test_discovery_preserves_multiple_site_results(self) -> None:
        payload=DiscoveryService([FakeSpiritSearchProvider()]).search("三体",limit=10)
        self.assertEqual({item["site"] for item in payload["results"]},{"demo-a","demo-b"})

    def test_missing_optional_upstream_is_explicit_not_a_rights_refusal(self) -> None:
        class MissingUpstreamProvider(SpiritSearchProvider):
            def _run_search(self, query, *, sites, limit, per_site_limit, timeout):
                raise ModuleNotFoundError("novel_downloader")

        payload=DiscoveryService([MissingUpstreamProvider(process_timeout=5)]).search("三体")
        self.assertEqual(payload["results"],[])
        self.assertTrue(payload["errors"])
        self.assertIn("pip install novel-downloader-spiritlhl",payload["errors"][0]["error"])
        self.assertNotIn("copyright",payload["errors"][0]["error"].lower())

    def test_cli_search_emits_machine_readable_json(self) -> None:
        fake_payload={"query":"红楼梦","result_count":1,"results":[{"title":"红楼梦","rights_status":"unknown"}],"errors":[]}
        with patch("novel_acquisition.cli.DiscoveryService.search",return_value=fake_payload):
            from novel_acquisition.cli import main
            with patch("builtins.print") as printer: code=main(["search","红楼梦"])
        self.assertEqual(code,0); self.assertEqual(json.loads(printer.call_args.args[0])["results"][0]["title"],"红楼梦")


if __name__=="__main__": unittest.main()
