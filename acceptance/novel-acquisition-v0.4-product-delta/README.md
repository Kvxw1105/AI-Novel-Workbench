# v0.4 Book-name Acquisition Product Delta

Apply this directory after the accepted v0.3 delta. It adds only the product orchestration layer; v0.3 Discovery, the v0.2.2 Canonical Core, and Spirit site capabilities remain the baseline.

```powershell
pip install novel-downloader-spiritlhl
pip install .

novel-acquire get "刀剑神皇" --author "乱世狂刀" --json
novel-acquire get "刀剑神皇" --candidate "<site>:<book_id>" --format md txt epub html --output ./library
```

When multiple exact candidates remain, `get` exits with code `3` and returns the candidate IDs without starting acquisition. Pass one returned ID through `--candidate` to continue.

Canonical `manifest.json`, Markdown, and TXT remain owned outputs. Human TXT/EPUB/HTML resource files are produced by Spirit's native `export_book()` implementation. Every successful result reports absolute saved paths.

