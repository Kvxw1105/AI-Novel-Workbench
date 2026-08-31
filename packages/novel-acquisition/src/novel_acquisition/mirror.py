"""Config-driven mirror-site acquisition framework.

The pragmatic delivery path for public mirror sites: a small site registry,
one shared biquge-style HTML parser, live probing with automatic failover,
retry with backoff, and resume-by-skip on the raw chapter cache. The engine
path (spiritLHLS novel-downloader) stays primary; this framework is the
fast fallback that keeps working when a specific mirror changes domains.
"""

from __future__ import annotations

import html as html_module
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

from .adapters.base import AdapterBook, RawChapter

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
DEFAULT_HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"}


@dataclass(frozen=True)
class MirrorSite:
    """One public mirror site with a biquge-style HTML layout."""

    key: str
    base_url: str
    search_url_template: str = ""
    encoding: str = "utf-8"
    # Regex over search-result pages; must expose a `book_path` group.
    search_book_re: str = r'href="(?P<book_path>/[^"]+?)"[^>]*>'
    # Strip the site's "-《BookTitle》" suffix from chapter titles.
    title_suffix_re: str = r"-《[^》]*》$"

    def normalize_book_path(self, raw_book_path: str) -> str:
        book_path = "/" + raw_book_path.strip("/")
        if not re.fullmatch(r"/[\w/-]+", book_path):
            raise ValueError(f"Unsupported mirror book path: {raw_book_path!r}")
        return book_path

    def search_url(self, query: str) -> str:
        if not self.search_url_template:
            raise RuntimeError(f"Mirror site {self.key} has no search endpoint configured")
        return self.search_url_template.format(query=quote(query))


MIRROR_SITES: dict[str, MirrorSite] = {
    "biquge520": MirrorSite(
        key="biquge520",
        base_url="https://www.biquge520.net",
        search_url_template="https://www.biquge520.net/search.php?q={query}",
        search_book_re=r'href="(?P<book_path>/\d+/\d+)/?"',
    ),
    "biquge5": MirrorSite(
        key="biquge5",
        base_url="https://www.biquge5.com",
        search_url_template="https://www.biquge5.com/search.php?q={query}",
        search_book_re=r'href="(?P<book_path>/\d+_\d+)/?"',
    ),
}


def get_session(site: MirrorSite, referer: str = "") -> requests.Session:
    session = requests.Session()
    headers = dict(DEFAULT_HEADERS)
    if referer:
        headers["Referer"] = referer
    session.headers.update(headers)
    return session


def fetch_page(
    session: requests.Session,
    url: str,
    *,
    tries: int = 4,
    timeout: float = 20.0,
    min_bytes: int = 100,
    encoding: str = "",
) -> str:
    last = ""
    for attempt in range(tries):
        try:
            response = session.get(url, timeout=timeout)
            if response.status_code == 200 and len(response.content) >= min_bytes:
                if encoding:
                    response.encoding = encoding
                elif not response.encoding or response.encoding.lower() in {"iso-8859-1", "ascii"}:
                    response.encoding = response.apparent_encoding or "utf-8"
                return response.text
            last = f"HTTP {response.status_code} ({len(response.content)} bytes)"
        except Exception as exc:  # noqa: BLE001 - network failures are runtime conditions
            last = str(exc)
        if attempt < tries - 1:
            time.sleep(1 + attempt)
    raise RuntimeError(f"failed to fetch {url}: {last}")


def probe_site(site: MirrorSite, *, timeout: float = 8.0) -> dict:
    started = time.monotonic()
    try:
        session = get_session(site)
        response = session.get(site.base_url + "/", timeout=timeout)
        alive = response.status_code == 200 and len(response.text) > 1000
        return {
            "site": site.key,
            "base_url": site.base_url,
            "alive": alive,
            "http_status": response.status_code,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "site": site.key,
            "base_url": site.base_url,
            "alive": False,
            "http_status": None,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "error": str(exc),
        }


def live_sites(sites: dict[str, MirrorSite] | None = None, *, timeout: float = 8.0) -> list[MirrorSite]:
    registry = sites if sites is not None else MIRROR_SITES
    ordered = sorted(registry.values(), key=lambda item: item.key)
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(ordered)))) as pool:
        probes = list(pool.map(lambda site: (site, probe_site(site, timeout=timeout)), ordered))
    return [site for site, report in probes if report["alive"]]


def _clean_result_title(raw_title: str) -> str:
    """Strip biquge-style "[分类]" prefix and "(副标题)" suffix noise."""
    title = raw_title.strip()
    title = re.sub(r"^\[[^\[\]]{1,12}\]", "", title).strip()
    title = re.sub(r"[（(][^()（）]{1,24}[)）]$", "", title).strip()
    return html_module.unescape(title).strip()


