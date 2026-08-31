# AI Novel Workbench

面向长篇小说创作的**本地优先 AI 工作台**，也是一个已经能干活的内容获取产品。

这个仓库分两个产品模块：**Novel Acquisition（✅ 已可用）** 负责"输入书名 → 拿回整本书"；**创作工作台（🚧 开发中）** 负责把作者写作、AI 协作、故事状态管理与可追溯提交连成一条生产链。获取端先落地，创作端正在向它导入素材。

---

## ✅ Novel Acquisition — 已交付可用

> 按书名获取网文/小说全文：多源发现 → 候选解析 → 引擎/镜像双通道抓取 → 规范存档（raw + SHA-256 + 溯源）→ TXT / Markdown / EPUB / HTML 导出。

```bash
python -m pip install -e packages/novel-acquisition
python -m pip install novel-downloader-spiritlhl   # 可选：引擎通道

novel-acquire search 刀剑神皇 --mirror
novel-acquire get 刀剑神皇 --author 乱世狂刀 --output ./library --format txt epub html --json
```

**核心设计**：能交付先交付，缺什么明说。缺章以结构化警告上报而非吞掉结果；引擎失败自动降级镜像站；每次成功报告绝对保存路径。

| 能力 | 说明 |
| --- | --- |
| 双通道获取 | 进程内直驱开源引擎（几十个站）+ 配置化镜像站框架（探活 / failover / 断点续抓） |
| 规范存档 | 内容寻址 raw、逐章 SHA-256、`manifest.json` / `metadata.json` |
| 追更 | `novel-acquire update` 续抓新章节、重建导出 |
| 体检 | `novel-acquire doctor` 探测镜像站与引擎状态 |
| 真实交付 | 《刀剑神皇》全文 1384 章（约 390 万字）已真实跑通，章节/结尾标记完整 |

完整文档见 [packages/novel-acquisition/README.md](./packages/novel-acquisition/README.md)，交付记录见 `V1_/V2_PRODUCT_DELIVERY.md`。

---

## 🚧 创作工作台 — 开发中

面向长篇小说的本地优先创作环境，作者始终掌握正文 Canon，AI 输出先作为 Candidate。

- Desktop-first、Local-first，同时保留 Web 能力
- 支持手动审批、规则审批和全自动 Commit
- 提供 Project Library、Novel Workspace、Story Studio 与沉浸写作模式
- 将 Prompt、上下文、记忆、评估和 Narrative State 作为正式产品资产

**已打通的本地创作纵切**：

- Project Library 从 SQLite 读取与创建真实项目
- Novel Workspace 自动保存正文，并使用 revision 防止覆盖新版本
- 可替换 Model Adapter 生成独立 Candidate，不直接修改 Canon
- 显式 Accept 原子写入 Canon、Commit、回滚文本与 Narrative State
- FastAPI 重启后仍能恢复项目、正文 revision 与最新状态快照

```text
创建小说 → 规划章节 → 生成候选 → 审阅 → Commit → 更新叙事状态
```

---

## 仓库结构

```text
packages/novel-acquisition/   Python 包：书名获取产品（已交付）
acceptance/                   获取模块的验收证据与增量（历史）
apps/                         创作工作台应用（Electron + React/TS + FastAPI 侧车）
docs/                         设计规格与文档
scripts/                      工程脚本
```

## 技术形态

```text
Electron + React / TypeScript     创作工作台
Python Local Sidecar / FastAPI    创作工作台 API
Python CLI Package                内容获取产品
SQLite                            本地存储
```

## 文档

- [Novel Acquisition 模块文档](./packages/novel-acquisition/README.md)
- [v2 交付记录](./packages/novel-acquisition/V2_PRODUCT_DELIVERY.md)
- [v1 交付记录](./packages/novel-acquisition/V1_PRODUCT_DELIVERY.md)
- [开发规划方案 v0.1](./AI_Novel_Workbench_开发规划方案_v0.1.md)
- [前端设计规格](./docs/superpowers/specs/2026-08-10-ai-novel-workbench-frontend-design.md)

## 本地运行

需要 Node.js 20+、pnpm 与 Python 3.11+。

```powershell
pnpm install
python -m venv apps/api/.venv
apps/api/.venv/Scripts/python.exe -m pip install -r apps/api/requirements-dev.txt
pnpm dev
```

## 状态

> 创作工作台正在快速开发中，接口、目录和数据结构仍可能调整。
> 获取产品已在真实站点跑通全书交付，接口趋向稳定。