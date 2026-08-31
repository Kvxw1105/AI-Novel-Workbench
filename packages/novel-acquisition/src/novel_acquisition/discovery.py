from __future__ import annotations

import json
import subprocess
import sys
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
    """Thin wrapper around spiritLHLS/novel-downloader's plugins.search.search API."""

    name="spirit-search"

    def __init__(self,runner:Path|None=None,process_timeout:float=30.0)->None:
        self.runner=runner or Path(__file__).with_name("discovery_runner.py")
        self.process_timeout=process_timeout

    def _run_search(self,query:str,*,sites:Sequence[str]|None,limit:int|None,per_site_limit:int,timeout:float)->list[dict[str,Any]]:
        command=[sys.executable,str(self.runner),"--query",query,"--site-limit",str(max(1,per_site_limit)),"--timeout",str(max(0.1,timeout))]
        if limit is not None:
            command.extend(["--limit",str(max(1,limit))])
        for site in sites or ():
            command.extend(["--site",site])
        try:
            proc=subprocess.run(command,capture_output=True,text=True,timeout=self.process_timeout,check=False)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Spirit search timed out for query: {query}") from exc
        if proc.returncode!=0:
            detail=(proc.stderr or proc.stdout).strip()
            if "novel-downloader-spiritlhl is not installed" in detail:
                raise RuntimeError("Optional Spirit discovery provider is unavailable. Install the upstream package: pip install novel-downloader-spiritlhl")
            raise RuntimeError(f"Spirit search failed for {query!r}: {detail or 'unknown error'}")
        try:
            payload=json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Spirit search runner returned invalid JSON") from exc
        if not isinstance(payload,list):
            raise RuntimeError("Spirit search runner returned a non-list payload")
        return [item for item in payload if isinstance(item,dict)]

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
