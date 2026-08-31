# v0.3 Product Acceptance — ACCEPTED

- Stage: `ACCEPT`
- Product gates: `7/7 PASS`
- Final live run: `33374452199`
- Verified head: `5373806bc74885527742322a2c7735069f5aa355`
- Evidence artifact: `novel-acquisition-v0.3-live-evidence` (`9751323463`)
- Artifact digest: `sha256:7548dd97dbef44036d993cbb8235b0ccf1bfcc4e98227096291f46f18e9a81f9`

## Discovery — PASS

Real live query: `三体`

- `result_count = 20`
- results include `三体全集（全三册）`
- author: `刘慈欣`
- site: `qidian`
- book_id: `1001535146`
- acquisition locator: `spirit://qidian/1001535146`
- `rights_status = unknown`
- `access_status = unknown`
- no copyright/rights refusal occurred

The Discovery implementation WRAPS `spiritLHLS/novel-downloader`'s existing multi-site `plugins.search.search()` capability. Novel Acquisition Core does not implement local per-site searchers.

## Two-site acquisition regression — PASS

GitHub Actions run `33374452199` re-ran the Codex-proven acquisition paths under the assembled v0.3 build:

1. `spirit://n17k/1318165`
   - title: `屠神噬魔`
   - chapters: 2
   - adapter: `spirit-novel-downloader`
   - raw fidelity: `upstream-saved-html`
   - status: PASS

2. `spirit://quanben5/sidamingzhu`
   - title: `四大名著`
   - chapters: 2
   - adapter: `spirit-novel-downloader`
   - raw fidelity: `upstream-saved-html`
   - status: PASS

Overall `live-verification-report.json` status: `PASS`.

## Final judgment

The first-stage product acceptance endpoint is complete: **7/7 PASS**.

The product can now distinguish Discovery from Acquisition: a modern copyrighted work can be found and returned as structured metadata without a global refusal, while acquisition remains a separate route. Existing Canonical Store, immutable Raw Archive, provenance and completeness gates remain intact, and commodity multi-site search/download capability is delegated to the replaceable Spirit upstream instead of being reimplemented locally.
