from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .adapters import (
    GenericWebPageAdapter,
    LocalPathAdapter,
    MirrorWebAdapter,
    SpiritCachePathAdapter,
    SpiritNovelDownloaderAdapter,
)
from .discovery import DiscoveryService
from .ebook import ebook_sources_status, parse_ebook_locator, search_ebooks
from .mirror import MIRROR_SITES, doctor_report, search_mirror, live_sites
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
    search.add_argument(
        "--mirror",
        action="store_true",
        help="Also query the registered mirror sites and merge their candidates",
    )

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

    ingest = sub.add_parser("ingest", help="Acquire a local source, public HTML page, Spirit cache, mirror:// locator, or spirit:// locator")
    ingest.add_argument("source")
    ingest.add_argument("--output", default="./data", help="Output root directory")

    update = sub.add_parser(
        "update",
        help="Refresh an already-acquired book: fetch new chapters (resume) and rebuild manifest/exports",
    )
    update.add_argument("manifest", help="Path to the book's manifest.json")
    update.add_argument("--json", action="store_true", help="Emit machine-readable update JSON")

    doctor = sub.add_parser("doctor", help="Probe mirror sites and check engine availability")
    doctor.add_argument("--json", action="store_true", help="Emit machine-readable doctor JSON")
    doctor.add_argument("--timeout", type=float, default=8.0, help="Per-site probe timeout")

    ebook = sub.add_parser("ebook", help="Free ebook sources: Gutenberg, Libgen, or local ebook files")
    ebook_sub = ebook.add_subparsers(dest="ebook_action", required=True)

    ebook_search = ebook_sub.add_parser("search", help="Search free ebook sources by title")
    ebook_search.add_argument("query", help="Book title")
    ebook_search.add_argument("--source", action="append", default=[], choices=["gutenberg", "libgen", "annas", "zlib"], help="Restrict to specific sources (repeatable)")
    ebook_search.add_argument("--group", action="append", default=[], choices=["global", "overseas"], help="Restrict to a source group (repeatable): global = 国内直连可用, overseas = 海外网络/镜像")
    ebook_search.add_argument("--limit", type=int, default=10)
    ebook_search.add_argument("--timeout", type=float, default=30.0)
    ebook_search.add_argument("--json", action="store_true")

    ebook_get = ebook_sub.add_parser("get", help="Download one ebook by locator (gb://<id>, libgen://<mirror>/<md5>) and archive it")
    ebook_get.add_argument("locator", help="Ebook locator, e.g. gb://408 or libgen://libgen.rs/<md5>")
    ebook_get.add_argument("--format", choices=["epub", "txt", "pdf", "mobi"], default="", help="Requested format (default per source)")
    ebook_get.add_argument("--output", default="./data", help="Canonical output root")
    ebook_get.add_argument("--json", action="store_true")

    ebook_add = ebook_sub.add_parser("add", help="Archive a local ebook file (epub/pdf/mobi/azw/djvu/txt)")
    ebook_add.add_argument("file", help="Path to the ebook file")
    ebook_add.add_argument("--output", default="./data", help="Canonical output root")
    ebook_add.add_argument("--json", action="store_true")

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


def _mirror_candidate_sort_key(item: dict, query: str) -> tuple:
    wanted = query.replace(" ", "")
    title = str(item.get("title") or "").replace(" ", "")
    book_id = str(item.get("book_id") or "")
    path_digits = len(re.sub(r"\D", "", book_id))
    return (
        -int(title == wanted),
        -int(book_id.startswith(wanted)),
        0 if not item.get("has_title_suffix") else 1,
        path_digits,
        title,
    )


def _merge_mirror_results(query: str, payload: dict, limit: int) -> dict:
    """Append mirror candidates to a discovery payload when mirrors are requested
    or the upstream search came back empty."""
    existing_locators = {item.get("acquisition_locator") for item in payload["results"]}
    mirrors = live_sites(MIRROR_SITES, timeout=8.0)
    for site in mirrors:
        try:
            matches = search_mirror(site, query, limit=5)
        except Exception:  # noqa: BLE001 - mirror search is best-effort
            continue
        for match in matches:
            if match["acquisition_locator"] in existing_locators:
                continue
            existing_locators.add(match["acquisition_locator"])
            payload["results"].append(
                {
                    "title": match["title"],
                    "site": f"mirror:{site.key}",
                    "book_id": match["book_path"].strip("/"),
                    "author": match.get("author", ""),
                    "url": match["url"],
                    "rights_status": "unknown",
                    "access_status": "unknown",
                    "acquisition_locator": match["acquisition_locator"],
                    "provider": "mirror-framework",
                    "latest_chapter": match.get("latest_chapter", ""),
                    "status": match.get("status", ""),
                    "has_title_suffix": match.get("has_title_suffix", False),
                }
            )
    payload["results"].sort(key=lambda item: _mirror_candidate_sort_key(item, query))
    if limit:
        payload["results"] = payload["results"][: max(1, limit)]
    payload["result_count"] = len(payload["results"])
    return payload


def _ebook_get_result(service: AcquisitionService, locator: str, format_name: str) -> tuple[dict, int]:
    book_dir = service.ingest(locator)
    manifest = json.loads((book_dir / "manifest.json").resolve().read_text(encoding="utf-8"))
    raw_assets = manifest.get("metadata", {}).get("raw_assets", []) or []
    file_ref = next((item.get("raw_ref") for item in raw_assets if item.get("name") == "ebook-file"), "")
    payload = {
        "status": "completed",
        "title": manifest.get("title"),
        "author": manifest.get("author"),
        "book_id": manifest.get("book_id"),
        "format": (manifest.get("metadata", {}) or {}).get("ebook_format", ""),
        "manifest": str((book_dir / "manifest.json").resolve()),
        "ebook_file": str((book_dir / file_ref).resolve()) if file_ref else "",
        "size_bytes": (manifest.get("metadata", {}) or {}).get("ebook_size_bytes", 0),
    }
    return payload, 0


