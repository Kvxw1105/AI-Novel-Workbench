# Novel Acquisition Core v0.2.2 — Final Acceptance

- Current stage: `ACCEPT`
- Gate: `6/6`
- Completion: `100%`; MVP acceptance endpoint reached
- TST-007 / G5: `PASS`
- GitHub Actions run: `33331368102`
- Run URL: https://github.com/Kvxw1105/AI-Novel-Workbench/actions/runs/33331368102
- Workflow conclusion: `success`
- Workflow head: `8fb8bb276b83c34a3b9b3420fa1cd894813241dc`
- Observed at: `2026-08-30T19:37:25.392153+00:00`

## Live sources

| Site key | Book id | Canonical book id | Chapters | Report | Raw fidelity |
| --- | --- | --- | ---: | --- | --- |
| `n17k` | `1318165` | `book-ffde4e3ce349` | 2 | PASS | `upstream-saved-html` |
| `quanben5` | `sidamingzhu` | `book-d4d506e0f66f` | 2 | PASS | `upstream-saved-html` |

The installed CLI verified Raw SHA-256 integrity, distinct source IDs, upstream provenance, both manifests, and non-empty Markdown/TXT exports before returning overall `PASS`.

## Compatibility fix and regression evidence

The upstream package stores saved pages in `debug/<site>/html/`. The Spirit isolation layer now recognizes that current layout while retaining legacy root-layout compatibility. A regression test was added using the real directory shape.

- Full local suite: `16/16 PASS`
- Rebuilt wheel SHA-256: `9e4896b1ad50a144781c9f95203671546577ce24fbf9280598cfc9c5b41a6ea2`
- Clean virtual environment: wheel install, local two-chapter ingest, manifest inspect, and MD/TXT export smoke all passed
- `main` was not modified; PR #11 remains unmerged

## Remaining distance

Distance to the first acceptance endpoint: `0/6` gates remaining.
