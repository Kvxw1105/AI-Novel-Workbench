#!/usr/bin/env python3
"""Standalone CLI over the mirror-site acquisition framework.

Direct TXT delivery without the canonical pipeline. Supports any registered
mirror site, searches by title when no book path is given, resumes by default
(existing raw chapter files are skipped), and fails over across live mirrors.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from novel_acquisition.mirror import (
    MIRROR_SITES,
    MirrorSite,
    acquire_with_failover,
    fetch_book,
    load_mirror_raw,
    search_mirror,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fast mirror-site novel fetcher")
    parser.add_argument("query", nargs="?", default="", help="Book title (searched when --book-path is absent)")
    parser.add_argument("--site", default="", help="Preferred mirror site key (see --list-sites)")
    parser.add_argument("--book-path", default="", help="Skip search and fetch this book path directly, e.g. /6/6475")
    parser.add_argument("--title", default="", help="Book title used in the merged TXT header")
    parser.add_argument("--author", default="", help="Author used in the merged TXT header")
    parser.add_argument("--output", default="", help="Merged TXT output path (default: <title>.txt in cwd)")
    parser.add_argument("--raw-root", default="./mirror-raw", help="Raw chapter cache root (resume-friendly)")
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--max-chapters", type=int, default=0, help="Fetch only the first N chapters; 0 = full book")
    parser.add_argument("--list-sites", action="store_true", help="List registered mirror sites and exit")
    args = parser.parse_args()

    if args.list_sites:
        for key, site in sorted(MIRROR_SITES.items()):
            print(f"{key:<12} {site.base_url}")
        return 0

    raw_root = Path(args.raw_root).resolve()
    if args.book_path and args.site:
        if args.site not in MIRROR_SITES:
            print(f"unknown site: {args.site} (see --list-sites)", file=sys.stderr)
            return 2
        site: MirrorSite = MIRROR_SITES[args.site]
        book_path = site.normalize_book_path(args.book_path)
        raw_dir = raw_root / f"{site.key}-{book_path.strip('/').replace('/', '-')}"
        report = fetch_book(site, book_path, raw_dir, workers=args.workers, max_chapters=args.max_chapters)
        locator = f"mirror://{site.key}{book_path}"
        book = load_mirror_raw(
            raw_dir, source_locator=locator, site=site, book_path=book_path,
            title=args.title or args.query or f"mirror-{site.key}", author=args.author,
        )
        if report.failed:
            print(f"warning: {len(report.failed)} chapters failed: {report.failed[:10]}", file=sys.stderr)
    else:
        if not args.query:
            parser.error("provide a book title or --book-path with --site")
        book, report = acquire_with_failover(
            args.query,
            raw_root=raw_root,
            preferred_site=args.site,
            book_path=args.book_path,
            workers=args.workers,
            max_chapters=args.max_chapters,
            title_hint=args.title,
        )

    if args.author and not book.author:
        book.author = args.author
    parts = [f"{chapter.title}\n\n{chapter.text}" for chapter in book.chapters]
    output = Path(args.output) if args.output else Path(f"{book.title}.txt")
    output.parent.mkdir(parents=True, exist_ok=True)
    header_lines = [book.title]
    if book.author:
        header_lines.append(f"作者：{book.author}")
    header_lines.append(f"来源：{book.source_locator}")
    output.write_text("\n".join(header_lines) + "\n\n" + "\n\n".join(parts) + "\n", encoding="utf-8")
    print(f"saved {output.resolve()} ({output.stat().st_size} bytes, {len(parts)} chapters)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
