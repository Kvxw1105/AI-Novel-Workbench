from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from novel_acquisition.adapters.base import AcquisitionAdapter, AdapterBook, RawChapter
from novel_acquisition.discovery import DiscoveryService, SpiritSearchProvider
from novel_acquisition.orchestration import BookNameAcquisitionService
from novel_acquisition.service import AcquisitionService


class FakeDiscoveryProvider(SpiritSearchProvider):
    name = "fake-spirit-search"

    def _run_search(self, query, *, sites, limit, per_site_limit, timeout):
        candidates = [
            {
                "site": "demo-a",
                "book_id": "book-42",
                "book_url": "https://example.invalid/book-42",
                "cover_url": "",
                "title": "测试长篇",
                "author": "测试作者",
                "latest_chapter": "第二章",
                "update_date": "",
                "word_count": "",
                "priority": 1,
            },
            {
                "site": "demo-b",
                "book_id": "book-99",
                "book_url": "https://example.invalid/book-99",
                "cover_url": "",
                "title": "测试长篇",
                "author": "测试作者",
                "latest_chapter": "第二章",
                "update_date": "",
                "word_count": "",
                "priority": 2,
            },
        ]
        if sites:
            candidates = [item for item in candidates if item["site"] in sites]
        return candidates


class CandidateSiteOnlyProvider(FakeDiscoveryProvider):
    def _run_search(self, query, *, sites, limit, per_site_limit, timeout):
        if sites == ["demo-a"]:
            return super()._run_search(
                query,
                sites=sites,
                limit=limit,
                per_site_limit=per_site_limit,
                timeout=timeout,
            )
        return [
            {
                "site": "distractor",
                "book_id": str(index),
                "book_url": f"https://example.invalid/{index}",
                "cover_url": "",
                "title": f"干扰结果{index}",
                "author": "其他作者",
                "latest_chapter": "",
                "update_date": "",
                "word_count": "",
                "priority": index,
            }
            for index in range(20)
        ]


class FakeBookAdapter(AcquisitionAdapter):
    name = "fake-spirit-acquisition"

    def can_handle(self, source: str) -> bool:
        return source.startswith("spirit://demo-a/")

    def acquire(self, source: str) -> AdapterBook:
        return AdapterBook(
            title="测试长篇",
            author="测试作者",
            source_locator=source,
            chapters=[
                RawChapter(
                    index=1,
                    title="第一章",
                    raw_bytes=b"chapter-one",
                    raw_extension="txt",
                    text="第一章正文",
                    locator="https://example.invalid/c1",
                    source_id="c1",
                ),
                RawChapter(
                    index=2,
                    title="第二章",
                    raw_bytes=b"chapter-two",
                    raw_extension="txt",
                    text="第二章正文",
                    locator="https://example.invalid/c2",
                    source_id="c2",
                ),
            ],
            metadata={"upstream_exports": {}},
        )


class FailingBookAdapter(FakeBookAdapter):
    def acquire(self, source: str) -> AdapterBook:
        raise RuntimeError("source unavailable")


class AcquisitionFactory:
    def __init__(self, adapter: AcquisitionAdapter) -> None:
        self.adapter = adapter
        self.calls: list[dict[str, object]] = []

    def __call__(
        self,
        *,
        output_root: Path,
        human_formats: list[str],
        max_chapters: int,
        resource_output_dir: Path,
    ) -> AcquisitionService:
        self.calls.append(
            {
                "output_root": output_root,
                "human_formats": human_formats,
                "max_chapters": max_chapters,
                "resource_output_dir": resource_output_dir,
            }
        )
        return AcquisitionService(output_root, adapters=[self.adapter])


