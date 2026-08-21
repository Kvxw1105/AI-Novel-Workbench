# AI Novel Workbench

面向长篇小说创作的本地优先 AI 工作台。项目希望把作者写作、AI 协作、故事状态管理、候选比较、质量评估与可追溯提交整合成一条真实可运行的生产链。

## 产品方向

- Desktop-first、Local-first，同时保留 Web 能力
- 作者始终掌握正文 Canon，AI 输出先作为 Candidate
- 支持手动审批、规则审批和全自动 Commit
- 提供 Project Library、Novel Workspace、Story Studio 与沉浸写作模式
- 将 Prompt、上下文、记忆、评估和 Narrative State 作为正式产品资产

## 当前状态

仓库处于产品基础阶段，已经完成：

- 产品开发规划 v0.1
- 前端交互与视觉设计规格定稿
- Project Library、Workspace、Story Studio、导入、自动导演、关系场、主题与声音系统的交互定义

接下来实现首个可运行纵切：

```text
创建小说 → 规划章节 → 生成候选 → 审阅 → Commit → 更新叙事状态
```

目前已经打通第一条本地创作纵切：

- Project Library 从 SQLite 读取与创建真实项目
- Novel Workspace 自动保存正文，并使用 revision 防止覆盖新版本
- 可替换 Model Adapter 生成独立 Candidate，不直接修改 Canon
- 显式 Accept 原子写入 Canon、Commit、回滚文本与 Narrative State
- FastAPI 重启后仍能恢复项目、正文 revision 与最新状态快照
- 保留四套主题、克制沉浸模式和“玉牌轻碰”合成反馈音

## 文档

- [开发规划方案](./AI_Novel_Workbench_开发规划方案_v0.1.md)
- [前端设计规格](./docs/superpowers/specs/2026-08-10-ai-novel-workbench-frontend-design.md)

## 计划技术形态

```text
Electron + React / TypeScript
Python Local Sidecar / FastAPI
SQLite
```

> 项目正在快速开发中，接口、目录和数据结构仍可能调整。

## 本地运行

需要 Node.js 20+、pnpm 与 Python 3.12+。首次运行：

```powershell
pnpm install
python -m venv apps/api/.venv
apps/api/.venv/Scripts/python.exe -m pip install -r apps/api/requirements-dev.txt
pnpm dev
```

启动后访问：

- Web：`http://127.0.0.1:5173`
- 本地 API：`http://127.0.0.1:8765`
- API 文档：`http://127.0.0.1:8765/docs`

停止开发服务：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop-dev.ps1
```

默认数据库位于 `data/workbench.db`，已被 Git 忽略。模型供应商配置与密钥不会写入数据库；默认使用无需密钥的 `deterministic-local` 适配器。若要启用真实模型，将 `NOVEL_WORKBENCH_MODEL_PROVIDER=openai-compatible` 并设置 `NOVEL_WORKBENCH_OPENAI_BASE_URL`、`NOVEL_WORKBENCH_OPENAI_MODEL`、`NOVEL_WORKBENCH_OPENAI_API_KEY`（密钥仅从进程环境注入，勿提交到仓库或写入数据库/日志）；缺配置会明确失败而不会静默降级。

生产构建与静态检查：

```bash
apps/api/.venv/Scripts/python.exe -m pytest apps/api/tests -q
pnpm test:web
pnpm build
pnpm lint
```
