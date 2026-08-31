# Book-name acquisition KEEP / WRAP / REPLACE / DELETE audit

Date: 2026-08-31  
Branch: `novel-acquisition-live-acceptance`  
Audited head: `f069964`

## Scope and observed state

The repository was fast-forwarded to the latest remote acceptance branch before this audit. The accepted v0.3 implementation lives in `acceptance/novel-acquisition-v0.3-delta` and is assembled over `acceptance/novel-acquisition-core-v0.2.2-final.zip`.

No book-name acquisition implementation exists under `apps/api`, `apps/desktop`, or `scripts`. There is therefore no existing Codex UI, product-flow implementation, local site searcher, chapter crawler, or EPUB exporter to preserve or remove outside the accepted Core delta. The existing desktop/API application is unrelated authoring functionality and remains untouched.

## Classification

| Capability or code | Decision | Evidence and action |
| --- | --- | --- |
| Canonical Book/Chapter models | KEEP | Accepted owned contract; do not leak Spirit types into it. |
| Immutable Raw Archive and provenance | KEEP | Accepted product invariant and audit evidence. |
| Completeness/integrity gate | KEEP | Do not weaken acquisition to make the product flow appear successful. |
| Local path and generic public-page adapters | KEEP | Existing deterministic fallback paths; outside this feature delta. |
| `DiscoveryResult` and `DiscoveryService` | KEEP | Stable local discovery contract already accepted in v0.3. |
| `SpiritSearchProvider` and `discovery_runner.py` | WRAP | They already wrap `novel_downloader.plugins.search.search()` and must remain the only multi-site discovery route. |
| Spirit site parsing and chapter download | WRAP | Continue through `SpiritNovelDownloaderAdapter` and Spirit `download_book()`; add no local site parser/downloader. |
| Candidate ranking and ambiguity handling | KEEP/ADD | Genuine product logic not supplied by the Core: exact title/author/source matching, deterministic ranking, and explicit ambiguity. |
| Book-name orchestration | KEEP/ADD | Genuine product flow: discovery -> selection -> acquisition -> exports -> saved-path result. |
| Progress and error presentation | KEEP/ADD | Product-layer states only; preserve discovery results when later acquisition fails. |
| Canonical Markdown/TXT exports | KEEP | Stable AI-processing artifacts produced by `BookStore`. |
| Human-readable TXT/EPUB/HTML files | WRAP | Call Spirit `client.export_book()`; do not implement EPUB or HTML exporters locally. |
| Existing AI Novel Workbench API/Desktop code | KEEP UNTOUCHED | It contains no acquisition implementation and is not the source package for Novel Acquisition Core. |
| Locally implemented search-engine/site scrapers | REPLACE | None found. If introduced later, replace with Spirit Search or Legado bridge first. |
| Locally implemented chapter crawler/retry/login stack | REPLACE | None found. Spirit remains responsible for these capabilities. |
| Locally implemented EPUB exporter | REPLACE | None found. Spirit native exporter is the required route. |
| Code to delete | DELETE NONE | No duplicate implementation exists in the audited worktree. |

## Upstream alignment evidence

Latest inspected Spirit GitHub head: `fe3eceb`.

- Search: `novel_downloader.plugins.search.search()` returns structured multi-site `SearchResult` values.
- Acquisition: registered clients expose `download_book()`.
- Human exports: registered clients expose `export_book(..., formats=["txt", "epub", "html"])` and return generated `Path` values.
- The official Spirit CLI already composes search, selection, download, processing, and export. Novel Acquisition Core will reuse the programmatic primitives while retaining its Canonical/Raw outputs.

## Implementation boundary

The accepted v0.3 delta remains unchanged as the verified baseline. The new product behavior is implemented as a thin follow-on delta that overlays v0.3. It may add candidate resolution, orchestration, progress/result contracts, CLI commands, and minimal runner options needed to preserve Spirit export files outside the temporary acquisition workspace. It must not add per-site search, parsing, download, retry, login, EPUB, or HTML implementations.

