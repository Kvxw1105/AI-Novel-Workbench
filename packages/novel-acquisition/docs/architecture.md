# Architecture v0.2

## Main flow

```text
Source
  -> AcquisitionAdapter
  -> AdapterBook / RawAsset / RawChapter
  -> BookStore
      -> immutable content-addressed raw archive
      -> canonical manifest.json
      -> normalized chapter markdown
      -> full.md / full.txt
```

## Owned core

项目自己掌握：

1. `Book` / `Chapter` / `SourceRef` Canonical Schema；
2. 不可覆盖的 SHA-256 Raw Archive；
3. Adapter 边界与失败语义；
4. 标准化与导出编排；
5. 上游 provenance（来源、site、book id、原始证据 fidelity）；
6. 卷级结构保真：上游 volume 信息进入 Canonical Chapter metadata，并在整书导出中恢复。

## Replaceable upstreams

站点爬虫、Cookie/登录、OCR、浏览器自动化和站点适配规则属于外围能力。核心不导入这些项目的数据类，也不要求其成为运行时必需依赖。

### spiritLHLS integration

```text
spirit://<site>/<book_id>
       ↓
SpiritNovelDownloaderAdapter
       ↓ subprocess isolation
spirit_runner.py
       ↓
novel_downloader registrar/client
       ↓
raw_data/<site>/<book_id>/
  ├── book_info.raw.json
  └── chapter.raw.sqlite
       + debug/<site>/*.html (save_html=true)
       ↓
Spirit cache contract reader
       ↓
AdapterBook
```

上游当前源码明确使用：

- `book_info.raw.json` 保存书籍 metadata；
- `chapter.raw.sqlite` 保存 `id/title/content/need_refetch/extra`；
- `save_html=true` 时保存抓取页，供本项目提升 Raw fidelity。

如果 HTML 原始页不存在，本项目会将 SQLite 行无损序列化为 JSON 作为可重放的“上游缓存原始证据”，并在 metadata 中标记 `upstream_raw_fidelity=upstream-parsed-cache`，不会冒充网站原始 HTML。

## Completeness gate

Spirit 转换进入 Canonical Store 前必须满足：

```text
metadata chapter plan
        =
SQLite chapter rows
        + accessible=true
        + need_refetch=false
        + non-empty content
```

任何一项不成立，采集失败并给出具体章节 ID，不生成一个看起来“完整”的 Canonical Book。
