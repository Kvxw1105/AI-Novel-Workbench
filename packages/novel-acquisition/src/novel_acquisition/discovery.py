from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol, Sequence


@dataclass(frozen=True)
class DiscoveryResult:
    """Owned discovery contract around replaceable upstream search results."""

    title: str
    site: str
    book_id: str
    author: str = ""
    url: str = ""
    cover_url: str = ""
    latest_chapter: str = ""
    update_date: str = ""
    word_count: str = ""
    priority: int = 0
    rights_status: str = "unknown"
    access_status: str = "unknown"
    acquisition_locator: str = ""
    provider: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DiscoveryProvider(Protocol):
    name: str

    def search(
        self,
        query: str,
        *,
        sites: Sequence[str] | None = None,
        limit: int | None = None,
        per_site_limit: int = 10,
        timeout: float = 5.0,
    ) -> list[DiscoveryResult]: ...


def normalize_spirit_result(raw: dict[str, Any]) -> DiscoveryResult:
    site = str(raw.get("site") or "").strip()
    book_id = str(raw.get("book_id") or "").strip()
    title = str(raw.get("title") or "").strip()
    if not site or not book_id or not title:
        raise ValueError("Spirit search result is missing site, book_id, or title")
    return DiscoveryResult(
        title=title,
        site=site,
        book_id=book_id,
        author=str(raw.get("author") or ""),
        url=str(raw.get("book_url") or ""),
        cover_url=str(raw.get("cover_url") or ""),
        latest_chapter=str(raw.get("latest_chapter") or ""),
        update_date=str(raw.get("update_date") or ""),
        word_count=str(raw.get("word_count") or ""),
        priority=int(raw.get("priority") or 0),
        rights_status="unknown",
        access_status="unknown",
        acquisition_locator=f"spirit://{site}/{book_id}",
        provider="spiritLHLS/novel-downloader",
        metadata={"upstream_result":dict(raw)},
    )


class SpiritSearchProvider:
    """Thin in-process wrapper around spiritLHLS/novel-downloader's search API."""

    name="spirit-search"

    def __init__(self,runner:Path|None=None,process_timeout:float=60.0)->None:
        self.runner=runner
        self.process_timeout=process_timeout

    def _run_search(self,query:str,*,sites:Sequence[str]|None,limit:int|None,per_site_limit:int,timeout:float)->list[dict[str,Any]]:
        try:
            from novel_downloader.plugins.search import search
        except ModuleNotFoundError as exc:
            raise RuntimeError("Optional Spirit discovery provider is unavailable. Install the upstream package: pip install novel-downloader-spiritlhl") from exc

        async def _run() -> list[dict[str, Any]]:
            raw = await search(
                keyword=query,
                sites=list(sites) if sites else None,
                limit=None if limit is None else max(1, limit),
                per_site_limit=max(1, per_site_limit),
                timeout=max(0.1, timeout),
            )
            return [dict(item) for item in raw]

        try:
            return asyncio.run(asyncio.wait_for(_run(), timeout=self.process_timeout))
        except asyncio.TimeoutError as exc:
            raise RuntimeError(f"Spirit search timed out for query: {query}") from exc

    def search(self,query:str,*,sites:Sequence[str]|None=None,limit:int|None=None,per_site_limit:int=10,timeout:float=5.0)->list[DiscoveryResult]:
        query=query.strip()
        if not query:
            raise ValueError("Search query cannot be empty")
        try:
            raw_results=self._run_search(query,sites=sites,limit=limit,per_site_limit=per_site_limit,timeout=timeout)
        except ModuleNotFoundError as exc:
            raise RuntimeError("Optional Spirit discovery provider is unavailable. Install the upstream package: pip install novel-downloader-spiritlhl") from exc
        results=[]
        for raw in raw_results:
            try:
                results.append(normalize_spirit_result(raw))
            except ValueError:
                continue
        return results


class DiscoveryService:
    def __init__(self,providers:list[DiscoveryProvider]|None=None)->None:
        self.providers=providers if providers is not None else [SpiritSearchProvider()]

    def search(self,query:str,*,sites:Sequence[str]|None=None,limit:int|None=20,per_site_limit:int=10,timeout:float=5.0)->dict[str,Any]:
        errors=[]
        results=[]
        for provider in self.providers:
            try:
                results.extend(provider.search(query,sites=sites,limit=limit,per_site_limit=per_site_limit,timeout=timeout))
            except RuntimeError as exc:
                errors.append({"provider":provider.name,"error":str(exc)})
        results.sort(key=lambda item:item.priority)
        if limit is not None:
            results=results[:max(1,limit)]
        return {"query":query,"result_count":len(results),"results":[item.to_dict() for item in results],"errors":errors}
