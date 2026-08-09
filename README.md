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

目前 `apps/desktop` 已提供可交互的第一版产品外壳：

- Project Library 与新建小说入口
- Novel Workspace、正文编辑和双侧栏折叠
- AI 流式续写演示与“玉牌轻碰”合成反馈音
- 逐次审批 / 规则审批 / 全自动三种 Commit 策略
- 四套主题与克制沉浸模式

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

需要 Node.js 20+ 与 pnpm：

```bash
pnpm install
pnpm dev
```

生产构建与静态检查：

```bash
pnpm build
pnpm lint
```
