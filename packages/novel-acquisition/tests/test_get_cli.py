from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from novel_acquisition.cli import main
from novel_acquisition.orchestration import BookNameAcquisitionResult


def candidate(site: str, book_id: str) -> dict[str, object]:
    return {
        "candidate_id": f"{site}:{book_id}",
        "title": "刀剑神皇",
        "author": "乱世狂刀",
        "site": site,
        "book_id": book_id,
        "acquisition_locator": f"spirit://{site}/{book_id}",
        "rights_status": "unknown",
        "access_status": "unknown",
        "match_score": 130,
        "match_reasons": ["exact_title", "exact_author"],
    }


class GetCliTest(unittest.TestCase):
    def invoke(self, args: list[str], result: BookNameAcquisitionResult):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch(
            "novel_acquisition.cli.BookNameAcquisitionService.get",
            return_value=result,
        ) as get:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main(args)
        return code, stdout.getvalue(), stderr.getvalue(), get

    def test_get_json_reports_absolute_saved_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            manifest = root / "book" / "manifest.json"
            markdown = root / "book" / "exports" / "full.md"
            text = root / "book" / "exports" / "full.txt"
            epub = root / "resources" / "book.epub"
            result = BookNameAcquisitionResult(
                status="completed",
                stage="completed",
                query="刀剑神皇",
                candidates=[candidate("site-a", "42")],
                selected_candidate=candidate("site-a", "42"),
                manifest_path=str(manifest),
                canonical_exports={"md": str(markdown), "txt": str(text)},
                resource_exports={"epub": [str(epub)]},
            )

            code, stdout, stderr, get = self.invoke(
                [
                    "get",
                    "刀剑神皇",
                    "--author",
                    "乱世狂刀",
                    "--candidate",
                    "site-a:42",
                    "--format",
                    "md",
                    "txt",
                    "epub",
                    "--output",
                    str(root),
                    "--json",
                ],
                result,
            )

        payload = json.loads(stdout)
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["manifest_path"], str(manifest))
        self.assertIn("正在按书名搜索", stderr)
        self.assertEqual(get.call_args.kwargs["formats"], ["md", "txt", "epub"])
        self.assertEqual(get.call_args.kwargs["candidate_id_value"], "site-a:42")

    def test_ambiguous_json_returns_exit_three_without_false_failure(self) -> None:
        result = BookNameAcquisitionResult(
            status="ambiguous",
            stage="selecting",
            query="刀剑神皇",
            candidates=[candidate("site-a", "42"), candidate("site-b", "99")],
            reason="multiple_exact_matches",
        )

        code, stdout, _, _ = self.invoke(
            ["get", "刀剑神皇", "--author", "乱世狂刀", "--json"],
            result,
        )

        payload = json.loads(stdout)
        self.assertEqual(code, 3)
        self.assertEqual(payload["status"], "ambiguous")
        self.assertEqual(len(payload["candidates"]), 2)

    def test_failed_acquisition_returns_exit_one_and_stage_error(self) -> None:
        result = BookNameAcquisitionResult(
            status="failed",
            stage="acquiring",
            query="刀剑神皇",
            candidates=[candidate("site-a", "42")],
            selected_candidate=candidate("site-a", "42"),
            error="source unavailable",
        )

        code, stdout, _, _ = self.invoke(
            ["get", "刀剑神皇", "--candidate", "site-a:42", "--json"],
            result,
        )

        payload = json.loads(stdout)
        self.assertEqual(code, 1)
        self.assertEqual(payload["stage"], "acquiring")
        self.assertEqual(payload["error"], "source unavailable")

    def test_completed_with_warnings_still_reports_saved_paths(self) -> None:
        result = BookNameAcquisitionResult(
            status="completed",
            stage="completed_with_warnings",
            query="刀剑神皇",
            candidates=[candidate("site-a", "42")],
            selected_candidate=candidate("site-a", "42"),
            manifest_path="C:\\library\\book\\manifest.json",
            canonical_exports={
                "md": "C:\\library\\book\\exports\\full.md",
                "txt": "C:\\library\\book\\exports\\full.txt",
            },
            resource_exports={},
            warnings=["Spirit did not produce requested resource format(s): epub"],
        )

        code, stdout, _, _ = self.invoke(["get", "刀剑神皇"], result)

        self.assertEqual(code, 0)
        self.assertIn("提示", stdout)
        self.assertIn("epub", stdout)

    def test_human_output_tells_user_where_every_file_was_saved(self) -> None:
        result = BookNameAcquisitionResult(
            status="completed",
            stage="completed",
            query="刀剑神皇",
            candidates=[candidate("site-a", "42")],
            selected_candidate=candidate("site-a", "42"),
            manifest_path="C:\\library\\book\\manifest.json",
            canonical_exports={
                "md": "C:\\library\\book\\exports\\full.md",
                "txt": "C:\\library\\book\\exports\\full.txt",
            },
            resource_exports={"epub": ["C:\\library\\book.epub"]},
        )

        code, stdout, _, _ = self.invoke(["get", "刀剑神皇"], result)

        self.assertEqual(code, 0)
        self.assertIn("保存位置", stdout)
        self.assertIn("manifest.json", stdout)
        self.assertIn("full.md", stdout)
        self.assertIn("full.txt", stdout)
        self.assertIn("book.epub", stdout)


if __name__ == "__main__":
    unittest.main()
