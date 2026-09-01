"""Free ebook sources: Project Gutenberg and Libgen with mirror failover.

Two acquisition channels share one candidate contract:

- ``gb://<id>``  — Project Gutenberg. Stable, legal, full-text public-domain
  books. Searches via the OPDS Atom feed and downloads EPUB/TXT.
- ``libgen://<mirror>/<md5>`` — Library Genesis (classic HTML mirrors only).
  Aggregated offline library; mirrors drift, so every search probes all
  configured mirrors and the download follows redirect chains across file
  servers. Marked as an unstable source by design.
"""

from __future__ import annotations

import html as html_module
import os
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"}

GUTENBERG_BASE = "https://www.gutenberg.org"
# Overseas sources: mirror domains drift constantly, every probe picks a live one.
ANNA_MIRRORS = [
    "https://annas-archive.org",
    "https://annas-archive.se",
    "https://annas-archive.li",
    "https://annas-archive.gs",
    "https://annas-archive.nz",
]
LIBGEN_MIRRORS = [
    "https://libgen.rs",
    "https://libgen.is",
    "https://libgen.st",
    "https://libgen.li",
    "https://gen.lib.rus.ec",
]
# File servers used by libgen classics; domains drift, follow redirects anyway.
LIBGEN_FILE_MIRRORS = [
    "https://libgen.lc",
    "https://download.library.lol",
    "https://cdn1.libgen.gs",
]

GROUP_GLOBAL = "global"      # reachable without overseas network routes
GROUP_OVERSEAS = "overseas"  # needs overseas network or a working mirror

_GROUP_LABELS = {GROUP_GLOBAL: "国内/直连可用", GROUP_OVERSEAS: "海外网络（可用镜像）"}


@dataclass(frozen=True)
class EbookCandidate:
    source: str
    source_id: str
    title: str
    author: str = ""
    formats: list[str] = field(default_factory=list)
    size: str = ""
    mirror: str = ""
    url: str = ""
    locator: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "source_id": self.source_id,
            "title": self.title,
            "author": self.author,
            "formats": list(self.formats),
            "size": self.size,
            "mirror": self.mirror,
            "url": self.url,
            "locator": self.locator,
        }


def _session(referer: str = "") -> requests.Session:
    session = requests.Session()
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    session.headers.update(headers)
    return session


def _get_bytes(
    session: requests.Session,
    url: str,
    *,
    tries: int = 3,
    timeout: float = 60.0,
    follow_redirects: bool = True,
) -> tuple[bytes, str]:
    last = ""
    for attempt in range(tries):
        try:
            response = session.get(
                url,
                timeout=timeout,
                allow_redirects=follow_redirects,
                stream=True,
            )
            if response.status_code == 200 and len(response.content) > 0:
                return response.content, response.headers.get("Content-Type", "")
            last = f"HTTP {response.status_code} ({len(response.content)} bytes)"
        except Exception as exc:  # noqa: BLE001 - network failures are runtime conditions
            last = str(exc)
        if attempt < tries - 1:
            time.sleep(0.5 + attempt)
    raise RuntimeError(f"failed to download {url}: {last}")


class EbookSource(ABC):
    name: str
    group: str = GROUP_GLOBAL
    display_name: str = ""

    @abstractmethod
    def search(self, query: str, *, limit: int, timeout: float) -> list[EbookCandidate]:
        raise NotImplementedError

    def mirror_bases(self) -> list[str]:
        """Base URLs to probe; the live one is used at runtime."""
        return []

    @abstractmethod
    def download(self, candidate: EbookCandidate, *, format_name: str) -> tuple[bytes, str]:
        raise NotImplementedError


