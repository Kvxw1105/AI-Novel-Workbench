#!/usr/bin/env python3
"""Fast pragmatic downloader for biquge520.net/biquge5-style public mirror pages.

This is a product fallback, not the canonical engine. Use it when the upstream
novel-downloader engine is too slow or a mirror has a simple HTML structure that
can be acquired faster without sacrificing the final TXT deliverable.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

BASE = "https://www.biquge520.net"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def get(session: requests.Session, url: str, tries: int = 5) -> str:
    last = ""
    for attempt in range(tries):
        try:
            response = session.get(url, timeout=20)
            if response.status_code == 200 and len(response.text) > 1000:
                return response.text
            last = f"HTTP {response.status_code} ({len(response.text)} bytes)"
        except Exception as exc:  # pragma: no cover - depends on live network
            last = str(exc)
        time.sleep(1 + attempt)
    raise RuntimeError(f"failed to fetch {url}: {last}")


def chapter_ids(book_path: str) -> list[int]:
    session = requests.Session()
    session.headers.update(HEADERS)
    ids: set[int] = set()
    page = 1
    while True:
        url = f"{BASE}{book_path}/" if page == 1 else f"{BASE}{book_path}/index_{page}.html"
        page_html = get(session, url)
        found = {int(item) for item in re.findall(rf'{re.escape(book_path)}/(\d+)\.html', page_html)}
        if not found:
            break
        ids |= found
        if f"index_{page + 1}.html" not in page_html:
            break
        page += 1
    return sorted(ids)


def parse_page(page_html: str, chapter_id: int) -> tuple[str, list[str], str | None]:
    article = re.search(r"<article[^>]*>(.*?)</article>", page_html, re.S)
    if not article:
        return f"{chapter_id}", [], None
    body = re.sub(r"<script.*?</script>", "", article.group(1), flags=re.S)
    body = re.sub(r"<br\s*/?>", "\n", body)
    body = re.sub(r"</?[^>]+>", "", body)
    lines = [html.unescape(line).replace("\u3000", "").strip() for line in body.splitlines()]
    lines = [line for line in lines if line and not re.fullmatch(r"第\(\d+/\d+\)页", line)]
    title_match = re.search(r"<h1>(.*?)</h1>", page_html, re.S)
    title = html.unescape(title_match.group(1)).strip() if title_match else str(chapter_id)
    title = re.sub(r"-《刀剑神皇》$", "", title)
    next_match = re.search(r'<a id="next"[^>]*href="([^"]+)"', page_html)
    next_url = next_match.group(1) if next_match else None
    if next_url and re.match(rf"{re.escape('/6/6475/' + str(chapter_id))}_\d+\.html", next_url):
        return title, lines, next_url
    return title, lines, None


def fetch_chapter(chapter_id: int, book_path: str, raw_dir: Path) -> tuple[int, str]:
    out = raw_dir / f"{chapter_id:07d}.txt"
    if out.exists() and out.stat().st_size > 0:
        return chapter_id, "skip"
    session = requests.Session()
    session.headers.update({**HEADERS, "Referer": f"{BASE}{book_path}/"})
    page_html = get(session, f"{BASE}{book_path}/{chapter_id}.html")
    title, lines, next_page = parse_page(page_html, chapter_id)
    while next_page:
        title2, lines2, next_page = parse_page(get(session, BASE + next_page), chapter_id)
        if lines2:
            lines.extend(lines2)
    out.write_text(title + "\n" + "\n".join(lines), encoding="utf-8")
    return chapter_id, "ok"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--book-path", default="/6/6475")
    parser.add_argument("--title", default="刀剑神皇")
    parser.add_argument("--author", default="乱世狂刀")
    parser.add_argument("--output", default=r"D:\Downloads\刀剑神皇-v1-fast.txt")
    parser.add_argument("--raw-dir", default="./quick_raw/biquge520-6-6475")
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    ids = chapter_ids(args.book_path)
    if not ids:
        raise RuntimeError("no chapter ids discovered")
    print(f"discovered {len(ids)} chapters")
    ok = failed = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(fetch_chapter, chapter_id, args.book_path, raw_dir) for chapter_id in ids]
        for index, future in enumerate(as_completed(futures), start=1):
            chapter_id, status = future.result()
            if status in {"ok", "skip"}:
                ok += 1
            else:
                failed += 1
            if index % 100 == 0:
                print(f"progress {index}/{len(ids)}")
    if failed:
        raise RuntimeError(f"{failed} chapters failed")

    parts = [path.read_text(encoding="utf-8").strip() for path in sorted(raw_dir.glob("*.txt"))]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        f"{args.title}\n作者：{args.author}\n来源：biquge520.net\n\n" + "\n\n".join(parts) + "\n",
        encoding="utf-8",
    )
    print(f"saved {output.resolve()} ({output.stat().st_size} bytes, {len(parts)} chapters)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
