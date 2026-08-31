from __future__ import annotations

from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .base import AcquisitionAdapter, AdapterBook, RawChapter
from .html_tools import extract_html, strip_title_prefix


class GenericWebPageAdapter(AcquisitionAdapter):
    name = "generic-web-page"

    def __init__(self, timeout: float = 20.0, user_agent: str | None = None) -> None:
        self.timeout = timeout
        self.user_agent = user_agent or "NovelAcquisitionCore/0.1 (+local research tool)"

    def can_handle(self, source: str) -> bool:
        parsed = urlparse(source)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    def acquire(self, source: str) -> AdapterBook:
        request = Request(source, headers={"User-Agent": self.user_agent})
        with urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - explicit user-provided URL
            raw = response.read()
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "")
        if "html" not in content_type.lower() and not final_url.lower().endswith((".html", ".htm", "/")):
            raise ValueError(f"Generic web adapter expected HTML but received: {content_type or 'unknown'}")
        title, text = extract_html(raw, final_url)
        text = strip_title_prefix(text, title)
        if not text:
            raise ValueError("No readable text could be extracted from the page")
        return AdapterBook(
            title=title,
            author=None,
            source_locator=final_url,
            chapters=[
                RawChapter(
                    index=1,
                    title=title,
                    raw_bytes=raw,
                    raw_extension="html",
                    text=text,
                    locator=final_url,
                )
            ],
        )