def search_mirror(
    site: MirrorSite,
    query: str,
    *,
    limit: int = 10,
    timeout: float = 15.0,
) -> list[dict]:
    session = get_session(site)
    page_html = fetch_page(session, site.search_url(query), timeout=timeout, min_bytes=100, encoding=site.encoding)
    results: list[dict] = []
    seen: set[str] = set()

    title_pattern = re.compile(
        r'<h3><a href="(?P<book_path>[^"]+?)"[^>]*>(?P<title>.*?)</a></h3>', re.S
    )
    author_pattern = re.compile(r"作者：<span>(.*?)</span>", re.S)
    latest_pattern = re.compile(r"最新章节：<a[^>]*>(.*?)</a>", re.S)
    status_pattern = re.compile(r"状态：(\S+?)</dd>", re.S)
    for match in title_pattern.finditer(page_html):
        raw_path = match.group("book_path")
        raw_title = html_module.unescape(match.group("title")).strip()
        title = _clean_result_title(raw_title)
        try:
            book_path = site.normalize_book_path(raw_path)
        except ValueError:
            continue
        if book_path in seen or not title:
            continue
        seen.add(book_path)
        results.append(
            {
                "site": site.key,
                "title": title,
                "book_path": book_path,
                "url": site.base_url + book_path + "/",
                "author": html_module.unescape(author_pattern.search(page_html, match.start()).group(1)).strip()
                if (author_pattern.search(page_html, match.start())) else "",
                "latest_chapter": html_module.unescape(latest_pattern.search(page_html, match.start()).group(1)).strip()
                if (latest_pattern.search(page_html, match.start())) else "",
                "status": status_pattern.search(page_html, match.start()).group(1).strip()
                if (status_pattern.search(page_html, match.start())) else "",
                "has_title_suffix": bool(re.search(r"[（(][^()（）]{1,24}[)）]$", raw_title)),
                "acquisition_locator": f"mirror://{site.key}{book_path}",
            }
        )
        if len(results) >= max(1, limit):
            break
    if not results:
        pattern = re.compile(site.search_book_re)
        for match in pattern.finditer(page_html):
            raw_path = match.group("book_path")
            try:
                book_path = site.normalize_book_path(raw_path)
            except ValueError:
                continue
            if book_path in seen:
                continue
            seen.add(book_path)
            results.append(
                {
                    "site": site.key,
                    "title": query,
                    "book_path": book_path,
                    "url": site.base_url + book_path + "/",
                    "author": "",
                    "latest_chapter": "",
                    "status": "",
                    "acquisition_locator": f"mirror://{site.key}{book_path}",
                }
            )
            if len(results) >= max(1, limit):
                break
    return results


def discover_chapter_ids(site: MirrorSite, book_path: str, *, timeout: float = 20.0) -> list[int]:
    session = get_session(site, referer=site.base_url + "/")
    ids: set[int] = set()
    page = 1
    chapter_link = re.compile(re.escape(book_path) + r"/(\d+)\.html")
    while True:
        url = (
            f"{site.base_url}{book_path}/"
            if page == 1
            else f"{site.base_url}{book_path}/index_{page}.html"
        )
        page_html = fetch_page(session, url, timeout=timeout, encoding=site.encoding)
        found = {int(item) for item in chapter_link.findall(page_html)}
        if not found:
            break
        ids |= found
        if f"index_{page + 1}.html" not in page_html:
            break
        page += 1
        if page > 200:
            raise RuntimeError(f"Mirror index pagination exceeded 200 pages for {site.key}{book_path}")
    return sorted(ids)


def parse_chapter_page(
    page_html: str,
    *,
    chapter_id: int,
    book_path: str,
    title_suffix_re: str = r"-《[^》]*》$",
) -> tuple[str, list[str], str | None]:
    article = re.search(r"<article[^>]*>(.*?)</article>", page_html, re.S)
    if not article:
        return str(chapter_id), [], None
    body = re.sub(r"<script.*?</script>", "", article.group(1), flags=re.S)
    body = re.sub(r"<br\s*/?>", "\n", body)
    body = re.sub(r"</?[^>]+>", "", body)
    lines = [html_module.unescape(line).replace("\u3000", "").strip() for line in body.splitlines()]
    lines = [line for line in lines if line and not re.fullmatch(r"第\(\d+/\d+\)页", line)]
    title_match = re.search(r"<h1>(.*?)</h1>", page_html, re.S)
    title = html_module.unescape(title_match.group(1)).strip() if title_match else str(chapter_id)
    title = re.sub(title_suffix_re, "", title)
    next_match = re.search(r'<a id="next"[^>]*href="([^"]+)"', page_html)
    next_url = next_match.group(1) if next_match else None
    if next_url and re.match(re.escape(f"{book_path}/{chapter_id}") + r"_\d+\.html", next_url):
        return title, lines, next_url
    return title, lines, None