class GutenbergSource(EbookSource):
    name = "gutenberg"
    group = GROUP_GLOBAL
    display_name = "Project Gutenberg"

    def mirror_bases(self) -> list[str]:
        return [GUTENBERG_BASE]

    def search(self, query: str, *, limit: int = 10, timeout: float = 30.0) -> list[EbookCandidate]:
        session = _session(GUTENBERG_BASE + "/")
        url = f"{GUTENBERG_BASE}/ebooks/search.opds/?query={requests.utils.quote(query)}"
        from xml.etree import ElementTree

        page = _get_bytes(session, url, timeout=timeout)[0].decode("utf-8", errors="replace")
        root = ElementTree.fromstring(page)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        results: list[EbookCandidate] = []
        for entry in root.findall("a:entry", ns):
            entry_id = entry.findtext("a:id", "", ns)
            match = re.search(r"/ebooks/([0-9]+)\.opds$", entry_id)
            if not match:
                continue
            book_id = match.group(1)
            title = html_module.unescape(entry.findtext("a:title", "", ns)).strip()
            author = ""
            for author_elem in entry.findall(".//a:author", ns):
                name = author_elem.findtext("a:name", "", ns).strip()
                if name:
                    author = name
                    break
            results.append(
                EbookCandidate(
                    source=self.name,
                    source_id=book_id,
                    title=title,
                    author=author,
                    formats=["epub", "txt"],
                    url=f"{GUTENBERG_BASE}/ebooks/{book_id}",
                    locator=f"gb://{book_id}",
                )
            )
            if len(results) >= max(1, limit):
                break
        return results

    def download(self, candidate: EbookCandidate, *, format_name: str) -> tuple[bytes, str]:
        session = _session(GUTENBERG_BASE + "/")
        if format_name == "txt":
            url = f"{GUTENBERG_BASE}/cache/epub/{candidate.source_id}/pg{candidate.source_id}.txt"
        else:
            url = f"{GUTENBERG_BASE}/ebooks/{candidate.source_id}.epub.noimages"
        data, content_type = _get_bytes(session, url)
        if content_type and content_type not in {"application/octet-stream", "text/html"}:
            return data, content_type
        return data, "application/epub+zip" if "epub" in url else "text/plain"


_LIBGEN_ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S)
_LIBGEN_TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_LIBGEN_MD5_RE = re.compile(r"md5=([A-Fa-f0-9]{32})")
_LIBGEN_MIRROR_LINK_RE = re.compile(r'href="(https?://[^"]+(?:ads\.php|main/[^"]+)\?md5=[A-Fa-f0-9]{32})"')

_CELL_TAG_RE = re.compile(r"<[^>]+>")


def _cell_text(raw: str) -> str:
    return html_module.unescape(_CELL_TAG_RE.sub("", raw)).strip()


def _looks_like_html(data: bytes, content_type: str) -> bool:
    if "html" in content_type.lower():
        return True
    head = data[:512].lstrip()
    return head.startswith(b"<!DOCTYPE") or head.startswith(b"<html") or head.startswith(b"<head")


