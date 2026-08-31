# Book-name Acquisition Product Acceptance

## Current status

- Baseline Novel Acquisition Core v0.3: `ACCEPT 7/7` (unchanged).
- v0.4 product orchestration: `ACCEPT` — locally and remotely live verified.
- Branch: `novel-acquisition-live-acceptance`.
- Verified implementation head: `32ef2612c667c2f347f8c3b22441fa55f7acb1f4`.
- GitHub Actions run: `33379916394` — `success`.
- Actions job: `99449705596` — all steps passed in 43 seconds.
- Evidence artifact: `novel-acquisition-v0.4-bookname-evidence` (`9753344451`).
- Artifact digest: `sha256:97e8f199545b092fce86e78597eec20396e6547ea4c6f1dfd5d2787d49805b46`.

## KEEP / WRAP / REPLACE / DELETE

The detailed audit is in `acceptance/CODEX_BOOKNAME_ACQUISITION_AUDIT.md`.

- KEEP: v0.3 Discovery contract, Canonical models, Raw Archive, provenance, completeness checks, existing application code.
- WRAP: Spirit `plugins.search.search()`, registered site client acquisition, and native TXT/EPUB/HTML `export_book()`.
- REPLACE: no duplicate local site searcher/downloader/exporter existed in the audited worktree.
- DELETE: none.

## Implemented product flow

```text
book name
  -> Spirit multi-site discovery candidates
  -> deterministic title/author/source matching
  -> explicit selection when ambiguous
  -> spirit://site/book_id acquisition
  -> immutable Raw + Canonical storage
  -> Canonical MD/TXT
  -> Spirit native TXT/EPUB/HTML
  -> absolute saved paths
```

`rights_status=unknown` and `access_status=unknown` remain discoverable and do not suppress acquisition attempts. Source/access/export failures are reported at their actual stage and preserve candidates plus any already-saved Canonical paths.

## Deterministic evidence

A final clean assembled v0.4 environment without the optional Spirit dependency passed **41/41 tests** in 4.238 seconds with exit code `0`. Focused live-environment regressions additionally passed:

- candidate revalidation/orchestration: 7/7;
- Spirit exporter/resource-path contract: 3/3;
- candidate resolution: 6/6;
- CLI product behavior: 4/4.

The remote v0.4 CI run must independently reproduce the suite before CI is marked PASS.

## Local real-source E2E evidence

Query and selection:

- query: `刀剑神皇`;
- selected title: `刀剑神皇`;
- author: `乱世狂刀`;
- site: `quanben5`;
- book ID: `daojianshenhuang`;
- locator: `spirit://quanben5/daojianshenhuang`;
- bounded acquisition: first 2 accessible chapters.

Result:

- `status=completed`, `stage=completed`, command exit `0`;
- manifest chapter count: 2;
- both Raw HTML files exist and their calculated SHA-256 values match the manifest;
- Canonical `full.md` and `full.txt` exist;
- Spirit native TXT exists;
- Spirit native EPUB exists;
- Spirit native HTML directory exists with `index.html`, two chapter HTML pages, CSS, JavaScript and cover media.

Local Raw SHA-256 evidence:

- chapter 1: `cc67dda088df0c2b660a4b36ff88f95e9c7c30259d53807f8ce620e2fd46fa6a`;
- chapter 2: `21bf218f458fc177064163493c964daed3966c8bf1c399c6f8af89a2a9ec5ed1`.

Canonical export SHA-256 evidence:

- `full.md`: `879692302a927b43ea525f78e7b022b9af8b2d42a4d060c0fa683f63bb8bd5fb`;
- `full.txt`: `af227062f37e142668a04389fd2ddc8d706fbbaff34989cbedb901879cc2e517`.

Spirit resource evidence:

- TXT SHA-256: `b83286989840641f31c221ff59e0e3e7b8d5188980547f39589842d7d7b4d002`;
- EPUB SHA-256: `2d20cbfd31ec403842a6da4223d4140e32595f6201e1265c65dd5a2e9b72456e`;
- HTML: directory export with `index.html` (1143 bytes).

## Remote evidence verification

The final Actions artifact was downloaded and checked independently after the workflow completed:

- result JSON: `status=completed`, `stage=completed`;
- title/author/source: `刀剑神皇` / `乱世狂刀` / `quanben5:daojianshenhuang`;
- manifest: 2 chapters;
- both artifact Raw HTML files exist and their recalculated SHA-256 values match manifest records:
  - `1de08fec212b43bb103106b98a0aef12629adaea716ea4a37998a2edc7b05b10`;
  - `3836fb95613d563fa73afabb9246b256fc349584968d434e6aaca084b3593fc0`;
- artifact contains chapter Markdown, Canonical `full.md` / `full.txt`, Spirit TXT / EPUB, and the complete HTML directory with `index.html`.

Final product judgment: **book-name acquisition orchestration ACCEPT; remaining acceptance work: 0**.
