# Handoff v0.1

## Current state

A working vertical slice exists and is locally verified.

Flow:

```text
local file/directory OR public HTML URL
  -> AcquisitionAdapter
  -> AdapterBook / RawChapter
  -> immutable SHA-256 raw archive
  -> canonical manifest.json
  -> normalized chapter Markdown
  -> full.md / full.txt
```

## Verified commands

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m compileall -q src tests
python -m pip wheel . --no-deps --no-build-isolation -w dist
```

The wheel was installed into a clean virtual environment and its `novel-acquire` CLI completed the sample ingestion.

## Important files

- `src/novel_acquisition/models.py` — owned canonical schema
- `src/novel_acquisition/adapters/base.py` — source adapter boundary
- `src/novel_acquisition/storage.py` — immutable raw archive + canonical persistence
- `src/novel_acquisition/adapters/local.py` — local HTML/TXT/MD vertical slice
- `src/novel_acquisition/adapters/web.py` — one-page generic HTML adapter
- `.projectos/projectcase.json` — project truth/state

## Next executable slice

Implement an **optional** wrapper adapter for `spiritLHLS/novel-downloader` without importing its classes into core models. Validate the upstream package's actual downloaded/cache artifact contract first, then translate it into `AdapterBook`/`RawChapter`.

Do not copy upstream site code into the core. The upstream repository reports an MIT license in GitHub metadata, while its README also states a non-commercial-use restriction; keep this as an unresolved distribution/commercial-use risk until the terms are reconciled.

## Known gaps

- Generic Web Adapter is a single-page extractor, not a site crawler.
- No login/Cookie flow, search, resume queue, EPUB exporter, OCR, or site-specific adapter yet.
- Author/book metadata extraction is intentionally minimal.
- HTML extraction uses conservative heuristics and needs site-specific adapters for high precision.
- URL policy is suitable for a local CLI; before exposing a web service, add SSRF/private-network restrictions.
