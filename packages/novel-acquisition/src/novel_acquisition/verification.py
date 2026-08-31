from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .service import AcquisitionService


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_book_dir(book_dir: Path, *, min_chapters: int = 2, require_live_spirit: bool = False) -> dict[str, Any]:
    book_dir = book_dir.resolve()
    errors: list[str] = []
    manifest_path = book_dir / "manifest.json"
    if not manifest_path.is_file():
        return {"status": "FAIL", "book_dir": str(book_dir), "errors": ["manifest.json missing"]}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"status": "FAIL", "book_dir": str(book_dir), "errors": [f"manifest unreadable: {exc}"]}

    chapters = manifest.get("chapters", [])
    if not isinstance(chapters, list) or len(chapters) < min_chapters:
        errors.append(f"chapter_count<{min_chapters}")

    source = manifest.get("source") or {}
    adapter = source.get("adapter")
    if require_live_spirit and adapter != "spirit-novel-downloader":
        errors.append(f"expected live Spirit adapter, got {adapter!r}")

    seen_ids: set[str] = set()
    for index, chapter in enumerate(chapters, start=1):
        raw_ref = chapter.get("raw_ref")
        expected_sha = chapter.get("source_sha256")
        source_id = (chapter.get("source") or {}).get("source_id")
        text = chapter.get("text") or ""
        if not source_id:
            errors.append(f"chapter {index}: source_id missing")
        elif source_id in seen_ids:
            errors.append(f"chapter {index}: duplicate source_id {source_id}")
        else:
            seen_ids.add(source_id)
        if not text.strip():
            errors.append(f"chapter {index}: text empty")
        if not raw_ref:
            errors.append(f"chapter {index}: raw_ref missing")
            continue
        raw_path = book_dir / raw_ref
        if not raw_path.is_file():
            errors.append(f"chapter {index}: raw file missing: {raw_ref}")
            continue
        actual_sha = _sha256(raw_path)
        if expected_sha != actual_sha:
            errors.append(f"chapter {index}: raw SHA-256 mismatch")

    for export_name in ("full.md", "full.txt"):
        path = book_dir / "exports" / export_name
        if not path.is_file() or not path.read_text(encoding="utf-8").strip():
            errors.append(f"export missing/empty: {export_name}")

    metadata = manifest.get("metadata") or {}
    if require_live_spirit:
        if metadata.get("upstream") != "spiritLHLS/novel-downloader":
            errors.append("upstream provenance missing")
        if metadata.get("upstream_raw_fidelity") != "upstream-saved-html":
            errors.append(
                f"live raw fidelity is {metadata.get('upstream_raw_fidelity')!r}, expected 'upstream-saved-html'"
            )

    return {
        "status": "PASS" if not errors else "FAIL",
        "book_dir": str(book_dir),
        "title": manifest.get("title"),
        "chapter_count": len(chapters) if isinstance(chapters, list) else 0,
        "adapter": adapter,
        "raw_fidelity": metadata.get("upstream_raw_fidelity"),
        "errors": errors,
    }


def verify_live_sources(
    sources: list[str],
    *,
    output_root: Path,
    min_chapters: int = 2,
) -> dict[str, Any]:
    if len(sources) < 2:
        raise ValueError("MVP live acceptance requires at least two independent sources")
    if len(set(sources)) != len(sources):
        raise ValueError("Live acceptance sources must be distinct")

    site_keys: list[str] = []
    for source in sources:
        if not source.startswith("spirit://"):
            raise ValueError(f"Live acceptance requires spirit:// locators, got {source!r}")
        remainder = source[len("spirit://") :]
        site_key, sep, book_id = remainder.partition("/")
        if not sep or not site_key or not book_id:
            raise ValueError(f"Invalid Spirit locator: {source!r}")
        site_keys.append(site_key)
    if len(set(site_keys)) != len(site_keys):
        raise ValueError("Live acceptance requires distinct site keys, not two books from one site")

    output_root.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for source in sources:
        try:
            service = AcquisitionService(output_root)
            for adapter in service.adapters:
                if getattr(adapter, "name", None) == "spirit-novel-downloader":
                    adapter.max_chapters = min_chapters
            book_dir = service.ingest(source)
            result = verify_book_dir(book_dir, min_chapters=min_chapters, require_live_spirit=True)
        except Exception as exc:
            result = {"status": "FAIL", "book_dir": None, "errors": [str(exc)]}
        result["source"] = source
        results.append(result)

    passed = all(item["status"] == "PASS" for item in results)
    return {
        "schema_version": "1.0",
        "kind": "live-spirit-mvp-acceptance",
        "observed_at": datetime.now(UTC).isoformat(),
        "status": "PASS" if passed else "FAIL",
        "minimum_sources": 2,
        "minimum_chapters_per_source": min_chapters,
        "results": results,
    }
