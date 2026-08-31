from __future__ import annotations

import io
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import unquote, urlparse

from .base import AcquisitionAdapter, AdapterBook, RawAsset, RawChapter, path_like

_SPIRIT_SCHEME = "spirit"
_BOOK_INFO_NAME = "book_info.raw.json"
_CHAPTER_DB_NAME = "chapter.raw.sqlite"
_SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]+$")


def _parse_spirit_locator(source: str) -> tuple[str, str]:
    parsed = urlparse(source)
    if parsed.scheme != _SPIRIT_SCHEME:
        raise ValueError(f"Expected spirit:// locator, got: {source}")
    site = unquote(parsed.netloc).strip()
    book_id = unquote(parsed.path.strip("/")).strip()
    if not site or not book_id:
        raise ValueError("Spirit locator must be spirit://<site>/<book_id>")
    if not _SAFE_ID.fullmatch(site) or not _SAFE_ID.fullmatch(book_id):
        raise ValueError("Spirit site/book_id contains unsupported characters")
    return site, book_id


def _infer_site_book(raw_book_dir: Path) -> tuple[str, str]:
    raw_book_dir = raw_book_dir.resolve()
    if raw_book_dir.parent.name and raw_book_dir.name:
        return raw_book_dir.parent.name, raw_book_dir.name
    raise ValueError(f"Cannot infer site/book id from: {raw_book_dir}")


def _looks_like_spirit_cache(path: Path) -> bool:
    return path.is_dir() and (path / _BOOK_INFO_NAME).is_file() and (path / _CHAPTER_DB_NAME).is_file()


def _load_book_info(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid Spirit book metadata JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"Spirit book metadata must be an object: {path}")
    return payload


def _chapter_plan(book_info: dict) -> list[dict]:
    plan: list[dict] = []
    volumes = book_info.get("volumes", [])
    if not isinstance(volumes, list):
        return plan
    for volume_index, volume in enumerate(volumes, start=1):
        if not isinstance(volume, dict):
            continue
        volume_name = str(volume.get("volume_name") or f"volume-{volume_index}")
        chapters = volume.get("chapters", [])
        if not isinstance(chapters, list):
            continue
        for chapter in chapters:
            if not isinstance(chapter, dict):
                continue
            chapter_id = str(chapter.get("chapterId") or "").strip()
            if not chapter_id:
                continue
            plan.append(
                {
                    "id": chapter_id,
                    "title": str(chapter.get("title") or chapter_id),
                    "url": str(chapter.get("url") or ""),
                    "volume": volume_name,
                    "accessible": chapter.get("accessible", True) is not False,
                }
            )
    return plan


def _load_chapter_rows(db_path: Path) -> dict[str, dict]:
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise ValueError(f"Cannot open Spirit chapter database: {db_path}") from exc
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT id, title, content, need_refetch, extra FROM chapters").fetchall()
    except sqlite3.Error as exc:
        raise ValueError(f"Unexpected Spirit chapter database schema: {db_path}") from exc
    finally:
        conn.close()

    out: dict[str, dict] = {}
    for row in rows:
        extra_raw = row["extra"] or "{}"
        try:
            extra = json.loads(extra_raw)
        except json.JSONDecodeError:
            extra = {}
        out[str(row["id"])] = {
            "id": str(row["id"]),
            "title": str(row["title"]),
            "content": str(row["content"]),
            "need_refetch": bool(row["need_refetch"]),
            "extra": extra if isinstance(extra, dict) else {},
        }
    return out


def _debug_dir_for_cache(raw_book_dir: Path, site: str) -> Path | None:
    # Expected upstream layout: <workspace>/raw_data/<site>/<book_id>
    try:
        workspace = raw_book_dir.parents[2]
    except IndexError:
        return None
    candidate = workspace / "debug" / site
    return candidate if candidate.is_dir() else None


def _raw_pages(debug_dir: Path | None, book_id: str, chapter_id: str) -> list[Path]:
    if debug_dir is None:
        return []
    pattern = f"{book_id}_{chapter_id}_*.html"
    pages = list(debug_dir.glob(pattern))
    pages.extend((debug_dir / "html").glob(pattern))
    return sorted(pages, key=lambda p: p.name)


def _zip_pages(paths: list[Path]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index, path in enumerate(paths):
            info = zipfile.ZipInfo(filename=f"page-{index:04d}.html")
            info.date_time = (1980, 1, 1, 0, 0, 0)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, path.read_bytes())
    return buffer.getvalue()


