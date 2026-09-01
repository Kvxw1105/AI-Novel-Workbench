# Novel Acquisition v3 — 免费电子书源交付

交付日期：2026-09-01
分支：`novel-acquisition-v1-product`
前置：v2 镜像站框架（见 `V2_PRODUCT_DELIVERY.md`）。

## 本次新增能力

| 能力 | 说明 |
| --- | --- |
| Gutenberg 电子书源 | `gb://<id>`：OPDS 搜索（`/ebooks/search.opds/`）+ EPUB/TXT 下载，稳定公版书源 |
| Libgen 电子书源 | `libgen://<镜像>/<md5>`：经典 HTML 协议（`search.php` 表格 + `get.php` 重定向链），多镜像探活 failover |
| `ebook` 命令组 | `ebook search` / `ebook get` / `ebook add` |
| EbookFileAdapter | 单文件电子书（EPUB/PDF/MOBI/AZW/DJVU/TXT）内容寻址入库 canonical，进适配器链 |
| 本地电子书入库 | `ebook add <文件>`：文件名→条目，SHA-256 去重归档 |

## 关键实现

- `src/novel_acquisition/ebook.py`：`EbookSource` 抽象 + `GutenbergSource` + `LibgenSource` + `search_ebooks()` 聚合。Libgen 按真实列序解析（`# | 作者 | 标题 | …`），下载走 `get.php`/`ads.php` 跟随重定向并跨文件服 failover。
- `src/novel_acquisition/adapters/ebook_file.py`：无章节模型的文件级入库，整文件作为 RawAsset（内容寻址），manifest 携带 `ebook_format` / `ebook_source_id` / `ebook_size_bytes`。
- CLI 参考：`ebook search 书名 --source gutenberg|libgen`；`ebook get gb://9603 --format epub`；`ebook add 本地.epub`。

## 实跑证据

- **Gutenberg 全链路真实跑通**（本机实测）：
  - `ebook search "Dream of the Red Chamber"` → 命中 `gb://9603`《Hung Lou Meng, or, the Dream of the Red Chamber》（红楼梦英译本 Book I）、`gb://9604`（Book II）
  - `ebook get gb://9603` → 497,451 字节有效 EPUB（`PK\x03\x04` magic + `mimetype` 校验通过）内容寻址入库，交付 `D:\Downloads\红楼梦-英译-9603.epub`
  - 适配过程中实证了两个线上变化：旧 `/ebooks/search.atom/` 端点已废弃（404），现役为 `/ebooks/search.opds/`；OPDS entry id 带 `.opds` 后缀
- **Libgen**：逻辑与解析经本地离线测试全绿（搜索表 + 302 下载链）；本机网络无法到达任何经典 mirror（`libgen.rs/is/st/li`、`gen.lib.rus.ec` 全部超时，`libgen.me` 为 Nuxt SPA 无公开 HTML 接口），故未做真实下载验证——镜像可达的网络环境（或代理）下直接可用
- 单测：64/64 OK（新增 `tests/test_ebook.py` 8 个用例，本地 HTTP server 模拟 Gutenberg OPDS/下载与 Libgen 表格/302）

## 使用示例

```bash
novel-acquire ebook search 活着 --source libgen --json
novel-acquire ebook get gb://9603 --output ./lib --json
novel-acquire ebook add "D:\下载\某书.epub" --output ./lib
```

## 已知边界

- `ebook get gb://<id>` 默认格式 epub（`--format txt` 取纯文本版）；标题默认回退 `gutenberg-<id>`（直连下载未带书名时），搜索结果带真实书名。
- Libgen 镜像域名漂移是常态：`LIBGEN_MIRRORS` / `LIBGEN_FILE_MIRRORS` 可配置；`_live_mirror()` 每次搜索先探活。
- 电子书源聚焦“文件归档 + 索引”，不做正文全文提取（EPUB 内部章节解析留作后续；文本类 txt/md 可直接进 LocalPathAdapter 走章节模型）。