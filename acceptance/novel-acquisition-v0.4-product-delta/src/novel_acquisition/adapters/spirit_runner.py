from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from copy import deepcopy
from importlib import metadata
from pathlib import Path
from typing import Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Isolated runner for spiritLHLS/novel-downloader")
    parser.add_argument("--site", required=True)
    parser.add_argument("--book-id", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--request-interval", type=float, default=0.8)
    parser.add_argument("--export-format", action="append", default=[])
    parser.add_argument("--export-dir")
    parser.add_argument(
        "--max-chapters",
        type=int,
        default=0,
        help="If >0, download only the first N accessible chapters and preserve full metadata separately.",
    )
    return parser.parse_args()


def _select_chapter_ids(book_info: dict[str, Any], limit: int) -> list[str]:
    selected: list[str] = []
    for volume in book_info.get("volumes", []):
        if not isinstance(volume, dict):
            continue
        for chapter in volume.get("chapters", []):
            if not isinstance(chapter, dict):
                continue
            if chapter.get("accessible", True) is False:
                continue
            chapter_id = str(chapter.get("chapterId") or "").strip()
            if not chapter_id:
                continue
            selected.append(chapter_id)
            if limit > 0 and len(selected) >= limit:
                return selected
    return selected


def _filter_book_info(book_info: dict[str, Any], selected_ids: list[str]) -> dict[str, Any]:
    selected = set(selected_ids)
    filtered = deepcopy(book_info)
    volumes_out: list[dict[str, Any]] = []
    for volume in filtered.get("volumes", []):
        if not isinstance(volume, dict):
            continue
        chapters = [
            chapter
            for chapter in volume.get("chapters", [])
            if isinstance(chapter, dict) and str(chapter.get("chapterId") or "") in selected
        ]
        if chapters:
            volume["chapters"] = chapters
            volumes_out.append(volume)
    filtered["volumes"] = volumes_out
    return filtered


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _export_book_resources(
    client: Any,
    book: Any,
    *,
    formats: list[str],
) -> dict[str, list[str]]:
    from novel_downloader.schemas import ExporterConfig

    exported = client.export_book(
        book,
        cfg=ExporterConfig(append_timestamp=False),
        formats=formats,
    )
    result: dict[str, list[str]] = {}
    for format_name, paths in exported.items():
        existing = [
            str(Path(path).resolve())
            for path in paths
            if Path(path).resolve().is_file()
        ]
        result[str(format_name)] = existing
    return result


async def run(args: argparse.Namespace) -> None:
    try:
        from novel_downloader.plugins import registrar
        from novel_downloader.schemas import BookConfig, ClientConfig
    except ModuleNotFoundError as exc:
        raise RuntimeError("novel-downloader-spiritlhl is not installed") from exc

    workspace = Path(args.workspace).resolve()
    raw_data_dir = workspace / "raw_data"
    cache_dir = workspace / "cache"
    output_dir = (
        Path(args.export_dir).resolve()
        if args.export_dir
        else workspace / "upstream-output"
    )

    cfg = ClientConfig(
        request_interval=args.request_interval,
        raw_data_dir=str(raw_data_dir),
        cache_dir=str(cache_dir),
        output_dir=str(output_dir),
        save_html=True,
    )
    client = registrar.get_client(args.site, cfg)
    selected_ids: list[str] = []
    async with client:
        if args.max_chapters > 0:
            book_info = await client.get_book_info(args.book_id)
            selected_ids = _select_chapter_ids(book_info, args.max_chapters)
            if len(selected_ids) < args.max_chapters:
                raise RuntimeError(
                    f"Only {len(selected_ids)} accessible chapters found; need {args.max_chapters}"
                )
            book = BookConfig(
                book_id=args.book_id,
                start_id=selected_ids[0],
                end_id=selected_ids[-1],
            )
        else:
            book = BookConfig(book_id=args.book_id)
        await client.download_book(book)

    exports = (
        _export_book_resources(client, book, formats=list(args.export_format))
        if args.export_format
        else {}
    )

    raw_book_dir = raw_data_dir / args.site / args.book_id
    info_path = raw_book_dir / "book_info.raw.json"
    full_info_path: Path | None = None
    full_info_sha256: str | None = None
    if args.max_chapters > 0:
        if not info_path.is_file():
            raise RuntimeError(f"Upstream metadata missing after download: {info_path}")
        full_info_path = raw_book_dir / "book_info.full.raw.json"
        shutil.copyfile(info_path, full_info_path)
        full_info_sha256 = _sha256(full_info_path)
        full_info = json.loads(full_info_path.read_text(encoding="utf-8"))
        sampled_info = _filter_book_info(full_info, selected_ids)
        info_path.write_text(
            json.dumps(sampled_info, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    try:
        upstream_version = metadata.version("novel-downloader-spiritlhl")
    except metadata.PackageNotFoundError:
        upstream_version = "unknown"
    manifest = {
        "runner_schema": "1.2",
        "upstream_package": "novel-downloader-spiritlhl",
        "upstream_version": upstream_version,
        "site": args.site,
        "book_id": args.book_id,
        "save_html": True,
        "sampling": {
            "mode": "first-accessible" if args.max_chapters > 0 else "full-book",
            "max_chapters": args.max_chapters,
            "selected_chapter_ids": selected_ids,
            "full_metadata_sha256": full_info_sha256,
            "full_metadata_path": str(full_info_path) if full_info_path else None,
        },
        "exports": exports,
    }
    (workspace / "spirit-run.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    args = parse_args()
    try:
        asyncio.run(run(args))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