def _chapter_raw(row: dict, debug_dir: Path | None, book_id: str, chapter_id: str) -> tuple[bytes, str, str]:
    pages = _raw_pages(debug_dir, book_id, chapter_id)
    if len(pages) == 1:
        return pages[0].read_bytes(), "html", str(pages[0])
    if len(pages) > 1:
        return _zip_pages(pages), "zip", str(debug_dir)

    snapshot = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return snapshot, "json", f"sqlite:{chapter_id}"


def _spirit_run_manifest(raw_book_dir: Path) -> Path | None:
    candidate = raw_book_dir.parents[2] / "spirit-run.json"
    return candidate if candidate.is_file() else None


def _existing_upstream_exports(run_manifest: Path | None) -> dict[str, list[str]]:
    if run_manifest is None:
        return {}
    try:
        payload = json.loads(run_manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    raw_exports = payload.get("exports")
    if not isinstance(raw_exports, dict):
        return {}
    exports: dict[str, list[str]] = {}
    for format_name, raw_paths in raw_exports.items():
        if not isinstance(raw_paths, list):
            continue
        paths = []
        for raw_path in raw_paths:
            path = Path(str(raw_path))
            if path.is_absolute() and path.is_file():
                paths.append(str(path))
        if paths:
            exports[str(format_name)] = paths
    return exports


def load_spirit_cache(
    raw_book_dir: Path,
    *,
    source_locator: str | None = None,
    site: str | None = None,
    book_id: str | None = None,
) -> AdapterBook:
    raw_book_dir = raw_book_dir.resolve()
    if not _looks_like_spirit_cache(raw_book_dir):
        raise ValueError(
            f"Not a Spirit cache book directory; expected {_BOOK_INFO_NAME} and {_CHAPTER_DB_NAME}: {raw_book_dir}"
        )

    inferred_site, inferred_book_id = _infer_site_book(raw_book_dir)
    site = site or inferred_site
    book_id = book_id or inferred_book_id

    info_path = raw_book_dir / _BOOK_INFO_NAME
    db_path = raw_book_dir / _CHAPTER_DB_NAME
    book_info = _load_book_info(info_path)
    rows = _load_chapter_rows(db_path)
    plan = _chapter_plan(book_info)
    if not plan:
        raise ValueError(f"Spirit metadata contains no chapter plan: {info_path}")

    inaccessible = [item["id"] for item in plan if not item["accessible"]]
    if inaccessible:
        preview = ", ".join(inaccessible[:5])
        suffix = "..." if len(inaccessible) > 5 else ""
        raise ValueError(
            f"Spirit cache cannot satisfy complete-book acceptance: {len(inaccessible)} chapters are marked inaccessible: {preview}{suffix}"
        )

    missing = [item["id"] for item in plan if item["id"] not in rows]
    if missing:
        preview = ", ".join(missing[:5])
        suffix = "..." if len(missing) > 5 else ""
        raise ValueError(
            f"Spirit cache is incomplete: {len(missing)} planned chapters are missing from {_CHAPTER_DB_NAME}: {preview}{suffix}"
        )

    dirty = [item["id"] for item in plan if rows[item["id"]].get("need_refetch")]
    if dirty:
        preview = ", ".join(dirty[:5])
        suffix = "..." if len(dirty) > 5 else ""
        raise ValueError(
            f"Spirit cache is not stable enough to normalize: {len(dirty)} chapters are marked need_refetch: {preview}{suffix}"
        )

    empty = [item["id"] for item in plan if not rows[item["id"]].get("content", "").strip()]
    if empty:
        preview = ", ".join(empty[:5])
        suffix = "..." if len(empty) > 5 else ""
        raise ValueError(
            f"Spirit cache contains {len(empty)} empty chapters: {preview}{suffix}"
        )

    debug_dir = _debug_dir_for_cache(raw_book_dir, site)
    chapters: list[RawChapter] = []
    html_backed = 0
    for index, item in enumerate(plan, start=1):
        row = rows[item["id"]]
        raw_bytes, raw_extension, raw_locator = _chapter_raw(row, debug_dir, book_id, item["id"])
        if raw_extension in {"html", "zip"}:
            html_backed += 1
        title = row["title"] or item["title"]
        locator = item["url"] or raw_locator
        chapters.append(
            RawChapter(
                index=index,
                title=title,
                raw_bytes=raw_bytes,
                raw_extension=raw_extension,
                text=row["content"].strip(),
                locator=locator,
                source_id=item["id"],
                metadata={"volume": item["volume"]},
            )
        )

    title = str(book_info.get("book_name") or book_info.get("title") or book_id)
    author = str(book_info.get("author") or "").strip() or None
    fidelity = "upstream-saved-html" if html_backed == len(chapters) else "upstream-parsed-cache"
    raw_assets = [
        RawAsset(
            name="spirit-book-info",
            raw_bytes=info_path.read_bytes(),
            raw_extension="json",
            locator=str(info_path),
        )
    ]
    full_info_path = raw_book_dir / "book_info.full.raw.json"
    if full_info_path.is_file():
        raw_assets.append(
            RawAsset(
                name="spirit-full-book-info",
                raw_bytes=full_info_path.read_bytes(),
                raw_extension="json",
                locator=str(full_info_path),
            )
        )

    run_manifest = _spirit_run_manifest(raw_book_dir)
    if run_manifest and run_manifest.is_file():
        raw_assets.append(
            RawAsset(
                name="spirit-run-manifest",
                raw_bytes=run_manifest.read_bytes(),
                raw_extension="json",
                locator=str(run_manifest),
            )
        )

    return AdapterBook(
        title=title,
        author=author,
        source_locator=source_locator or str(raw_book_dir),
        chapters=chapters,
        metadata={
            "upstream": "spiritLHLS/novel-downloader",
            "upstream_site": site,
            "upstream_book_id": book_id,
            "upstream_raw_fidelity": fidelity,
            "upstream_chapter_count": len(chapters),
            "upstream_exports": _existing_upstream_exports(run_manifest),
        },
        raw_assets=raw_assets,
    )


class SpiritCachePathAdapter(AcquisitionAdapter):
    """Normalize an already-downloaded spiritLHLS raw_data book directory."""

    name = "spirit-cache"

    def can_handle(self, source: str) -> bool:
        path = path_like(source)
        return path.exists() and _looks_like_spirit_cache(path)

    def acquire(self, source: str) -> AdapterBook:
        return load_spirit_cache(path_like(source))


class SpiritNovelDownloaderAdapter(AcquisitionAdapter):
    """Optional adapter that executes spiritLHLS/novel-downloader in an isolated subprocess."""

    name = "spirit-novel-downloader"

    def __init__(
        self,
        request_interval: float = 0.8,
        timeout: float = 3600.0,
        max_chapters: int = 0,
        export_formats: Sequence[str] | None = None,
        export_output_dir: Path | None = None,
    ) -> None:
        self.request_interval = request_interval
        self.timeout = timeout
        self.max_chapters = max(0, max_chapters)
        self.export_formats = tuple(str(item).lower() for item in export_formats or ())
        self.export_output_dir = export_output_dir.resolve() if export_output_dir else None

    def can_handle(self, source: str) -> bool:
        return urlparse(source).scheme == _SPIRIT_SCHEME

    def acquire(self, source: str) -> AdapterBook:
        site, book_id = _parse_spirit_locator(source)
        runner = Path(__file__).with_name("spirit_runner.py")
        with tempfile.TemporaryDirectory(prefix="novel-acq-spirit-") as tmp:
            workspace = Path(tmp)
            command = [
                sys.executable,
                str(runner),
                "--site",
                site,
                "--book-id",
                book_id,
                "--workspace",
                str(workspace),
                "--request-interval",
                str(self.request_interval),
            ]
            if self.max_chapters > 0:
                command.extend(["--max-chapters", str(self.max_chapters)])
            for format_name in self.export_formats:
                command.extend(["--export-format", format_name])
            if self.export_output_dir is not None:
                self.export_output_dir.mkdir(parents=True, exist_ok=True)
                command.extend(["--export-dir", str(self.export_output_dir)])
            try:
                result = subprocess.run(
                    command,
                    cwd=workspace,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"Spirit downloader timed out for {source}") from exc

            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                if "novel-downloader-spiritlhl is not installed" in detail:
                    raise RuntimeError(
                        "Optional Spirit adapter is unavailable. Install the upstream package in the same Python environment: "
                        "pip install novel-downloader-spiritlhl"
                    )
                raise RuntimeError(f"Spirit downloader failed for {source}: {detail or 'unknown error'}")

            raw_book_dir = workspace / "raw_data" / site / book_id
            return load_spirit_cache(
                raw_book_dir,
                source_locator=source,
                site=site,
                book_id=book_id,
            )
