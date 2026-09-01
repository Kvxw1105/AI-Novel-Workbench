from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .adapters import (
    EbookFileAdapter,
    GenericWebPageAdapter,
    LocalPathAdapter,
    MirrorWebAdapter,
    SpiritCachePathAdapter,
    SpiritNovelDownloaderAdapter,
)
from .discovery import DiscoveryService
from .mirror import acquire_with_failover
from .resolution import resolve_candidates
from .service import AcquisitionService


AcquisitionServiceFactory = Callable[..., AcquisitionService]
_HUMAN_FORMATS = {"txt", "epub", "html"}


@dataclass(frozen=True)
class BookNameAcquisitionResult:
    status: str
    stage: str
    query: str
    candidates: list[dict[str, Any]] = field(default_factory=list)
    selected_candidate: dict[str, Any] | None = None
    reason: str = ""
    manifest_path: str = ""
    canonical_exports: dict[str, str] = field(default_factory=dict)
    resource_exports: dict[str, list[str]] = field(default_factory=dict)
    discovery_errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_acquisition_service_factory(
    *,
    output_root: Path,
    human_formats: list[str],
    max_chapters: int,
    resource_output_dir: Path,
) -> AcquisitionService:
    return AcquisitionService(
        output_root,
        adapters=[
            SpiritCachePathAdapter(),
            EbookFileAdapter(),
            LocalPathAdapter(),
            SpiritNovelDownloaderAdapter(
                max_chapters=max_chapters,
                export_formats=human_formats,
                export_output_dir=resource_output_dir,
            ),
            MirrorWebAdapter(
                raw_root=output_root / "mirror-raw",
                max_chapters=max_chapters,
            ),
            GenericWebPageAdapter(),
        ],
    )


def _skipped_chapter_warnings(manifest: dict[str, Any]) -> list[str]:
    metadata = manifest.get("metadata")
    if not isinstance(metadata, dict):
        return []
    skipped = metadata.get("upstream_skipped")
    if not isinstance(skipped, dict) or not skipped:
        return []
    warnings: list[str] = []
    for reason, ids in skipped.items():
        if isinstance(ids, list) and ids:
            preview = ", ".join(str(item) for item in ids[:5])
            suffix = f" ... 共{len(ids)}章" if len(ids) > 5 else ""
            warnings.append(f"缺章（{reason}）：{preview}{suffix}")
    return warnings


def _requested_human_formats(formats: Sequence[str]) -> list[str]:
    result: list[str] = []
    for raw_format in formats:
        format_name = str(raw_format).strip().lower()
        if format_name in _HUMAN_FORMATS and format_name not in result:
            result.append(format_name)
    return result


def _existing_resource_exports(manifest: dict[str, Any]) -> dict[str, list[str]]:
    metadata = manifest.get("metadata")
    if not isinstance(metadata, dict):
        return {}
    raw_exports = metadata.get("upstream_exports")
    if not isinstance(raw_exports, dict):
        return {}
    exports: dict[str, list[str]] = {}
    for format_name, raw_paths in raw_exports.items():
        if not isinstance(raw_paths, list):
            continue
        paths = [
            str(Path(str(path)).resolve())
            for path in raw_paths
            if Path(str(path)).is_absolute() and Path(str(path)).exists()
        ]
        if paths:
            exports[str(format_name)] = paths
    return exports


