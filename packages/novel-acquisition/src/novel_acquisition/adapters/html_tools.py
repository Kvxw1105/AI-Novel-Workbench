from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
    "td", "th", "tr", "ul",
}
_SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas", "template"}
_CONTENT_HINT = re.compile(r"(?:chapter|content|article|read|text|novel|正文|章节)", re.I)
_NOISE_HINT = re.compile(r"(?:nav|menu|footer|header|comment|recommend|sidebar|广告|目录)", re.I)


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._title_depth = 0
        self._preferred_depth = 0
        self._noise_depth = 0
        self._all: list[str] = []
        self._preferred: list[str] = []
        self._title: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_map = {k.lower(): (v or "") for k, v in attrs}
        marker = " ".join((attrs_map.get("id", ""), attrs_map.get("class", ""), tag))
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._title_depth += 1
        if tag in {"article", "main"} or _CONTENT_HINT.search(marker):
            self._preferred_depth += 1
        if _NOISE_HINT.search(marker):
            self._noise_depth += 1
        if tag in _BLOCK_TAGS:
            self._append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        if tag in _BLOCK_TAGS:
            self._append("\n")
        if self._noise_depth and tag in _BLOCK_TAGS:
            self._noise_depth -= 1
        if self._preferred_depth and tag in {"article", "main", "div", "section"}:
            self._preferred_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        text = html.unescape(data)
        if self._title_depth:
            self._title.append(text)
        self._all.append(text)
        if self._preferred_depth and not self._noise_depth:
            self._preferred.append(text)

    def _append(self, value: str) -> None:
        self._all.append(value)
        if self._preferred_depth and not self._noise_depth:
            self._preferred.append(value)

    @property
    def title(self) -> str:
        return normalize_inline(" ".join(self._title))

    @property
    def text(self) -> str:
        preferred = normalize_text("".join(self._preferred))
        all_text = normalize_text("".join(self._all))
        return preferred if len(preferred) >= 20 else all_text


def normalize_inline(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_text(value: str) -> str:
    value = value.replace("\u3000", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for raw in value.splitlines():
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if line:
            lines.append(line)
    return "\n\n".join(lines).strip()


def extract_html(raw: bytes, fallback_title: str) -> tuple[str, str]:
    decoded = raw.decode("utf-8", errors="replace")
    parser = TextExtractor()
    parser.feed(decoded)
    parser.close()
    title = parser.title or fallback_title
    return title, parser.text


def strip_title_prefix(text: str, title: str) -> str:
    lines = [line for line in text.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines:
        first = normalize_inline(lines[0].lstrip("#").strip())
        normalized_title = normalize_inline(title)
        if first == normalized_title:
            lines.pop(0)
            while lines and not lines[0].strip():
                lines.pop(0)
    return "\n\n".join(line.strip() for line in lines if line.strip()).strip()
