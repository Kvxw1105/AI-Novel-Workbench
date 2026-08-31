# Book-name acquisition orchestration design

## Goal

Deliver a reusable product flow where a user enters a book name, sees real structured candidates, selects the correct title/author/source when needed, acquires the selected `spirit://<site>/<book_id>` locator, receives Canonical artifacts plus requested human-readable exports, and is told the exact saved paths.

## Baseline and constraints

The implementation overlays the accepted Novel Acquisition Core v0.3 baseline from `novel-acquisition-live-acceptance`. It does not modify the Canonical schema, Raw Archive, acquisition integrity gates, Spirit Search wrapper, or existing AI Novel Workbench application.

Discovery must return candidates even when `rights_status=unknown` or `access_status=unknown`. Acquisition failures are reported separately and must retain the candidate metadata. No paywall, DRM, CAPTCHA, authentication, or access-control bypass is added.

## Architecture

Add a product-layer `BookNameAcquisitionService` above the existing `DiscoveryService` and `AcquisitionService`.

1. `DiscoveryService.search()` returns the accepted structured candidates.
2. A local resolver normalizes title/author text and ranks candidates without making network requests.
3. An exact, unambiguous match can be selected automatically. Ambiguous matches remain selectable by stable candidate ID (`site:book_id`).
4. The selected `acquisition_locator` is passed unchanged to `AcquisitionService.ingest()`.
5. Canonical MD/TXT paths are read from the resulting manifest directory.
6. TXT/EPUB/HTML human exports are generated in the same Spirit download run through `client.export_book()` and copied directly to a persistent resource directory.
7. A structured result reports the selected candidate, manifest path, Canonical paths, Spirit export paths, status, and stage-specific errors.

The accepted v0.3 delta remains immutable. The orchestration is a follow-on overlay so the v0.3 evidence continues to describe the exact accepted baseline.

## CLI product flow

The existing `search` command remains unchanged. Add:

```text
novel-acquire get <book-name> [--author <author>] [--site <site>] \
  [--candidate <site:book_id>] [--format txt epub html md] \
  [--output <directory>] [--max-chapters <n>] [--json]
```

Behavior:

- Search progress is printed to stderr; machine-readable output stays on stdout when `--json` is used.
- If one exact work/source match remains, acquisition starts automatically.
- If multiple viable candidates remain and no `--candidate` is supplied, the command prints numbered candidates and exits with a distinct ambiguity status without acquiring anything.
- `--candidate site:book_id` selects only from the returned candidate set; arbitrary unseen locators are rejected.
- `--site` restricts discovery and contributes to matching; it does not create a local site implementation.
- `--max-chapters` is retained for bounded verification and sampling; zero means the full accessible plan and preserves existing completeness behavior.
- On success the final output includes absolute paths for every generated resource.
- On acquisition/export failure the output identifies the failed stage and preserves the selected candidate and discovery results.

## Candidate resolution

Ranking is deterministic and explainable:

- normalized exact title match outranks partial title match;
- normalized exact author match outranks missing or different author when an author was supplied;
- requested site match outranks other sites;
- Spirit priority is the final tie-breaker.

Automatic selection requires an exact normalized title match and no unresolved work/source ambiguity after applying explicit author/site filters. Otherwise the result is `ambiguous` or `not_found`.

## Exports

Canonical outputs remain owned:

- `manifest.json`
- `chapters/*.md`
- `exports/full.md`
- `exports/full.txt`

Human resource outputs reuse Spirit:

- `.txt`
- `.epub`
- `.html`

TXT may exist in both categories because they serve different contracts: Canonical TXT is stable downstream input, while Spirit TXT is a human-oriented upstream export. The result labels them separately.

## Testing and evidence

Use TDD for each behavior.

- Resolver tests: exact title/author, source filtering, ambiguity, stable candidate selection.
- Orchestration test: book name -> candidates -> selected locator -> real `BookStore` persistence via a deterministic fake acquisition adapter -> absolute saved paths.
- Spirit runner test: requested exporter formats are passed to native `export_book()` and returned paths are preserved.
- CLI tests: ambiguity exit, explicit candidate selection, JSON result, and stage-specific failure.
- Full regression: all v0.2.2 and v0.3 tests.
- Live bounded E2E: real book-name search -> selected real candidate -> two-chapter Spirit acquisition -> Raw/Canonical output -> requested resource files -> saved-path report.

Completion levels are reported separately: local code, deterministic tests, commit/push, CI, and real-source E2E.