class BookNameAcquisitionServiceTest(unittest.TestCase):
    @staticmethod
    def _offline_mirror_fallback(query, *, raw_root, title_hint=""):
        raise RuntimeError("mirror fallback disabled in unit tests")

    def make_service(self, adapter: AcquisitionAdapter, mirror_fallback=None):
        factory = AcquisitionFactory(adapter)
        service = BookNameAcquisitionService(
            discovery_service=DiscoveryService([FakeDiscoveryProvider()]),
            acquisition_service_factory=factory,
            mirror_fallback=mirror_fallback or self._offline_mirror_fallback,
        )
        return service, factory

    def test_book_name_to_selected_locator_and_real_canonical_files(self) -> None:
        service, factory = self.make_service(FakeBookAdapter())
        with tempfile.TemporaryDirectory() as temporary:
            output_root = Path(temporary) / "library"

            result = service.get(
                "测试长篇",
                author="测试作者",
                candidate_id_value="demo-a:book-42",
                output_root=output_root,
                formats=["md"],
            )

            self.assertEqual(result.status, "completed")
            self.assertEqual(
                result.selected_candidate["acquisition_locator"],
                "spirit://demo-a/book-42",
            )
            self.assertTrue(Path(result.manifest_path).is_file())
            self.assertTrue(Path(result.canonical_exports["md"]).is_file())
            self.assertTrue(Path(result.canonical_exports["txt"]).is_file())
            self.assertTrue(Path(result.manifest_path).is_absolute())

        self.assertEqual(factory.calls[0]["human_formats"], [])

    def test_ambiguous_candidates_do_not_start_acquisition(self) -> None:
        service, factory = self.make_service(FakeBookAdapter())
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                author="测试作者",
                output_root=Path(temporary),
                formats=["txt"],
            )

        self.assertEqual(result.status, "ambiguous")
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual(factory.calls, [])

    def test_source_filter_can_select_one_candidate(self) -> None:
        service, _ = self.make_service(FakeBookAdapter())
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                author="测试作者",
                site="demo-a",
                output_root=Path(temporary),
                formats=["md"],
            )

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.selected_candidate["candidate_id"], "demo-a:book-42")

    def test_acquisition_failure_preserves_discovery_and_selected_candidate(self) -> None:
        service, _ = self.make_service(FailingBookAdapter())
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                candidate_id_value="demo-a:book-42",
                output_root=Path(temporary),
                formats=["epub"],
            )

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.stage, "acquiring")
        self.assertEqual(result.selected_candidate["candidate_id"], "demo-a:book-42")
        self.assertEqual(len(result.candidates), 1)
        self.assertIn("source unavailable", result.error)
        self.assertIn("mirror fallback also failed", result.error)

    def test_engine_failure_falls_back_to_mirror_delivery_with_warning(self) -> None:
        def working_mirror_fallback(query, *, raw_root, title_hint=""):
            return (
                AdapterBook(
                    title=title_hint or query,
                    author="镜像作者",
                    source_locator="mirror://testmirror/12/3456",
                    chapters=[
                        RawChapter(
                            index=1,
                            title="第一章 镜像",
                            raw_bytes=b"mirror-chapter",
                            raw_extension="txt",
                            text="镜像正文",
                            locator="https://mirror.invalid/12/3456/9001.html",
                            source_id="9001",
                        ),
                    ],
                    metadata={"upstream": "mirror-framework"},
                ),
                object(),
            )

        service, _ = self.make_service(FailingBookAdapter(), mirror_fallback=working_mirror_fallback)
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                candidate_id_value="demo-a:book-42",
                output_root=Path(temporary),
                formats=["md"],
            )

            self.assertEqual(result.status, "completed")
            self.assertTrue(Path(result.manifest_path).is_file())
            self.assertTrue(any("镜像" in warning for warning in result.warnings))
            manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
            self.assertEqual(manifest["source"]["adapter"], "mirror-web")
            self.assertIn("镜像正文", (Path(result.manifest_path).parent / "exports" / "full.txt").read_text(encoding="utf-8"))

    def test_missing_requested_human_export_is_reported_after_canonical_save(self) -> None:
        service, _ = self.make_service(FakeBookAdapter())
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                candidate_id_value="demo-a:book-42",
                output_root=Path(temporary),
                formats=["epub"],
            )

            self.assertEqual(result.status, "completed")
            self.assertEqual(result.stage, "completed_with_warnings")
            self.assertTrue(Path(result.manifest_path).is_file())
            self.assertTrue(Path(result.canonical_exports["md"]).is_file())
            self.assertTrue(result.warnings)
            self.assertIn("epub", result.warnings[0])

    def test_rights_unknown_does_not_block_acquisition_attempt(self) -> None:
        service, factory = self.make_service(FakeBookAdapter())
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                candidate_id_value="demo-a:book-42",
                output_root=Path(temporary),
                formats=["md"],
            )

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.selected_candidate["rights_status"], "unknown")
        self.assertEqual(len(factory.calls), 1)

    def test_explicit_candidate_revalidates_search_on_candidate_site(self) -> None:
        factory = AcquisitionFactory(FakeBookAdapter())
        service = BookNameAcquisitionService(
            discovery_service=DiscoveryService([CandidateSiteOnlyProvider()]),
            acquisition_service_factory=factory,
        )
        with tempfile.TemporaryDirectory() as temporary:
            result = service.get(
                "测试长篇",
                candidate_id_value="demo-a:book-42",
                output_root=Path(temporary),
                formats=["md"],
            )

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.selected_candidate["candidate_id"], "demo-a:book-42")


if __name__ == "__main__":
    unittest.main()
