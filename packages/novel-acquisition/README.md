# Novel Acquisition

> 输入书名，拿回整本书。多源发现 → 候选解析 → 引擎/镜像双通道获取 → 规范存档 → 人类可读导出。

`novel-acquisition` 是 [AI-Novel-Workbench](../../) 的内容获取模块，也是一条独立可用的命令行产品：按书名搜索全网场源、自动选中目标、抓取全文并落成带溯源与校验的规范存档（Canonical）以及 TXT / Markdown / EPUB / HTML 导出。

设计核心一句话：**能交付先交付，缺什么明说，绝不“假装成功”。** 引擎失败自动降级镜像站，缺章如实上报，每个结果报告绝对保存路径。

## 特性

- **书名优先全链路**：`search` → 候选解析 → 自动/手动选定 → 获取 → 存档 → 报告路径
- **双通道获取**：
  - 进程内直驱 [spiritLHLS/novel-downloader](https://github.com/spiritLHLS/novel-downloader) 引擎（几十个站点），可调并发/超时/持久化工作区
  - 配置化镜像站框架（探活、多站 failover、重试退避、断点续抓），引擎失败或过慢时兜底
- **规范存档**：内容寻址 raw 存档、逐章 SHA-256、来源溯源、`manifest.json` / `metadata.json`
- **宽松交付 + 显式警告**：缺章不吞结果，以结构化警告上报；严格完整性检查保留给验收场景
- **追更**：`update` 按 manifest 记录的位置续抓新章节、重建导出，raw 缓存复用
- **站点体检**：`doctor` 一键探测镜像站存活与引擎状态
- **免费电子书源**：`ebook` 命令组——Project Gutenberg（稳定公版书源）+ Libgen（聚合离线库，多镜像 failover），单文件 EPUB/PDF/MOBI 本地入库
- **进程内搜索**：无子进程开销，直接调上游搜索 API
- **零版权门禁**：发现结果原样展示，用户自主决策；仅在实际获取/导出阶段报告访问问题

## 安装

Python 3.11+。

```bash
# 核心包（必选）
python -m pip install -e packages/novel-acquisition

# 引擎通道（可选，字符串搜索与几十个站点的下载都走它）
python -m pip install novel-downloader-spiritlhl
```

不装引擎不影响核心命令：镜像通道、canonical 存档、导出、追更、体检全部可用。

## 快速开始

```bash
# 1) 按书名发现候选（引擎 + 镜像混合）
novel-acquire search 刀剑神皇 --mirror

# 2) 整本书（引擎失败自动镜像兜底）
novel-acquire get 刀剑神皇 --author 乱世狂刀 --output ./library --format txt epub html --json

# 3) 结果里会给出 manifest 与所有导出文件的绝对路径
novel-acquire inspect ./library/<book>/manifest.json
```

输出示例（`--json`）：

| 字段 | 说明 |
| --- | --- |
| `status` | `completed` / `completed_with_warnings` / `ambiguous` / `not_found` / `failed` |
| `selected_candidate` | 命中的 `<site>:<book_id>` 与来源定位符 |
| `manifest_path` | 规范存档入口 |
| `canonical_exports` | Markdown / TXT 完整导出 |
| `resource_exports` | 引擎侧 TXT / EPUB / HTML 原生导出 |
| `warnings` | 缺章、缺失格式、降级交付等如实说明 |

多本同名书时会以退出码 `3` 返回候选清单，把其中一个 ID 通过 `--candidate <site>:<book_id>` 传回即可继续。

## 命令参考

| 命令 | 作用 |
| --- | --- |
| `novel-acquire search <书名> [--mirror]` | 发现候选；`--mirror` 追加镜像站候选 |
| `novel-acquire get <书名> [--author] [--site] [--candidate] [--format] [--max-chapters] [--json]` | 按书名完整获取 |
| `novel-acquire ingest <locator>` | 直接入库：本地路径 / 公开页面 / spirit 缓存 / `mirror://<site>/<book_path>` / `spirit://<site>/<book_id>` |
| `novel-acquire update <manifest.json> [--json]` | 追更：续抓新章节并重建导出 |
| `novel-acquire doctor [--json]` | 镜像站点体检 + 引擎状态 |
| `novel-acquire ebook search <书名> [--source gutenberg|libgen] [--json]` | 搜索免费电子书源 |
| `novel-acquire ebook get <gb://id | libgen://镜像/md5> [--format epub|txt|pdf|mobi] [--json]` | 下载电子书并入库 |
| `novel-acquire ebook add <本机电子书文件> [--json]` | 本地 EPUB/PDF/MOBI 文件入库 |
| `novel-acquire inspect <manifest.json>` | 打印存档摘要 |
| `novel-acquire verify-live <sources...> [--ack-authorized]` | 双源验收门禁（严格模式） |

### 独立镜像抓取工具

```bash
python packages/novel-acquisition/tools/mirror_fetch.py --list-sites
python packages/novel-acquisition/tools/mirror_fetch.py 刀剑神皇 --author 乱世狂刀 --output out.txt
python packages/novel-acquisition/tools/mirror_fetch.py --site biquge5 --book-path /6_6475 --output out.txt
```

工具带断点续抓：重复运行只补齐缺失章节，秒级完成。

## 架构

```text
DiscoveryService ──> 引擎搜索 API（进程内）
       │                        or 镜像站搜索（按书名）
       ▼
ResolutionService ──> 打分 / 站点过滤 / 明确候选
       ▼
AcquisitionService ──> 适配器链
       ├─ SpiritCachePathAdapter     已下载的引擎缓存
       ├─ LocalPathAdapter           本地目录
       ├─ SpiritNovelDownloaderAdapter   引擎（进程内直驱）
       ├─ MirrorWebAdapter           镜像站框架（mirror://）
       └─ GenericWebPageAdapter      公开网页
       ▼
BookStore ──> 内容寻址 raw + manifest.json + exports/{full.md, full.txt}
```

镜像站框架（`mirror.py`）：

```text
站点注册表 ── 探活 ── 按书名搜索（<dl> 结果块解析） ── 主版本优先选中
   └─ 并发抓取（重试退避）─ 断点续抓（raw 缓存）─ 跨站 failover
```

新增镜像站只需在 `MIRROR_SITES` 注册表加一条配置（域名、搜索端点、路径风格、编码）。

## 测试

```bash
python -m unittest discover -s packages/novel-acquisition/tests -v
```

- 55 个用例（Python 3.11 / 3.12）
- 镜像站用例跑本地 HTTP server 模拟真实站点：搜索解析、分页、多页章节、续抓、canonical 入库全覆盖
- CI：`.github/workflows/novel-acquisition-package.yml`，双 Python 版本矩阵

## 真实交付证据

- 《刀剑神皇》全文经镜像通道交付：1384 章，约 390 万非空白字符，章节标记完整（`0001、洗剑池边换新生` … `0140、大结局`）
- 引擎两章验收、双源 live 验收此前已在旧分支的 Actions 中通过（证据见 `acceptance/`）

## 路线图

- [ ] 书籍级缓存命中与断点续抓下沉到引擎路径
- [ ] 连载书架：`list` / `status` 批量管理已入库书目
- [ ] 镜像站点健康历史与自动优先级
- [ ] 镜像书 EPUB 本地生成（不依赖引擎 exporter）
- [ ] Windows 托盘/桌面壳（Local-first）

## 许可与边界

- 本模块是有志于小说内容研究、备份与个人阅读的工具；请尊重各站点服务条款与作品版权，仅获取你有权保存的内容。
- 镜像站域名与页面结构可能变化，站点失效时在注册表增改配置即可，解析逻辑与存储层不变。

> 维护状态：个人工具产品化进行中，接口可能演进。欢迎把使用中发现的问题开成 Issue。