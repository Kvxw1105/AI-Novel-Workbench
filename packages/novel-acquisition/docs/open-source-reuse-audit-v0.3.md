# Open-source Reuse Audit v0.3

## Bottom line

v0.2.x did reuse `spiritLHLS/novel-downloader` for real site downloading, but it under-consumed the upstream capability surface. The clearest defect was Discovery: Spirit already exposed a programmatic multi-site search API, while Novel Acquisition Core exposed only `ingest`. v0.3 fixes that by wrapping Spirit search rather than implementing site searchers locally.

No Spirit/404/Legado source files are copied into the owned core. Reuse is through APIs/subprocess/cache contracts so upstreams remain replaceable.

## Capability decisions

| Local capability | v0.2 state | v0.3 decision | Reason |
| --- | --- | --- | --- |
| Canonical `Book/Chapter/SourceRef` | local | KEEP | Strategic owned contract; prevents upstream model leakage |
| SHA-256 immutable Raw Archive | local | KEEP | Strategic provenance/data ownership |
| Adapter contract + orchestration | local | KEEP | Anti-corruption boundary across upstreams |
| Spirit raw cache normalizer | local | KEEP | Converts unstable upstream cache into owned canonical data |
| Completeness/tamper verifier | local | KEEP | Acceptance evidence is a product invariant |
| Local TXT/MD import | local | KEEP | Tiny deterministic primitive; dependency would cost more than code |
| Generic single HTML page fetch | local stdlib | KEEP MINIMAL | Small fallback only; not a site crawler; no new framework justified |
| Generic HTML text extraction | local stdlib | KEEP FOR NOW | Commodity, but only ~124 LOC and zero dependency; replace only if quality evidence shows need |
| Multi-site novel search | missing | WRAP Spirit | Upstream already provides `plugins.search.search()` and structured `SearchResult` |
| Site-specific crawling/parsing | Spirit | WRAP Spirit | Mature plugin ecosystem; do not reimplement per-site rules |
| HTTP backends / retry ecosystem | Spirit | USE THROUGH Spirit | Commodity and already upstream-owned |
| Resume/download state | Spirit | USE THROUGH Spirit | Commodity and already upstream-owned |
| Login/Cookie flows | Spirit | USE THROUGH Spirit | Do not rebuild authentication workflows |
| TXT/EPUB/HTML upstream export | Spirit + local TXT | SPLIT | Spirit export is upstream convenience; local MD/TXT is canonical-asset export and remains owned |
| Legado book-source ecosystem | researched separately | WRAP VIA Spirit when needed | Spirit now includes Legado source loading/validation/download support; no reason to build our own engine first |
| `404-novel-project` site knowledge | research only | IGNORE CODE / KEEP REFERENCE | AGPL code should not be casually merged; use only when Spirit lacks a needed capability and obligations are accepted |
| `saudadez21/novel-downloader` | lineage | IGNORE DIRECT | Maintained Spirit fork is the primary integration target |

## v0.3 DELTA-BUILD

Only these local additions are justified:

1. `DiscoveryResult`: a stable owned result contract.
2. `SpiritSearchProvider`: a thin subprocess wrapper around upstream search.
3. `discovery_runner.py`: isolated invocation of `novel_downloader.plugins.search.search`.
4. `novel-acquire search`: machine-readable CLI surface.
5. Tests proving discovery is not gated by `rights_status` and that missing upstream dependency fails explicitly.

No site-search parser, HTTP search crawler, search ranking engine, or site registry is reimplemented locally.

## Upstream source evidence used for v0.3

Current `spiritLHLS/novel-downloader` main exposes:

- `src/novel_downloader/plugins/search.py` — async multi-site `search()` and `search_stream()` over registered searcher classes; source blob SHA `65225c272966c947ed2b0d10675ac82d2151d300`.
- `src/novel_downloader/schemas/search.py` — structured `SearchResult` with site/book/url/title/author/priority metadata; source blob SHA `f92f3d3bf2543358a45cbc13b877e05b46f43c27`.
- `src/novel_downloader/apps/cli/commands/search.py` — official CLI uses the same programmatic search function; source blob SHA `c725a13fba67121af47eba93a6209e35ddb95d86`.
- `src/novel_downloader/apps/cli/commands/legado.py` — upstream Legado book-source management/download bridge; source blob SHA `ddeb384edf3766bb77d3e66cfe294c82cdf59193`.

## Rights/access routing rule

Discovery is metadata/source discovery, not full-text acquisition. Search results therefore default to:

- `rights_status = unknown`
- `access_status = unknown`

`unknown` is not converted to `forbidden` and does not suppress search results. Access restrictions are handled only when an acquisition route actually encounters them. No bypass of paywalls, DRM, CAPTCHA, or other access controls is added.

## Future no-wheel rule

Before adding any non-strategic subsystem, search in this order:

1. Spirit public API/plugins/CLI;
2. Spirit Legado bridge;
3. compatible mature OSS libraries/projects;
4. only then local REIMPLEMENT.

Any new local module larger than a trivial primitive must record why `USE / WRAP / EXTRACT` was insufficient.
