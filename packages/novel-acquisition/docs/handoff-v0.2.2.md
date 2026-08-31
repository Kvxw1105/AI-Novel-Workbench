# Handoff v0.2.2 — Remote live-acceptance harness

## Current state

Stage remains `VERIFY`. Local/packaging gates are PASS. `TST-007` (two distinct real-site live E2E sources) remains BLOCKED, not failed.

## Remote validation harness created

- Repository: `Kvxw1105/AI-Novel-Workbench`
- Validation branch: `novel-acquisition-live-acceptance`
- Head commit: `658f438d36897f769fbbe1ae6d1680dec5f80aab`
- Draft PR: `#11` — `CI: Novel acquisition live acceptance`
- Main branch was not modified.
- Branch contains the sealed `novel-acquisition-core-v0.2.1.zip` under `acceptance/` plus `.github/workflows/novel-acquisition-live-acceptance.yml`.

## What remains

The GitHub App writes did not create an Actions workflow run/check. The remaining action is a manual `workflow_dispatch` / UI `Run workflow` trigger for **Novel Acquisition Live Acceptance** on branch `novel-acquisition-live-acceptance`.

Acceptance is complete only when the run returns success and the uploaded `novel-acquisition-live-acceptance` artifact contains `live-verification-report.json` with overall `status: PASS`, with both distinct sources passing and at least two chapters per source.

## Do not do

- Do not merge PR #11 just to trigger validation.
- Do not downgrade TST-007 to PASS without the actual Actions JSON evidence.
- Do not replace the two distinct site requirement with two books from one site.