class BookNameAcquisitionService:
    def __init__(
        self,
        *,
        discovery_service: DiscoveryService | None = None,
        acquisition_service_factory: AcquisitionServiceFactory | None = None,
        mirror_fallback: Callable[..., Any] | None = None,
    ) -> None:
        self.discovery_service = discovery_service or DiscoveryService()
        self.acquisition_service_factory = (
            acquisition_service_factory or _default_acquisition_service_factory
        )
        self.mirror_fallback = mirror_fallback or acquire_with_failover

    def get(
        self,
        title: str,
        *,
        author: str = "",
        site: str = "",
        candidate_id_value: str = "",
        output_root: Path,
        formats: Sequence[str] = ("md", "txt"),
        max_chapters: int = 0,
        search_limit: int = 20,
        per_site_limit: int = 10,
        search_timeout: float = 5.0,
    ) -> BookNameAcquisitionResult:
        query = title.strip()
        if not query:
            return BookNameAcquisitionResult(
                status="failed",
                stage="discovering",
                query=title,
                error="Book title cannot be empty",
            )
        discovery_site = site
        if not discovery_site and candidate_id_value:
            candidate_site, separator, _ = candidate_id_value.partition(":")
            if separator:
                discovery_site = candidate_site.strip()
        discovery = self.discovery_service.search(
            query,
            sites=[discovery_site] if discovery_site else None,
            limit=max(1, search_limit),
            per_site_limit=max(1, per_site_limit),
            timeout=max(0.1, search_timeout),
        )
        raw_candidates = discovery.get("results") or []
        discovery_errors = discovery.get("errors") or []
        if not raw_candidates and discovery_errors:
            return BookNameAcquisitionResult(
                status="failed",
                stage="discovering",
                query=query,
                discovery_errors=list(discovery_errors),
                error="; ".join(str(item.get("error") or "") for item in discovery_errors),
            )

        try:
            resolution = resolve_candidates(
                raw_candidates,
                title=query,
                author=author,
                site=site,
                candidate_id_value=candidate_id_value,
            )
        except ValueError as exc:
            return BookNameAcquisitionResult(
                status="failed",
                stage="selecting",
                query=query,
                candidates=[dict(item) for item in raw_candidates],
                discovery_errors=list(discovery_errors),
                error=str(exc),
            )

        if resolution.status != "selected" or resolution.selected is None:
            return BookNameAcquisitionResult(
                status=resolution.status,
                stage="selecting",
                query=query,
                candidates=resolution.candidates,
                reason=resolution.reason,
                discovery_errors=list(discovery_errors),
            )

        selected = resolution.selected
        root = output_root.resolve()
        resource_output_dir = (
            root / "resources" / str(selected["candidate_id"]).replace(":", "-")
        )
        human_formats = _requested_human_formats(formats)

        def _finalize(book_dir: Path, *, extra_warnings: list[str]) -> BookNameAcquisitionResult:
            manifest_path = (book_dir / "manifest.json").resolve()
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            canonical_exports = {
                "md": str((book_dir / "exports" / "full.md").resolve()),
                "txt": str((book_dir / "exports" / "full.txt").resolve()),
            }
            resource_exports = _existing_resource_exports(manifest)
            missing_formats = [
                format_name
                for format_name in human_formats
                if not resource_exports.get(format_name)
            ]
            warnings: list[str] = list(extra_warnings)
            if missing_formats:
                warnings.append(
                    "Upstream did not produce requested resource format(s): "
                    + ", ".join(missing_formats)
                )
            warnings.extend(_skipped_chapter_warnings(manifest))
            return BookNameAcquisitionResult(
                status="completed",
                stage="completed" if not warnings else "completed_with_warnings",
                query=query,
                candidates=resolution.candidates,
                selected_candidate=selected,
                reason=resolution.reason,
                manifest_path=str(manifest_path),
                canonical_exports=canonical_exports,
                resource_exports=resource_exports,
                discovery_errors=list(discovery_errors),
                warnings=warnings,
            )

        try:
            acquisition_service = self.acquisition_service_factory(
                output_root=root,
                human_formats=human_formats,
                max_chapters=max(0, max_chapters),
                resource_output_dir=resource_output_dir,
            )
            book_dir = acquisition_service.ingest(str(selected["acquisition_locator"]))
            return _finalize(book_dir, extra_warnings=[])
        except Exception as exc:  # noqa: BLE001 - the mirror fallback is the product guarantee
            spirit_error = str(exc)
            try:
                acquisition_service = self.acquisition_service_factory(
                    output_root=root,
                    human_formats=human_formats,
                    max_chapters=max(0, max_chapters),
                    resource_output_dir=resource_output_dir,
                )
                mirror_book, _report = self.mirror_fallback(
                    query,
                    raw_root=root / "mirror-raw",
                    title_hint=query,
                )
                mirror_book.metadata["spirit_failure"] = spirit_error
                book_dir = acquisition_service.store.persist(MirrorWebAdapter.name, mirror_book)
                return _finalize(
                    book_dir,
                    extra_warnings=[
                        f"主引擎获取失败，已通过镜像站兜底交付（{spirit_error}）",
                    ],
                )
            except Exception as mirror_exc:  # noqa: BLE001
                return BookNameAcquisitionResult(
                    status="failed",
                    stage="acquiring",
                    query=query,
                    candidates=resolution.candidates,
                    selected_candidate=selected,
                    reason=resolution.reason,
                    discovery_errors=list(discovery_errors),
                    error=f"{spirit_error} | mirror fallback also failed: {mirror_exc}",
                )
