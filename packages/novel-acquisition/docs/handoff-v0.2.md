# Handoff v0.2

## Current truth

- Stage: `VERIFY`
- MVP acceptance: `5/6` gates PASS, about `83%`
- Do **not** mark `ACCEPT` yet.
- Sole remaining gate: `G5 Live Site E2E` — two distinct public/public-domain/authorized real-site sources must each complete a multi-chapter installed-CLI run.

## Implemented in v0.2

- Optional isolated `spiritLHLS/novel-downloader` bridge via `spirit://<site>/<book_id>`.
- Direct import of an existing Spirit `raw_data/<site>/<book_id>` cache.
- Contract normalization from `book_info.raw.json` + `chapter.raw.sqlite` into the owned Canonical Store.
- Fail-closed checks for missing chapters, `accessible=false`, `need_refetch=true`, and empty content.
- Raw fidelity tracking: prefer upstream-saved HTML; otherwise retain a lossless serialized SQLite-row snapshot and label it `upstream-parsed-cache`.
- Volume structure preservation into canonical chapter metadata and whole-book exports.
- Machine-readable `novel-acquire verify-live` acceptance command.

## Verification evidence

```text
PYTHONPATH=src python -m compileall -q src tests
PYTHONPATH=src python -m unittest discover -s tests -v
=> 12 tests PASS
```

Final wheel:

```text
dist/novel_acquisition_core-0.2.0-py3-none-any.whl
SHA-256 2e4c1764f4c5182ef80e543964639d02aeaf56f48f46be390e8a8cba3a9fb27d
```

Fresh-venv installed smoke evidence:

- local two-chapter E2E: PASS
- Spirit-cache two-chapter E2E: PASS
- volume preservation in installed `full.md`: PASS
- live verifier without optional upstream: FAIL with exit code `1` and machine-readable report, as intended

## Current blocker

The current execution container cannot resolve PyPI/network DNS, so `novel-downloader-spiritlhl` cannot be installed here. This blocks only external live evidence; it does not invalidate the offline contract tests or installed-core tests.

## Final acceptance command

Run in a network-capable Python 3.11+ environment with `novel-downloader-spiritlhl` installed:

```bash
novel-acquire verify-live \
  spirit://<authorized-site-a>/<book-id-a> \
  spirit://<authorized-site-b>/<book-id-b> \
  --ack-authorized \
  --output ./live-verification-data \
  --report ./live-verification-report.json
```

Acceptance requires exit code `0` and JSON `status: PASS`. The verifier checks at least two chapters per source, source IDs, immutable raw SHA-256, exports, provenance, and `upstream_raw_fidelity=upstream-saved-html`.

## Next three actions

1. Choose two clearly public/public-domain/authorized sources supported by the optional upstream.
2. Run the exact command above and retain `live-verification-report.json` as `EVD-*` evidence.
3. If and only if both sources PASS, update `TST-007`, `G5`, and ProjectCase stage from `VERIFY` to `ACCEPT`; otherwise fix only the failing adapter/source contract and rerun G5.
