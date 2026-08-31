# v0.3 Discovery Delta

Apply this directory over the already accepted `novel-acquisition-core-v0.2.2-final.zip` baseline.

The delta adds first-class book discovery by WRAPPING the existing `spiritLHLS/novel-downloader` multi-site search API. It does not replace the Codex-verified acquisition core or reimplement site searchers.

After overlay:

```bash
pip install novel-downloader-spiritlhl
pip install .
novel-acquire search 三体
```

`rights_status=unknown` remains discoverable. Acquisition restrictions affect only the acquisition route, not whether a book can be found.