class LibgenSource(EbookSource):
    name = "libgen"
    group = GROUP_OVERSEAS
    display_name = "Library Genesis"

    def mirror_bases(self) -> list[str]:
        return list(self.mirror_bases_list)

    def __init__(self, mirrors: list[str] | None = None, file_mirrors: list[str] | None = None) -> None:
        self.mirror_bases_list = mirrors or list(LIBGEN_MIRRORS)
        self.file_mirrors = file_mirrors or list(LIBGEN_FILE_MIRRORS)

    def _live_mirror(self, timeout: float = 8.0) -> str | None:
        for base in self.mirror_bases_list:
            try:
                response = _session().get(base + "/", timeout=timeout)
                if response.status_code == 200 and len(response.text) > 50:
                    return base
            except Exception:  # noqa: BLE001
                continue
        return None

    def search(self, query: str, *, limit: int = 10, timeout: float = 30.0) -> list[EbookCandidate]:
        base = self._live_mirror()
        if base is None:
            raise RuntimeError(
                "No live Libgen mirror reached; tried: " + ", ".join(self.mirror_bases_list)
            )
        session = _session(base + "/")
        page = ""
        search_errors: list[str] = []
        for path in ("/search.php?req={q}&column=def", "/index.php?req={q}"):
            url = base + path.format(q=requests.utils.quote(query))
            try:
                page = _get_bytes(session, url, timeout=timeout)[0].decode("utf-8", errors="replace")
                break
            except Exception as exc:  # noqa: BLE001 - try the next search route
                search_errors.append(f"{url}: {exc}")
        if not page:
            raise RuntimeError(
                f"No searchable Libgen route on {base}: " + "; ".join(search_errors[:3])
            )

        results: list[EbookCandidate] = []
        for row in _LIBGEN_ROW_RE.findall(page):
            md5_match = _LIBGEN_MD5_RE.search(row)
            if not md5_match:
                continue
            md5 = md5_match.group(1).lower()
            cells = [_cell_text(cell) for cell in _LIBGEN_TD_RE.findall(row)]
            title, author = _row_title_and_author(row)
            if not title:
                # Fallback to classic column order: # | Author | Title | Publisher | ...
                title = cells[2] if len(cells) > 2 and cells[2] else ""
            if not title:
                continue
            if not author and len(cells) > 1 and not cells[1].isdigit():
                author = cells[1]
            edition_match = re.search(r'href="(edition\.php\?id=\d+)"', row)
            detail_url = (
                f"{base}/{edition_match.group(1)}" if edition_match
                else f"{base}/book/index.php?md5={md5}"
            )
            mirror_link = _LIBGEN_MIRROR_LINK_RE.search(row)
            download_url = mirror_link.group(1) if mirror_link else ""
            results.append(
                EbookCandidate(
                    source=self.name,
                    source_id=md5,
                    title=title,
                    author=author,
                    formats=["epub", "pdf", "mobi", "txt"],
                    size="",
                    mirror=base,
                    url=detail_url,
                    locator=f"libgen://{urlparse(base).netloc}/{md5}",
                )
            )
            if len(results) >= max(1, limit):
                break
        if not results:
            raise RuntimeError(f"Libgen returned no results for {query!r} on {base}")
        return results

    def download(self, candidate: EbookCandidate, *, format_name: str) -> tuple[bytes, str]:
        md5 = candidate.source_id
        session = _session(candidate.mirror + "/")
        errors: list[str] = []
        attempted = False
        attempted_bases = [candidate.mirror] + self.file_mirrors
        for base in attempted_bases:
            for path in (
                f"{base}/get.php?md5={md5}",
                f"{base}/ads.php?md5={md5}",
            ):
                attempted = True
                try:
                    data, content_type = _get_bytes(session, path, timeout=90.0)
                    if data and not _looks_like_html(data, content_type):
                        return data, content_type
                    errors.append(f"{path}: returned an HTML page, not a file ({len(data)} bytes)")
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{path}: {exc}")
                if len(errors) >= 4:
                    break
        hint = (
            "The live Libgen mirror guards downloads behind an interactive session. "
            "In an environment where the classic mirrors (libgen.rs/is/st) are reachable "
            "they download directly; otherwise fetch manually."
        )
        raise RuntimeError(f"Libgen download failed for {md5}: " + "; ".join(errors[:3]) + f" | {hint}")


_ANNA_ORDERED_RE = re.compile(r"https?://(?:[^/\s]+/)+md5/([A-Fa-f0-9]{32})", re.I)
_ANNA_H3_RE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_A_RE = re.compile(r'<a[^>]*>(.*?)</a>', re.S)
_EDITION_A_RE = re.compile(
    r'<a[^>]*title="([^"]*)"[^>]*href="[^"]*edition\.php[^"]*"[^>]*>(.*?)</a>', re.S
)
_BOOKINDEX_A_RE = re.compile(
    r'<a[^>]*href="[^"]*book/index\.php[^"]*"[^>]*>(.*?)</a>', re.S
)

_OPERATOR_TEXTS = {"1", "2", "3", "4", "5", "b", "book", "down", "get", "x"}


def _row_title_and_author(row: str) -> tuple[str, str]:
    """Libgen classic and .li variants differ in column order.

    Classic: author link then title link, both pointing at md5 pages.
    .li: the title is the first cell's edition.php anchor, author is inside its
    title attribute as 'author - title (publisher)'.
    """
    title = ""
    author = ""
    edition = _EDITION_A_RE.search(row)
    if edition:
        raw_title = re.sub(r"<[^>]+>", "", edition.group(2)).strip()
        title = html_module.unescape(raw_title).strip()
        attr = edition.group(1)
        author_match = re.search(
            r"([^<>\s;:]{1,60})\s*-\s*[^<>()]{1,80}(?:\([^)]*\))?\s*$", attr
        )
        if author_match:
            author = html_module.unescape(author_match.group(1).strip())
    if not title:
        # Classic layout: author link then title link, both md5 links.
        index_links = _BOOKINDEX_A_RE.findall(row)
        if index_links:
            raw = index_links[1] if len(index_links) >= 2 else index_links[0]
            title = _cell_text(raw)
    if not title:
        for anchor in _A_RE.findall(row):
            text = _cell_text(anchor)
            if text and text.lower() not in _OPERATOR_TEXTS and not text.isdigit():
                title = text
                break
    return title, author


