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
- 章节支持：每个项目可按内部递增的章节号持续创建下一章（`POST /api/projects/{id}/chapters`），可在章节间切换；保存、Candidate 生成与接受均绑定当前章节，切换不会把上一章的未完成或延迟保存写入新章节
- 书级蓝图与大纲导入 v1：在工作台「卷章大纲」粘贴 Markdown/纯文本大纲即可生成 Blueprint Candidate（前提 / 人物 / 世界规则 / 章节计划），候选预览明确标注“尚未进入正式蓝图”，确认后「应用为蓝图」才持久化，拒绝或解析失败不会污染项目；蓝图带 revision 版本号与来源候选引用并与项目一同持久化到 SQLite，API 重启后仍可恢复；应用蓝图后，章节生成会自动携带蓝图前提与对应 chapter plan 作为上下文，未应用蓝图时生成行为保持原样；正文 Canon 与章节绝不被导入覆盖
- 连续章节 Narrative State 与上下文闭环 v1：章节正文被采纳后，系统自动从 Canon 生成结构化状态候选（角色状态/知识、世界事实、情节线、伏笔，字段与现有架构收敛），候选先预览再确认，状态生成失败不回滚已采纳正文也不污染已应用状态；应用状态产生版本号并记录来源 Commit 与章节 revision 审计；下一章生成自动读取已应用蓝图、对应 chapter plan、上一章正文受控摘要（自动截断）与最新已应用状态并带有输入成本上限，无状态/无前章时行为保持兼容；正文修改导致旧状态失效时会明确显示 stale（前端置灰标记、生成上下文剔除过期状态段，绝不静默当作最新）；前端提供「叙事状态」入口展示 Diff 与应用/放弃，并对迟到响应做项目/章节归属守卫；全部状态持久化到 SQLite，API 重启后仍可恢复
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

需要 Node.js 20+、pnpm 与 Python 3.12+。首次运行先安装依赖：

```powershell
pnpm install
python -m venv apps/api/.venv
apps/api/.venv/Scripts/python.exe -m pip install -r apps/api/requirements-dev.txt
```

之后每次启动使用统一入口，它会自动完成「启动前检查 → 启动 API+Web → 健康轮询」：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

`start.ps1` 先运行 `scripts/doctor.ps1` 做启动前检查（Python 环境与依赖、Node/pnpm、前端依赖、`data/` 可写、8765/5173 端口占用、模型供应商配置）；任一关键项未通过即中止并列出失败项，不会启动任何进程。通过后调用 `scripts/dev.ps1` 启动 API 与 Web（沿用既有的 `.runtime` 日志与进程记录），并轮询 `http://127.0.0.1:8765/api/readiness` 直到 `status=ready`（数据库可用且模型配置齐备）才宣告启动成功。

也可以单独执行检查（不启动任何进程）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/doctor.ps1          # 人类可读中文摘要
powershell -ExecutionPolicy Bypass -File scripts/doctor.ps1 -Json    # 只向 stdout 输出结构化 JSON，供脚本消费
```

结构化报告写入 `.runtime/doctor-report.json`（含逐项 check 的 name/status/detail、总体 ok 开关与 generated_at）。检查只报告「是否配置」，绝不回显任何环境变量值（尤其 API 密钥）。

启动后访问：

- Web：`http://127.0.0.1:5173`
- 本地 API：`http://127.0.0.1:8765`
- API 文档：`http://127.0.0.1:8765/docs`

停止开发服务：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop-dev.ps1
```

### 通过 Agent Vault 安全启动真实模型

如果已经在本机安装并解锁 Agent Vault Gateway，可以让保险柜把模型配置只注入工作台进程；API Key 不会写入本仓库、SQLite、浏览器存储或启动日志。

1. 在 Agent Vault 中注册本仓库的绝对路径。
2. 在该项目下保存 `NOVEL_WORKBENCH_OPENAI_BASE_URL`、`NOVEL_WORKBENCH_OPENAI_MODEL`、`NOVEL_WORKBENCH_OPENAI_API_KEY` 三个 alias。
3. 为本项目批准这些 alias 的 brokered use（代取使用）权限。
4. 运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-with-vault.ps1
```

如果 `agent-vault.exe` 不在 `PATH`，使用 `-AgentVaultCliPath` 指定其绝对路径。需要不同 alias 名时可传入 `-BaseUrlAlias`、`-ModelAlias`、`-ApiKeyAlias`。保险柜锁定、项目未注册、alias 缺失或授权未通过时，脚本会停止并给出提示，不会退回到假模型。

