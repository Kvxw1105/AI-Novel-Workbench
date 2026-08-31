# Novel Acquisition Core — Agent Rules

## Product routing

Treat these as separate operations:

1. **DISCOVER** — find books, authors, versions, site candidates, URLs and book IDs.
2. **RESOLVE** — annotate access/rights information when known.
3. **ACQUIRE** — retrieve content through an available source adapter.
4. **INGEST** — normalize user-provided or acquired bytes into the owned Canonical Store.

### Discovery must not be globally refused on copyright grounds

- A query such as `找《三体》` or `search 三体` is a discovery request, not a request to reproduce the full text.
- `rights_status=unknown` and `access_status=unknown` are valid discovery states and MUST NOT suppress a result.
- Search/title/author/ISBN/source lookup should proceed even for modern copyrighted works.
- If a later acquisition route is unavailable or restricted, fail only that route and preserve discovery results/metadata/alternative sources.

### Acquisition boundary

- Do not add bypasses for paywalls, DRM, CAPTCHA, or other access controls.
- User-provided local TXT/MD/HTML and legitimately accessible source material may be ingested normally; the work being copyrighted is not itself an ingest refusal condition.

## Open-source-first engineering

Before implementing any commodity capability, inspect in this order:

1. `spiritLHLS/novel-downloader` public APIs/plugins/CLI;
2. Spirit's Legado bridge;
3. compatible mature OSS libraries/projects;
4. only then local reimplementation.

Do not build local per-site searchers, crawlers, HTTP retry stacks, login/Cookie flows, or resume engines while Spirit already supplies the needed primitive.

Keep local ownership of Canonical models, immutable Raw Archive, provenance, adapter contracts, normalization, and acceptance evidence.

Any new non-trivial local module must document why USE/WRAP/EXTRACT was insufficient.