class AnnaArchiveSource(EbookSource):
    """Anna's Archive: search via the public HTML page; download through the
    mirror links exposed on each detail page (libgen-family md5 direct links).
    No token reverse-engineering: if a mirror link is unavailable the source
    reports clearly instead of pretending success."""

    name = "annas"
    group = GROUP_OVERSEAS
    display_name = "Anna's Archive"

    def __init__(self, mirrors: list[str] | None = None) -> None:
        self.mirror_bases_list = mirrors or list(ANNA_MIRRORS)

    def mirror_bases(self) -> list[str]:
        return list(self.mirror_bases_list)

    def _live_base(self, timeout: float = 8.0) -> str | None:
        for base in self.mirror_bases_list:
            try:
                response = _session().get(base + "/", timeout=timeout)
                if response.status_code == 200 and len(response.text) > 50:
                    return base
            except Exception:  # noqa: BLE001
                continue
        return None

    def search(self, query: str, *, limit: int = 10, timeout: float = 30.0) -> list[EbookCandidate]:
        base = self._live_base()
        if base is None:
            raise RuntimeError(
                "No live Anna's Archive mirror reached; tried: " + ", ".join(self.mirror_bases_list)
            )
        session = _session(base + "/")
        page = _get_bytes(
            session,
            f"{base}/search?q={requests.utils.quote(query)}",
            timeout=timeout,
        )[0].decode("utf-8", errors="replace")

        results: list[EbookCandidate] = []
        seen: set[str] = set()
        for md5 in _ANNA_ORDERED_RE.findall(page):
            md5 = md5.lower()
            if md5 in seen:
                continue
            seen.add(md5)
            results.append(
                EbookCandidate(
                    source=self.name,
                    source_id=md5,
                    title=query,
                    formats=["epub", "pdf", "mobi", "txt"],
                    mirror=base,
                    url=f"{base}/md5/{md5}",
                    locator=f"libgen://{urlparse(base).netloc}/{md5}",
                )
            )
            if len(results) >= max(1, limit):
                break
        if not results:
            raise RuntimeError(f"Anna's Archive returned no results for {query!r} on {base}")
        return results

    def download(self, candidate: EbookCandidate, *, format_name: str) -> tuple[bytes, str]:
        # Reuse the libgen file-server download path; the md5 is source-agnostic.
        return LibgenSource(mirrors=[], file_mirrors=list(LIBGEN_FILE_MIRRORS)).download(
            candidate, format_name=format_name
        )


class ZLibrarySource(EbookSource):
    """Z-Library: account-driven, so it is an opt-in source. Configure your
    personal domain and login cookie via ZLIB_DOMAIN and ZLIB_COOKIE; without
    them the source errors clearly. Account risk is the user's decision."""

    name = "zlib"
    group = GROUP_OVERSEAS
    display_name = "Z-Library"

    def __init__(self, domain: str = "", cookie: str = "") -> None:
        self.domain = (domain or os.environ.get("ZLIB_DOMAIN", "")).strip().rstrip("/")
        cookie = cookie or os.environ.get("ZLIB_COOKIE", "")
        self.cookies: dict[str, str] = {}
        for part in cookie.split(";"):
            if "=" in part:
                key, _, value = part.strip().partition("=")
                if key:
                    self.cookies[key.strip()] = value.strip()

    def mirror_bases(self) -> list[str]:
        return [self.domain] if self.domain else []

    def _require_config(self) -> None:
        if not self.domain:
            raise RuntimeError(
                "Z-Library is an opt-in account source: set ZLIB_DOMAIN (your personal "
                "z-library domain) and ZLIB_COOKIE (login cookie) to enable it"
            )

    def search(self, query: str, *, limit: int = 10, timeout: float = 30.0) -> list[EbookCandidate]:
        self._require_config()
        session = _session(self.domain + "/")
        session.cookies.update(self.cookies)
        page = _get_bytes(
            session,
            f"{self.domain}/s/{requests.utils.quote(query)}?mode=books",
            timeout=timeout,
        )[0].decode("utf-8", errors="replace")
        results: list[EbookCandidate] = []
        for match in re.finditer(r'href="(/b/\d+)"[^>]*>(?:<[^>]+>)*?([^<]{1,120})', page):
            book_path = match.group(1)
            title = html_module.unescape(match.group(2)).strip()
            if not title or title.lower() in {"books", "download"}:
                continue
            book_id = book_path.rsplit("/", 1)[-1]
            results.append(
                EbookCandidate(
                    source=self.name,
                    source_id=book_id,
                    title=title,
                    formats=["epub", "pdf", "mobi", "txt"],
                    mirror=self.domain,
                    url=f"{self.domain}{book_path}",
                    locator=f"zlib://{book_id}",
                )
            )
            if len(results) >= max(1, limit):
                break
        if not results:
            raise RuntimeError(f"Z-Library returned no results for {query!r} (check ZLIB_DOMAIN/ZLIB_COOKIE)")
        return results

    def download(self, candidate: EbookCandidate, *, format_name: str) -> tuple[bytes, str]:
        self._require_config()
        session = _session(self.domain + "/")
        session.cookies.update(self.cookies)
        detail = _get_bytes(
            session, f"{self.domain}/b/{candidate.source_id}", timeout=120.0
        )[0].decode("utf-8", errors="replace")
        match = re.search(r'href="(/d/[^"]+)"[^>]*>Download', detail)
        if not match:
            raise RuntimeError(f"Z-Library download link not found for book {candidate.source_id}")
        return _get_bytes(session, self.domain + match.group(1))