@dataclass
class MirrorFetchReport:
    site: str
    book_path: str
    raw_dir: Path
    chapter_count: int
    fetched: int = 0
    skipped: int = 0
    failed: list[int] = field(default_factory=list)


def fetch_chapter(
    session: requests.Session,
    site: MirrorSite,
    book_path: str,
    chapter_id: int,
    raw_dir: Path,
    *,
    timeout: float = 20.0,
) -> tuple[int, str]:
    """Fetch one chapter into the raw cache. Returns (chapter_id, status)."""
    out_path = raw_dir / f"{chapter_id:07d}.txt"
    if out_path.exists() and out_path.stat().st_size > 0:
        return chapter_id, "skip"
    page_html = fetch_page(session, f"{site.base_url}{book_path}/{chapter_id}.html", timeout=timeout, encoding=site.encoding)
    title, lines, next_url = parse_chapter_page(
        page_html, chapter_id=chapter_id, book_path=book_path, title_suffix_re=site.title_suffix_re
    )
    raw_pages = [page_html]
    while next_url:
        page_html = fetch_page(session, site.base_url + next_url, timeout=timeout, encoding=site.encoding)
        raw_pages.append(page_html)
        _title2, lines2, next_url = parse_chapter_page(
            page_html, chapter_id=chapter_id, book_path=book_path, title_suffix_re=site.title_suffix_re
        )
        if lines2:
            lines.extend(lines2)
    out_path.write_text(title + "\n" + "\n".join(lines), encoding="utf-8")
    (raw_dir / f"{chapter_id:07d}.pages.json").write_text(
        "\n<!--MIRROR-PAGE-BREAK-->\n".join(raw_pages), encoding="utf-8"
    )
    return chapter_id, "ok"


def fetch_book(
    site: MirrorSite,
    book_path: str,
    raw_dir: Path,
    *,
    workers: int = 10,
    max_chapters: int = 0,
    timeout: float = 20.0,
    progress_every: int = 200,
) -> MirrorFetchReport:
    raw_dir.mkdir(parents=True, exist_ok=True)
    ids = discover_chapter_ids(site, book_path, timeout=timeout)
    if max_chapters > 0:
        ids = ids[:max_chapters]
    if not ids:
        raise RuntimeError(f"No chapters discovered for mirror://{site.key}{book_path}")
    report = MirrorFetchReport(
        site=site.key, book_path=book_path, raw_dir=raw_dir, chapter_count=len(ids)
    )
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {}
        for chapter_id in ids:
            session = get_session(site, referer=f"{site.base_url}{book_path}/")
            futures[pool.submit(fetch_chapter, session, site, book_path, chapter_id, raw_dir, timeout=timeout)] = chapter_id
        for index, future in enumerate(as_completed(futures), start=1):
            try:
                _chapter_id, status = future.result()
                if status == "ok":
                    report.fetched += 1
                else:
                    report.skipped += 1
            except Exception:  # noqa: BLE001 - one failed chapter must not kill the book
                report.failed.append(futures[future])
            if progress_every and index % progress_every == 0:
                print(f"mirror progress {index}/{len(ids)}", flush=True)
    return report


def load_mirror_raw(
    raw_dir: Path,
    *,
    source_locator: str,
    site: MirrorSite,
    book_path: str,
    title: str = "",
    author: str = "",
) -> AdapterBook:
    """Build an AdapterBook from a mirror raw chapter cache (resume-friendly)."""
    raw_dir = raw_dir.resolve()
    chapter_files = sorted(raw_dir.glob("*.txt"))
    if not chapter_files:
        raise ValueError(f"Mirror raw cache contains no chapters: {raw_dir}")

    chapters: list[RawChapter] = []
    for index, chapter_path in enumerate(chapter_files, start=1):
        chapter_id = int(chapter_path.stem)
        text = chapter_path.read_text(encoding="utf-8")
        first_line, _, body = text.partition("\n")
        pages_path = raw_dir / f"{chapter_id:07d}.pages.json"
        if pages_path.is_file():
            raw_bytes = pages_path.read_text(encoding="utf-8").encode("utf-8")
            raw_extension = "html"
        else:
            raw_bytes = text.encode("utf-8")
            raw_extension = "txt"
        chapters.append(
            RawChapter(
                index=index,
                title=first_line.strip() or str(chapter_id),
                raw_bytes=raw_bytes,
                raw_extension=raw_extension,
                text=body.strip(),
                locator=f"{site.base_url}{book_path}/{chapter_id}.html",
                source_id=str(chapter_id),
                metadata={},
            )
        )

    return AdapterBook(
        title=title or f"mirror-{site.key}",
        author=author or None,
        source_locator=source_locator,
        chapters=chapters,
        metadata={
            "upstream": "mirror-framework",
            "upstream_site": site.key,
            "upstream_book_id": book_path.strip("/"),
            "mirror_raw_root": str(raw_dir.resolve()),
            "upstream_raw_fidelity": "mirror-saved-html" if all(
                (raw_dir / f"{int(chapter.source_id):07d}.pages.json").is_file()
                for chapter in chapters
                if chapter.source_id
            ) else "mirror-parsed-cache",
            "upstream_chapter_count": len(chapters),
        },
        raw_assets=[],
    )


