# Codex book-name acquisition integration contract

## Current accepted baseline

Use the current `novel-acquisition-live-acceptance` branch as the acquisition baseline. Do not rebuild search, site parsing, or multi-site acquisition from scratch.

The accepted v0.3 path already provides:

- `novel-acquire search <keyword>` backed by `spiritLHLS/novel-downloader` search plugins;
- structured candidates including site key, book id, title, author, source URL and `spirit://<site>/<book_id>` acquisition locator;
- live Spirit acquisition into the owned Canonical Book/Chapter store;
- immutable raw evidence and provenance;
- Markdown/TXT canonical exports;
- two-site live acceptance evidence;
- discovery does not refuse results merely because rights status is unknown.

## Codex feature target

The desired product feature is a higher-level orchestration flow:

`book name -> search candidates -> select candidate -> acquire -> export/save resource -> show result`

Codex should keep and improve the user-facing flow, UI, candidate selection, progress/error states, file-path/result presentation, and orchestration. It should not create a parallel search crawler or downloader when the existing acquisition core or Spirit upstream already covers that capability.

## Required reuse order

For every step, prefer:

1. current Novel Acquisition Core capability;
2. `spiritLHLS/novel-downloader` native capability;
3. other mature upstream capability already documented by the project;
4. local implementation only for the remaining delta.

## Search contract

Call the existing discovery layer and consume its structured candidates. Do not scrape search engines or individual novel sites independently unless a concrete unsupported gap is first demonstrated.

Candidate selection should be separated from discovery. Exact title/author matches may be ranked automatically; ambiguous results should remain selectable instead of silently choosing the first result.

## Acquisition contract

After selection, use the returned `spirit://<site>/<book_id>` locator with the existing Spirit acquisition adapter. Preserve source identity, raw evidence, completeness checks and manifest/provenance output.

Do not bypass existing completeness/integrity checks to make a one-click flow appear successful.

## Resource-file/export contract

If the product requirement is a human-consumable resource file such as TXT/EPUB/HTML, first inspect and reuse Spirit's native exporters before building a new exporter. If the downstream requirement is AI processing/reconstruction, use the Canonical BookStore exports and manifests as the stable owned contract.

Do not conflate these two outputs:

- upstream/human resource export;
- canonical AI-processing artifact.

They may both be produced from one acquisition run.

## Rights handling

Discovery is metadata discovery. `rights_status=unknown` must not by itself block search results.

Acquisition/export should surface source/access failures explicitly and preserve provenance. Do not invent a legal determination from metadata alone.

## Before continuing implementation

1. Pull/rebase onto the latest `novel-acquisition-live-acceptance` branch or otherwise import this accepted capability without overwriting current work.
2. Inventory the current local Codex implementation and classify each part as KEEP / WRAP / REPLACE / DELETE.
3. KEEP UI/orchestration and any genuinely new product behavior.
4. REPLACE duplicated search/site/downloader code with the accepted acquisition-core/Spirit capabilities.
5. Add an end-to-end test for: book name -> candidate -> selected locator -> acquisition -> saved output path.
6. Report separately: local code complete, tests pass, pushed, CI pass, real-source E2E pass.

Do not discard already-working Codex UI or orchestration simply because the lower-level acquisition capability now exists.