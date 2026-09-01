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

    @abstractmethod
    def search(self, query: str, *, limit: int, timeout: float) -> list[EbookCandidate]:
        raise NotImplementedError

    @abstractmethod
    def download(self, candidate: EbookCandidate, *, format_name: str) -> tuple[bytes, str]:
        raise NotImplementedError


class GutenbergSource(EbookSource):
    name = "gutenberg"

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


class LibgenSource(EbookSource):
    name = "libgen"

    def __init__(self, mirrors: list[str] | None = None, file_mirrors: list[str] | None = None) -> None:
        self.mirrors = mirrors or list(LIBGEN_MIRRORS)
        self.file_mirrors = file_mirrors or list(LIBGEN_FILE_MIRRORS)

    def _live_mirror(self, timeout: float = 8.0) -> str | None:
        for base in self.mirrors:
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
                "No live Libgen mirror reached; tried: " + ", ".join(self.mirrors)
            )
        session = _session(base + "/")
        page = _get_bytes(
            session,
            f"{base}/search.php?req={requests.utils.quote(query)}&column=def",
            timeout=timeout,
        )[0].decode("utf-8", errors="replace")

        results: list[EbookCandidate] = []
        for row in _LIBGEN_ROW_RE.findall(page):
            md5_match = _LIBGEN_MD5_RE.search(row)
            if not md5_match:
                continue
            md5 = md5_match.group(1).lower()
            cells = [_cell_text(cell) for cell in _LIBGEN_TD_RE.findall(row)]
            title = cells[2] if len(cells) > 2 and cells[2] else ""
            # Libgen classic column order: # | Author | Title | Publisher | ...
            author = cells[1] if len(cells) > 1 and not cells[1].isdigit() else ""
            if not title:
                continue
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
                    url=f"{base}/book/index.php?md5={md5}",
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
        attempted_bases = [candidate.mirror] + self.file_mirrors
        for base in attempted_bases:
            for path in (
                f"{base}/get.php?md5={md5}",
                f"{base}/ads.php?md5={md5}",
            ):
                try:
                    data, content_type = _get_bytes(session, path, timeout=90.0)
                    if data and data[:2] != b"<<":
                        return data, content_type
                    errors.append(f"{path}: empty or html error page")
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{path}: {exc}")
                if len(errors) >= 2:
                    break
        raise RuntimeError(
            f"Libgen download failed for {md5}: " + "; ".join(errors[:4])
        )


SOURCES: dict[str, EbookSource] = {
    "gutenberg": GutenbergSource(),
    "libgen": LibgenSource(),
}


def get_ebook_source(name: str) -> EbookSource:
    """Resolve a source by key through the module registry (patchable in tests)."""
    return SOURCES[name]


def search_ebooks(
    query: str,
    *,
    sources: list[str] | None = None,
    limit: int = 10,
    timeout: float = 30.0,
) -> dict[str, Any]:
    query = query.strip()
    if not query:
        raise ValueError("Search query cannot be empty")
    selected = [sources] if isinstance(sources, str) else (sources or list(SOURCES))
    results: list[EbookCandidate] = []
    errors: list[dict[str, str]] = []
    for name in selected:
        source = SOURCES.get(name)
        if source is None:
            errors.append({"source": name, "error": f"unknown ebook source: {name}"})
            continue
        try:
            results.extend(source.search(query, limit=max(1, limit), timeout=max(5.0, timeout)))
        except Exception as exc:  # noqa: BLE001 - one dead source must not kill the query
            errors.append({"source": name, "error": str(exc)})
    return {
        "query": query,
        "result_count": len(results),
        "results": [item.to_dict() for item in results],
        "errors": errors,
    }


def parse_ebook_locator(source: str) -> tuple[str, str, dict[str, str]]:
    """Resolve gb://, libgen://, or file paths into (kind, key, extra)."""
    if source.startswith("gb://") or source.startswith("gutenberg://"):
        book_id = unquote(source.split("://", 1)[1]).strip()
        return "gutenberg", book_id, {}
    if source.startswith("libgen://"):
        parsed = urlparse(source)
        return "libgen", parsed.path.strip("/").lower(), {"mirror": parsed.netloc}
    return "file", source, {}