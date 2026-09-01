# Novel Acquisition v3 — 免费电子书源交付

交付日期：2026-09-01
分支：`novel-acquisition-v1-product`
前置：v2 镜像站框架（见 `V2_PRODUCT_DELIVERY.md`）。

## 本次新增能力

| 能力 | 说明 |
| --- | --- |
| Gutenberg 电子书源 | `gb://<id>`：OPDS 搜索（`/ebooks/search.opds/`）+ EPUB/TXT 下载，稳定公版书源 |
| Libgen 电子书源 | `libgen://<镜像>/<md5>`：经典 HTML 协议（搜索表格解析 + 下载重定向链），多镜像探活 failover |
| Anna's Archive 源 | `annas`：公开搜索页 + 镜像池（`.org/.se/.li/.gs/.nz`）探活；当前被指纹挑战拦截时明确报错 |
| Z-Library 源 | `zlib`：opt-in 账号源，需 `ZLIB_DOMAIN` + `ZLIB_COOKIE` 配置，未配置时报明确错误 |
| 源分组 | `global`（国内直连：Gutenberg）/ `overseas`（海外网络+镜像：Libgen/Anna's/ZLib），`ebook search --group` 过滤 |
| `ebook` 命令组 | `ebook search` / `ebook get` / `ebook add` |
| EbookFileAdapter | 单文件电子书（EPUB/PDF/MOBI/AZW/DJVU/TXT）内容寻址入库 canonical，进适配器链；格式检测按文件魔数（PK/PDF），拒绝 HTML 假文件 |
| doctor 扩展 | `novel-acquire doctor` 输出电子书源分组、镜像存活数、配置状态 |

## 关键实现

- `src/novel_acquisition/ebook.py`：`EbookSource` 抽象（`group` + `mirror_bases()`）+ `GutenbergSource` + `LibgenSource` + `AnnaArchiveSource` + `ZLibrarySource` + `search_ebooks(..., groups=)` + `ebook_sources_status()`。
- Libgen 解析兼容两种真实布局：经典版（`# | 作者 | 标题…`，md5 链接列）与 `.li` 变体（标题=首列 `edition.php` 锚文本，作者从 title 属性 `作者 - 标题 (出版社)` 提取）；搜索路径在 `search.php` / `index.php` 间回退。
- 下载诚实性：任何返回”HTML 而非文件”的镜像都明确报错并给提示，不假装成功；`_detect_extension` 按文件魔数判定 epub/pdf。

## 实跑证据

- **Gutenberg 全链路真实跑通**（本机实测）：
  - `ebook search “Dream of the Red Chamber”` → `gb://9603`《Hung Lou Meng…》/ `gb://9604`
  - `ebook get gb://9603` → 497,451 字节有效 EPUB 内容寻址入库，交付 `D:\Downloads\红楼梦-英译-9603.epub`
  - 适配中实证两个线上变化：旧 `/search.atom/` 端点废弃（404）→ 现役 `/search.opds/`；OPDS entry id 带 `.opds` 后缀
- **Libgen 搜索真实跑通**（本机实测，libgen.li 镜像）：
  - `ebook search 活着 --source libgen` → 命中《活着》余华等多个结果，md5 定位符 `libgen://libgen.li/<md5>`
  - **下载受限**：libgen.li 的 `get.php`/`ads.php`/`file.php` 均返回 HTML 壳（20453B，需交互会话），`libgen.lc` 不可达——工具如实报错并提示（经典镜像可达的网络/代理下可直接下载）
  - 探测意外收获：经典 `libgen.rs/is/st` 与 `annas-archive.org` 本机不可达，但 `libgen.li`、`annas-archive.li/.gs` 可达（doctor 可见）
- **Anna's Archive**：`search` 遇到指纹挑战页（fingerprint JS）→ 明确报”返回无结果/受限”，诚实标注
- **Z-Library**：未配置时明确报 `需要 ZLIB_DOMAIN + ZLIB_COOKIE`
- 单测：69/69 OK（新增源分组、Anna 解析、ZLib 未配置、doctor 结构等用例；本地 HTTP server 模拟各源链路）

## 使用示例

```bash
novel-acquire ebook search 活着 --source libgen --json
novel-acquire ebook search 红楼梦 --group global          # 只走国内直连源
novel-acquire ebook search 活着 --group overseas           # 海外源（镜像/代理环境）
novel-acquire ebook get gb://9603 --output ./lib --json
novel-acquire ebook add “D:\下载\某书.epub” --output ./lib
novel-acquire doctor                                        # 看各电子书源分组与镜像存活
```

## 已知边界

- `ebook get gb://<id>` 默认 epub；Libgen 直连定位符默认格式按条目实际格式判定（魔数）。
- 海外源（Libgen/Anna's/ZLib）在需要翻墙的网络里可直接可用；当前网络下 Libgen 搜索可用、下载受限，Anna's 被指纹挑战拦截——均如实报告，不冒充成功。
- Z-Library 涉及账号与限额，启用与否由用户自行拍板并承担账号风险。