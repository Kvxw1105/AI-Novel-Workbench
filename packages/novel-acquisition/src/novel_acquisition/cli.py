from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .discovery import DiscoveryService
from .orchestration import BookNameAcquisitionResult, BookNameAcquisitionService
from .service import AcquisitionService
from .verification import verify_live_sources


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="novel-acquire", description="Acquire and normalize novel source material")
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="Discover books through replaceable upstream search providers")
    search.add_argument("query", help="Book title, author, or other search keyword")
    search.add_argument("--site", "-s", action="append", default=[], help="Restrict discovery to one or more Spirit site keys")
    search.add_argument("--limit", type=int, default=20, help="Maximum total results")
    search.add_argument("--site-limit", type=int, default=10, help="Maximum results per site")
    search.add_argument("--timeout", type=float, default=5.0, help="Per-site upstream search timeout")

    get = sub.add_parser(
        "get",
        help="Find a book by name, select a real candidate, acquire it, and show saved resource paths",
    )
    get.add_argument("query", help="Book title to find and acquire")
    get.add_argument("--author", default="", help="Author used to resolve same-title works")
    get.add_argument("--site", default="", help="Restrict discovery and selection to one Spirit site key")
    get.add_argument(
        "--candidate",
        default="",
        help="Select an exact candidate returned by discovery as <site>:<book_id>",
    )
    get.add_argument("--output", default="./data", help="Output root directory")
    get.add_argument(
        "--format",
        nargs="+",
        choices=["md", "txt", "epub", "html"],
        default=["md", "txt"],
        help="Requested Canonical and human resource formats",
    )
    get.add_argument("--max-chapters", type=int, default=0, help="Acquire only the first N accessible chapters; 0 means the full accessible plan")
    get.add_argument("--limit", type=int, default=20, help="Maximum discovery candidates")
    get.add_argument("--site-limit", type=int, default=10, help="Maximum discovery results per site")
    get.add_argument("--timeout", type=float, default=5.0, help="Per-site discovery timeout")
    get.add_argument("--json", action="store_true", help="Emit only machine-readable result JSON on stdout")

    ingest = sub.add_parser("ingest", help="Acquire a local source, public HTML page, Spirit cache, or spirit:// locator")
    ingest.add_argument("source")
    ingest.add_argument("--output", default="./data", help="Output root directory")

    inspect_cmd = sub.add_parser("inspect", help="Print a compact summary of a manifest.json")
    inspect_cmd.add_argument("manifest")

    verify_live = sub.add_parser(
        "verify-live",
        help="Run the final two-source live Spirit acceptance gate and emit machine-readable evidence",
    )
    verify_live.add_argument("sources", nargs="+", help="At least two distinct spirit://<site>/<book_id> locators")
    verify_live.add_argument("--output", default="./live-verification-data", help="Canonical output root")
    verify_live.add_argument("--report", default="./live-verification-report.json", help="JSON evidence report")
    verify_live.add_argument("--min-chapters", type=int, default=2)
    verify_live.add_argument(
        "--ack-authorized",
        action="store_true",
        help="Confirm the selected sources are public-domain, freely accessible, or otherwise authorized for this verification",
    )
    return parser


def _print_get_result(result: BookNameAcquisitionResult) -> None:
    if result.status == "completed":
        selected = result.selected_candidate or {}
        print(
            f"已获取：{selected.get('title') or result.query} / "
            f"{selected.get('author') or '作者未知'} / {selected.get('site') or '来源未知'}"
        )
        print("保存位置：")
        print(f"  manifest: {result.manifest_path}")
        for format_name, path in result.canonical_exports.items():
            print(f"  Canonical {format_name}: {path}")
        for format_name, paths in result.resource_exports.items():
            for path in paths:
                print(f"  Spirit {format_name}: {path}")
        for warning in result.warnings:
            print(f"  提示: {warning}")
        return
    if result.status == "ambiguous":
        print("找到多个候选，请使用 --candidate <site:book_id> 选择：")
        for index, candidate in enumerate(result.candidates, start=1):
            print(
                f"  {index}. {candidate.get('candidate_id')} | "
                f"{candidate.get('title') or '书名未知'} | "
                f"{candidate.get('author') or '作者未知'} | "
                f"{candidate.get('site') or '来源未知'}"
            )
        return
    if result.status == "not_found":
        print(f"没有找到可确认的候选：{result.query}")
        return
    print(f"获取失败（阶段：{result.stage}）：{result.error or result.reason}")
    if result.selected_candidate:
        print(f"已选择候选：{result.selected_candidate.get('candidate_id')}")


def _get_exit_code(result: BookNameAcquisitionResult) -> int:
    if result.status == "completed":
        return 0
    if result.status == "ambiguous":
        return 3
    if result.status == "not_found":
        return 2
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "search":
        payload = DiscoveryService().search(
            args.query,
            sites=args.site or None,
            limit=max(1, args.limit),
            per_site_limit=max(1, args.site_limit),
            timeout=max(0.1, args.timeout),
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if payload["results"] else (1 if payload["errors"] else 0)
    if args.command == "get":
        print(f"正在按书名搜索：{args.query}", file=sys.stderr)
        result = BookNameAcquisitionService().get(
            args.query,
            author=args.author,
            site=args.site,
            candidate_id_value=args.candidate,
            output_root=Path(args.output),
            formats=list(args.format),
            max_chapters=max(0, args.max_chapters),
            search_limit=max(1, args.limit),
            per_site_limit=max(1, args.site_limit),
            search_timeout=max(0.1, args.timeout),
        )
        if args.json:
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_get_result(result)
        return _get_exit_code(result)
    if args.command == "ingest":
        service = AcquisitionService(Path(args.output))
        path = service.ingest(args.source)
        print(path)
        return 0
    if args.command == "inspect":
        payload = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        summary = {
            "book_id": payload["book_id"],
            "title": payload["title"],
            "chapter_count": len(payload.get("chapters", [])),
            "adapter": (payload.get("source") or {}).get("adapter"),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    if args.command == "verify-live":
        if not args.ack_authorized:
            parser.error("verify-live requires --ack-authorized")
        report = verify_live_sources(
            list(args.sources),
            output_root=Path(args.output),
            min_chapters=max(2, args.min_chapters),
        )
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "PASS" else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
