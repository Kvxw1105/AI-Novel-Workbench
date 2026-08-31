from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .adapters import (
    GenericWebPageAdapter,
    LocalPathAdapter,
    SpiritCachePathAdapter,
    SpiritNovelDownloaderAdapter,
)
from .discovery import DiscoveryService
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
            LocalPathAdapter(),
            SpiritNovelDownloaderAdapter(
                max_chapters=max_chapters,
                export_formats=human_formats,
                export_output_dir=resource_output_dir,
            ),
            GenericWebPageAdapter(),
        ],
    )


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
            if Path(str(path)).is_absolute() and Path(str(path)).is_file()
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
    ) -> None:
        self.discovery_service = discovery_service or DiscoveryService()
        self.acquisition_service_factory = (
            acquisition_service_factory or _default_acquisition_service_factory
        )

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
        try:
            acquisition_service = self.acquisition_service_factory(
                output_root=root,
                human_formats=human_formats,
                max_chapters=max(0, max_chapters),
                resource_output_dir=resource_output_dir,
            )
            book_dir = acquisition_service.ingest(str(selected["acquisition_locator"]))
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
            if missing_formats:
                return BookNameAcquisitionResult(
                    status="failed",
                    stage="exporting",
                    query=query,
                    candidates=resolution.candidates,
                    selected_candidate=selected,
                    reason=resolution.reason,
                    manifest_path=str(manifest_path),
                    canonical_exports=canonical_exports,
                    resource_exports=resource_exports,
                    discovery_errors=list(discovery_errors),
                    error=(
                        "Spirit did not produce requested resource format(s): "
                        + ", ".join(missing_formats)
                    ),
                )
            return BookNameAcquisitionResult(
                status="completed",
                stage="completed",
                query=query,
                candidates=resolution.candidates,
                selected_candidate=selected,
                reason=resolution.reason,
                manifest_path=str(manifest_path),
                canonical_exports=canonical_exports,
                resource_exports=resource_exports,
                discovery_errors=list(discovery_errors),
            )
        except Exception as exc:
            return BookNameAcquisitionResult(
                status="failed",
                stage="acquiring",
                query=query,
                candidates=resolution.candidates,
                selected_candidate=selected,
                reason=resolution.reason,
                discovery_errors=list(discovery_errors),
                error=str(exc),
            )