def _run_ebook(args) -> int:
    if args.ebook_action == "search":
        payload = search_ebooks(
            args.query,
            sources=args.source or None,
            groups=args.group or None,
            limit=max(1, args.limit),
            timeout=max(5.0, args.timeout),
        )
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"电子书候选（{payload['result_count']}）：")
            for index, item in enumerate(payload["results"], start=1):
                print(
                    f"  {index}. {item['title']} | {item['author'] or '作者未知'} | "
                    f"{item['source']} | {','.join(item['formats'])} | {item['locator']}"
                )
            for error in payload["errors"]:
                print(f"  提示（{error['source']}）：{error['error']}")
        return 0 if payload["results"] else 1
    if args.ebook_action == "get":
        format_name = str(args.format or "").strip().lower()
        payload, code = _ebook_get_result(AcquisitionService(Path(args.output)), args.locator, format_name)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"已入库：{payload['title']}（{payload['format']}，{payload['size_bytes']} bytes）")
            print(f"  manifest: {payload['manifest']}")
            print(f"  电子书文件: {payload['ebook_file']}")
        return code
    if args.ebook_action == "add":
        payload, code = _ebook_get_result(AcquisitionService(Path(args.output)), args.file, "")
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"已入库：{payload['title']}（{payload['format']}，{payload['size_bytes']} bytes）")
            print(f"  manifest: {payload['manifest']}")
            print(f"  电子书文件: {payload['ebook_file']}")
        return code
    return 2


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
        if args.mirror or not payload["results"]:
            payload = _merge_mirror_results(args.query, payload, max(1, args.limit))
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
    if args.command == "update":
        manifest_path = Path(args.manifest).resolve()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        book_dir = manifest_path.parent
        output_root = book_dir.parent
        locator = str((manifest.get("source") or {}).get("locator") or "")
        if not locator:
            print(json.dumps({"status": "failed", "error": f"manifest has no source locator: {manifest_path}"}, ensure_ascii=False))
            return 1
        old_count = int((manifest.get("metadata") or {}).get("chapter_count") or len(manifest.get("chapters") or []))
        title = str(manifest.get("title") or "")
        author = str(manifest.get("author") or "") if manifest.get("author") else ""
        if locator.startswith("mirror://"):
            metadata = manifest.get("metadata") or {}
            recorded_raw_root = str(metadata.get("mirror_raw_root") or "").strip()
            raw_root = Path(recorded_raw_root) if recorded_raw_root else output_root / "mirror-raw"
            service = AcquisitionService(
                output_root,
                adapters=[
                    SpiritCachePathAdapter(),
                    LocalPathAdapter(),
                    MirrorWebAdapter(raw_root=raw_root, title=title, author=author),
                    GenericWebPageAdapter(),
                ],
            )
        else:
            service = AcquisitionService(output_root)
        new_dir = service.ingest(locator)
        new_manifest = json.loads((new_dir / "manifest.json").resolve().read_text(encoding="utf-8"))
        new_count = int((new_manifest.get("metadata") or {}).get("chapter_count") or len(new_manifest.get("chapters") or []))
        payload = {
            "status": "updated" if new_count > old_count else "current",
            "title": title,
            "locator": locator,
            "previous_chapter_count": old_count,
            "chapter_count": new_count,
            "added_chapters": max(0, new_count - old_count),
            "manifest": str((new_dir / "manifest.json").resolve()),
            "exports": {
                "md": str((new_dir / "exports" / "full.md").resolve()),
                "txt": str((new_dir / "exports" / "full.txt").resolve()),
            },
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"已更新：{title}（{old_count} → {new_count} 章，新增 {payload['added_chapters']} 章）")
            print(f"  manifest: {payload['manifest']}")
            print(f"  md: {payload['exports']['md']}")
            print(f"  txt: {payload['exports']['txt']}")
        return 0
    if args.command == "doctor":
        report = doctor_report(timeout=max(1.0, args.timeout))
        report["ebook_sources"] = ebook_sources_status(timeout=max(1.0, args.timeout))
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            for item in report["mirrors"]:
                state = "存活" if item["alive"] else "不可达"
                detail = f"HTTP {item['http_status']} {item['latency_ms']}ms" if item["alive"] else (item.get("error") or "无响应")
                print(f"  镜像 {item['site']:<12} {state}  {item['base_url']}  ({detail})")
            engine = report["spirit_engine"]
            state = "已安装" if engine["installed"] else "未安装"
            print(f"  引擎 spirit-novel-downloader  {state}")
            if not engine["installed"]:
                print(f"  安装提示：{engine['install_hint']}")
            for source in report["ebook_sources"]:
                alive = sum(1 for entry in source["mirrors"] if entry["alive"])
                if not source["configured"]:
                    state = "未配置"
                elif alive:
                    state = f"可用（{alive}/{len(source['mirrors'])} 镜像存活）"
                else:
                    state = "不可达（海外源需翻墙或可用镜像）"
                print(f"  电子书 {source['source']:<10} [{source['group_label']}] {state}")
                for entry in source["mirrors"]:
                    if not entry["alive"]:
                        continue
                    print(f"      {entry['mirror']}（HTTP {entry['http_status']}）")
        return 0
    if args.command == "ebook":
        return _run_ebook(args)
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
