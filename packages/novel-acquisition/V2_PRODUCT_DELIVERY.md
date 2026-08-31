# Novel Acquisition v2 — 镜像站框架与追更能力交付

交付日期：2026-09-01
分支：`novel-acquisition-v1-product`
前置：v1 已交付正式包、进程内引擎适配、宽松交付模式（见 `V1_PRODUCT_DELIVERY.md`）。

## 本次新增能力

| 能力 | 说明 |
| --- | --- |
| 镜像站框架 | 配置化多站镜像抓取：站点注册表、探活、自动 failover、重试退避、断点续抓 |
| mirror 适配器 | `mirror://<site>/<book_path>` 进入标准适配器链，canonical 入库与引擎路径一致 |
| 引擎失败自动降级 | `novel-acquire get` 主引擎失败时自动跨镜像站搜索书名并兜底交付，结果带警告 |
| `novel-acquire update` | 追更命令：按 manifest 记录的位置重抓新章节、重建 canonical 导出，raw 缓存复用 |
| `novel-acquire doctor` | 站点体检：探测全部镜像站存活、检查引擎安装状态 |
| 搜索进程内化 | 移除 discovery 子进程 runner，直接调用上游 `search` API（带总超时） |
| 缺章上报 | 宽松模式跳过的章节以“缺章（原因）：…共N章”写入结果警告 |
| 泛化抓取工具 | `tools/mirror_fetch.py` 取代单站 `quick_biquge520.py`（已删除） |

## 镜像站注册表（src/novel_acquisition/mirror.py）

| key | base_url | 说明 |
| --- | --- | --- |
| biquge520 | https://www.biquge520.net | `/6/6475` 风格路径 |
| biquge5 | https://www.biquge5.com | `/6_6475` 风格路径，与 spirit book_id 一致 |

- 每个站点可配：搜索端点、标题后缀清洗、显式页面编码（默认 utf-8，实测 biquge5/biquge520 均为 UTF-8，编码探测在小页面时不可靠，因此显式声明优先）。
- 搜索解析真实 `<dl>` 结果块，提取作者/最新章节/连载状态，清洗 `[分类]` 前缀与 `(副标)` 后缀。
- 候选挑选偏好主版本：精确标题 > 无副标括号 > 目录号更短（如 `/6_6475` 优于 `/121_121162`）。

## 实跑证据（真实站点，非本地 mock）

- 全书交付：`tools/mirror_fetch.py 刀剑神皇 --author 乱世狂刀`
  - 输出 `D:\Downloads\刀剑神皇-v2-mirror.txt`
  - 1384 章，11,882,736 bytes，约 390.6 万非空白字符
  - 章节标记齐全：`0001、洗剑池边换新生` … `0140、大结局`，结尾含 `我的新书【圣武星辰】上传了`
  - 自动搜索选中主版本 `mirror://biquge5/6_6475`（而非书坊版 `/121_121162`）
- 断点续抓：重复运行全 skip、秒级完成
- canonical 入库：`mirror://biquge5/6_6475` → `mirror-web` 适配器 → 1384 章，复用 raw 缓存 11.6s
- 追更：`novel-acquire update <manifest>` 复用 raw 缓存 18.5s，状态 `current`（429s 旧行为：未记录 raw 根导致全量重抓，本次修复为 manifest 记录 `mirror_raw_root`）
- 体检：`novel-acquire doctor` 两镜像站存活，引擎已安装
- 搜索：`novel-acquire search 刀剑神皇 --mirror` 返回 4 个精确书名镜像候选（主版本靠前）+ 引擎候选

## 常用命令

```bash
# 全链路书名获取（引擎失败自动镜像兜底）
novel-acquire get 刀剑神皇 --author 乱世狂刀 --output ./lib --format txt --json

# 追更
novel-acquire update ./lib/<book>/manifest.json --json

# 站点体检
novel-acquire doctor

# 搜索引擎 + 镜像混合候选
novel-acquire search 刀剑神皇 --mirror

# 独立镜像抓取工具（续抓/多站兜底）
python tools/mirror_fetch.py 刀剑神皇 --author 乱世狂刀 --output out.txt
python tools/mirror_fetch.py --list-sites
```

## 测试

- `python -m unittest discover -s tests -v` → **55/55 OK**
- 新增 `tests/test_mirror.py`（本地 HTTP server 模拟真实镜像站：搜索解析、分页、多页章节、续抓、canonical 入库、resume）
- 新增 `tests/test_update_cli.py`（update/doctor CLI 契约）
- 原编排测试注入离线镜像降级桩，失败路径不再触碰真实网络

## 已知边界

- 镜像站注册表当前 2 站；站点失效/改版时在 `MIRROR_SITES` 增改配置即可，解析逻辑共用。
- `--mirror` 搜索会触发真实网络探测（约 2×8s 超时预算），`search` 命令默认不启用。
- mirror 路径的 epub/html 资源导出仍依赖上游引擎 exporter；镜像书以 canonical md/txt 为交付主体。