def doctor_report(*, timeout: float = 8.0, sites: dict[str, MirrorSite] | None = None) -> dict:
    """Probe all registered mirrors and check engine availability in one shot."""
    from importlib.util import find_spec

    registry = sites if sites is not None else MIRROR_SITES
    ordered = sorted(registry.values(), key=lambda item: item.key)
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(ordered)))) as pool:
        mirror_reports = list(pool.map(lambda site: probe_site(site, timeout=timeout), ordered))
    engine_available = find_spec("novel_downloader") is not None
    search_available = False
    if engine_available:
        try:
            search_available = find_spec("novel_downloader.plugins.search") is not None
        except (ModuleNotFoundError, AttributeError):
            search_available = False
    return {
        "mirrors": mirror_reports,
        "spirit_engine": {
            "installed": engine_available,
            "search_installed": search_available,
            "install_hint": "pip install novel-downloader-spiritlhl",
        },
    }


def parse_mirror_locator(source: str) -> tuple[MirrorSite, str]:
    parsed = urlparse(source)
    if parsed.scheme != "mirror":
        raise ValueError(f"Expected mirror:// locator, got: {source}")
    site_key = parsed.netloc.strip()
    site = MIRROR_SITES.get(site_key)
    if site is None:
        raise ValueError(f"Unknown mirror site: {site_key}")
    book_path = site.normalize_book_path(parsed.path)
    return site, book_path


def _pick_best_candidate(matches: list[dict], wanted: str) -> dict | None:
    """Prefer the main copy: exact title first, then no '(副标)' suffix, then shorter path."""
    exact = [
        match for match in matches if match["title"].replace(" ", "") == wanted.replace(" ", "")
    ]
    pool = exact if exact else matches

    def score(match: dict) -> tuple:
        path_digits = len(re.sub(r"\D", "", match["book_path"]))
        return (
            -int(match["title"].replace(" ", "") == wanted.replace(" ", "")),
            int(match.get("has_title_suffix", False)),
            path_digits,
            match["book_path"],
        )

    return min(pool, key=score) if pool else None


def acquire_with_failover(
    query: str,
    *,
    raw_root: Path,
    preferred_site: str = "",
    book_path: str = "",
    workers: int = 10,
    max_chapters: int = 0,
    title_hint: str = "",
) -> tuple[AdapterBook, MirrorFetchReport]:
    """Search live mirrors for the title and fetch the best match, failing over.

    If ``book_path`` is given with ``preferred_site`` the search step is skipped.
    """
    registry = MIRROR_SITES
    if preferred_site and preferred_site in registry:
        candidates = [registry[preferred_site]]
        sites = candidates if book_path else candidates + [s for s in live_sites(registry) if s.key != preferred_site]
    else:
        sites = live_sites(registry)
    if not sites:
        raise RuntimeError("No live mirror sites available for failover")

    errors: list[str] = []
    for site in sites:
        try:
            if preferred_site == site.key and book_path:
                resolved_path = site.normalize_book_path(book_path)
                resolved_title = title_hint or query
            else:
                matches = search_mirror(site, query, limit=5)
                if not matches:
                    errors.append(f"{site.key}: no search results")
                    continue
                wanted = (title_hint or query).replace(" ", "")
                best = _pick_best_candidate(matches, wanted)
                if best is None:
                    errors.append(f"{site.key}: no exact title match in {[m['title'] for m in matches]}")
                    continue
                resolved_path = best["book_path"]
                resolved_title = best["title"]
            raw_dir = raw_root / f"{site.key}-{resolved_path.strip('/').replace('/', '-')}"
            report = fetch_book(
                site,
                resolved_path,
                raw_dir,
                workers=workers,
                max_chapters=max_chapters,
            )
            if report.failed:
                raise RuntimeError(
                    f"mirror {site.key} delivered an incomplete book: {len(report.failed)} chapters failed"
                )
            book = load_mirror_raw(
                raw_dir,
                source_locator=f"mirror://{site.key}{resolved_path}",
                site=site,
                book_path=resolved_path,
                title=resolved_title,
            )
            return book, report
        except Exception as exc:  # noqa: BLE001 - try the next mirror
            errors.append(f"{site.key}: {exc}")
            continue
    raise RuntimeError("All mirror sites failed: " + "; ".join(errors))