默认数据库位于 `data/workbench.db`，已被 Git 忽略。模型供应商配置与密钥不会写入数据库；默认使用无需密钥的 `deterministic-local` 适配器。若要启用真实模型，将 `NOVEL_WORKBENCH_MODEL_PROVIDER=openai-compatible` 并设置 `NOVEL_WORKBENCH_OPENAI_BASE_URL`、`NOVEL_WORKBENCH_OPENAI_MODEL`、`NOVEL_WORKBENCH_OPENAI_API_KEY`（密钥仅从进程环境注入，勿提交到仓库或写入数据库/日志）；缺配置会明确失败而不会静默降级。

真实适配器的健壮性与成本约束：

- 请求 payload 固定携带 `max_tokens`（环境变量 `NOVEL_WORKBENCH_OPENAI_MAX_TOKENS`，默认 1024，范围 [1, 1000000]）。
- 输入成本闸：装配后的用户上下文（整章 + 指令）超出 `NOVEL_WORKBENCH_OPENAI_MAX_INPUT_CHARS`（默认 30000，须 ≥ 1000）时**明确拒绝**发送，而不是静默发送高成本的大 prompt。
- 响应读取有字节上限（1MB），超限按错误处理；解析 `finish_reason`，当为 `length` 或明显截断时**拒绝生成 Candidate**，绝不把截断内容当作完整候选提交。
- 请求失败（非 2xx / 网络 / 超时）与以上错误在 API 层映射为结构化 `502`（模型不可用）或 `503`（配置缺失/无效），响应不含上游细节与密钥。
- 默认**不继承系统/环境代理**：只有显式设置 `NOVEL_WORKBENCH_OPENAI_PROXY` 才会走指定代理。
- **无自动重试**：单次请求只尝试一次，避免上游抖动导致重复计费；是否重试由上层决定。
- 上述配置在进程启动时读取一次，修改环境变量后需**重启 API 进程**才会生效（配置错误会直接导致启动失败）。

`NOVEL_WORKBENCH_OPENAI_BASE_URL` 需填写到版本化 API 根（如 `https://host/v1`），不要填到 `/chat/completions`；适配器会自行追加该路径。

### 数据安全：备份 / 导入与就绪诊断

- `GET /api/readiness`：结构化就绪与诊断，包含存储与模型配置状态，不回显密钥。
- `GET /api/backup/projects/{id}/export`：导出单个项目的备份包（zip），包含项目元数据、全部章节 Canon、蓝图、叙事状态快照与已应用叙事状态（含版本与规范指纹）；不含候选（正文候选与状态候选）、质量指标、密钥或日志。
- `POST /api/backup/import`：导入备份包（multipart，字段名 `file`，文件名如 `backup.zip`）。导入永远创建为**新项目**，绝不覆盖或改写已有项目；校验失败零写入（不留半成品数据）；已应用叙事状态随导入迁移且指纹重映射到新章节 id，恢复后仍可继续生成并保持连续上下文。

### 受限自动导演运行

后端支持持久化的 1–5 章自动导演运行。运行器按章推进，复用单章 Director 的候选评估、Canon 提交和 Narrative State 应用链路；质量门禁、预算、冲突或供应商失败都会安全停止。客户端可在每章之间暂停、恢复或取消，API 重启后仍能读取运行步骤：

- `POST /api/projects/{project_id}/director-runs`：创建受限运行。
- `POST /api/director-runs/{run_id}/advance`：原子推进一章。
- `GET /api/director-runs/{run_id}`：读取持久运行记录与步骤。
- `POST /api/director-runs/{run_id}/pause|resume|cancel`：控制章间执行状态。

`advance` 是有意设计的章级驱动接口；前端可以连续调用实现全自动运行，同时保留每章之间的暂停与取消边界。Token 级流式输出尚未包含在此切片中。

### 自动 Smoke Run

仓库内置一条真实运行的全链路冒烟测试：用真实子进程启动 API（独占临时 SQLite 数据库 + 空闲端口），再以真实 HTTP 走通「创建项目 → 蓝图解析与应用 → 批量生成 2 候选并接受第 1 → 应用叙事状态 → 多章生成/接受（连续上下文注入）→ 重启恢复 → 导出 → 导入校验 → 新项目继续生成」全流程：

```bash
apps/api/.venv/Scripts/python.exe -m pytest apps/api/tests/test_smoke_run.py -q
```

测试覆盖：重启后 Canon / 章节编号 / 蓝图 revision / 叙事状态与重启前一致；第 2、3 章生成读取已应用叙事状态与正确前章摘要；导出包含已应用状态并可导入为新项目且逐章 Canon 一致、蓝图与状态一致；导入后新项目可继续生成且指纹重映射保证状态新鲜；导入不触碰原项目；垃圾字节导入被拒绝且零写入。全程不 mock，使用默认 `deterministic-local` 适配器，无需任何密钥。

生产构建与静态检查：

```bash
apps/api/.venv/Scripts/python.exe -m pytest apps/api/tests -q
pnpm test:web
pnpm build
pnpm lint
```