SOURCES: dict[str, EbookSource] = {
    "gutenberg": GutenbergSource(),
    "libgen": LibgenSource(),
    "annas": AnnaArchiveSource(),
    "zlib": ZLibrarySource(),
}


def get_ebook_source(name: str) -> EbookSource:
    """Resolve a source by key through the module registry (patchable in tests)."""
    return SOURCES[name]


def search_ebooks(
    query: str,
    *,
    sources: list[str] | None = None,
    groups: list[str] | None = None,
    limit: int = 10,
    timeout: float = 30.0,
) -> dict[str, Any]:
    query = query.strip()
    if not query:
        raise ValueError("Search query cannot be empty")
    requested = [sources] if isinstance(sources, str) else (sources or list(SOURCES))
    wanted_groups = set(groups or ())
    results: list[EbookCandidate] = []
    errors: list[dict[str, str]] = []
    for name in requested:
        source = SOURCES.get(name)
        if source is None:
            errors.append({"source": name, "error": f"unknown ebook source: {name}"})
            continue
        if wanted_groups and source.group not in wanted_groups:
            continue
        try:
            results.extend(source.search(query, limit=max(1, limit), timeout=max(5.0, timeout)))
        except Exception as exc:  # noqa: BLE001 - one dead source must not kill the query
            errors.append({"source": name, "group": source.group, "error": str(exc)})
    return {
        "query": query,
        "result_count": len(results),
        "results": [item.to_dict() for item in results],
        "errors": errors,
    }


def ebook_sources_status(*, timeout: float = 8.0) -> list[dict[str, Any]]:
    """Probe every ebook source group for the doctor report."""
    report: list[dict[str, Any]] = []
    for name, source in SOURCES.items():
        bases = source.mirror_bases()
        entries: list[dict[str, Any]] = []
        for base in bases:
            try:
                response = _session().get(base + "/", timeout=timeout)
                alive = response.status_code == 200 and len(response.text) > 100
                entries.append({"mirror": base, "alive": alive, "http_status": response.status_code})
            except Exception as exc:  # noqa: BLE001
                entries.append({"mirror": base, "alive": False, "http_status": None, "error": str(exc)})
        report.append(
            {
                "source": name,
                "display_name": source.display_name or name,
                "group": source.group,
                "group_label": _GROUP_LABELS.get(source.group, source.group),
                "mirrors": entries,
                "configured": bool(bases),
            }
        )
    return report


def parse_ebook_locator(source: str) -> tuple[str, str, dict[str, str]]:
    """Resolve gb://, libgen://, or file paths into (kind, key, extra)."""
    if source.startswith("gb://") or source.startswith("gutenberg://"):
        book_id = unquote(source.split("://", 1)[1]).strip()
        return "gutenberg", book_id, {}
    if source.startswith("libgen://"):
        parsed = urlparse(source)
        return "libgen", parsed.path.strip("/").lower(), {"mirror": parsed.netloc}
    return "file", source, {}