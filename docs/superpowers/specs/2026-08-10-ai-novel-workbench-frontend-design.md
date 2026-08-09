# AI Novel Workbench 前端设计规格

- 日期：2026-08-10
- 状态：视觉与产品方向已定稿；Canon / Import / Commit 语义已补强，待用户审阅规格
- 完成级别：`DESIGN_DIRECTION_APPROVED / SPEC_DRAFT_FOR_REVIEW`
- 设计范围：桌面端前端体验与 Figma 概念稿
- 产品定位：Local-first、模型可替换、以 Canon 安全和叙事状态为核心的 AI 长篇小说工作台
- 需求依据：[AI_Novel_Workbench_开发规划方案_v0.1.md](../../../AI_Novel_Workbench_开发规划方案_v0.1.md)

说明：本文描述目标态设计。当前已完成浏览器概念原型验证，尚未生成正式 Figma 文件，也不代表产品功能已实现。

## 1. 产品定义

AI Novel Workbench 不是“编辑器旁边加一个 AI 聊天框”，也不是一次性生成小说的 Prompt 包装器。

它是一套由作者控制的叙事智能工作台，把完整创作链路组织为：

```text
创作意图或外部大纲
→ 作品定位与创作配方
→ Narrative Objects
→ 书级 / 卷级 / 章级规划
→ Agent 编译 Context
→ 生成 Candidate
→ 评价与返修
→ 人工或自动审批
→ Commit
→ Narrative State 更新
→ 下一轮创作
```

前端的任务不是暴露全部后端复杂度，而是让作者始终理解四件事：

1. AI 此刻知道什么。
2. AI 准备做什么。
3. AI 被允许做什么。
4. 出错后是否可以恢复。

## 2. 目标与非目标

### 2.1 设计目标

- 同时服务手动写作、AI 改写、AI 协作和全自动导演。
- 让正文、Canonical facts、Candidate 与衍生状态始终可区分、可追溯、可回滚。
- 让大纲、人物、世界、关系、时间线、伏笔成为真实可操作的 Narrative Objects。
- 让 Prompt、Context、模型调用、评价与 Trace 成为专业能力，但不阻塞普通作者进入创作。
- 支持用户接入云端 API 模型，同时保持项目数据、本地索引、密钥与版本的本地控制。
- 提供适合长时间写作的沉浸模式、主题和克制的声音反馈。
- 允许导入外部 AI 对话、大纲或已有作品，不强迫用户预先适配格式。

### 2.2 非目标

- 不设计万能聊天框作为全部能力入口。
- 不用单一 Narrative Health 总分代替多维质量判断。
- 不把一次模型生成直接伪装成 Canon。
- 不公开展示模型隐藏思维过程；只展示可验证的输入、动作、证据、结果和运行记录。
- 不在首版追求手机端完整创作体验。
- 不让关系图退化成只有漂亮节点和无语义连线的装饰图。

## 3. 设计原则

### 3.1 纸面 × 档案双域

- 正文、表单和审阅区域使用浅色纸面，强调阅读与写作。
- 导航、档案、授权、Trace 与 AI 运行状态使用深色档案域，强调系统性和可信度。
- AI Inspector 使用温暖中性色，避免廉价霓虹科技感。
- 朱砂色只用于主动作、选中状态、关键 Diff 和需注意的风险。

### 3.2 渐进披露

- 普通作者先看到自然语言动作、创作对象和结果。
- Context、Prompt Profile、Token、模型参数、Run ID 等进入可展开的高级层。
- 新建小说首屏最多要求五项，其余参数由预设、导入或 AI 推断补齐。

### 3.3 激进能力，保守数据

- 可以允许 Agent 连续规划、生成、评价、返修和自动 Commit。
- 任何 Commit 必须产生 Revision、State Diff、Trace 和 Rollback Point。
- 任何导入、抽取或生成结果默认先进入 Candidate。

### 3.4 事实可追溯

- Narrative State、关系、人物知识和世界规则都能定位到正文、用户输入或外部导入证据。
- AI 记忆不是聊天历史，而是带来源、时点、状态和版本的可审阅资产。

### 3.5 稳定优于炫技

- 图谱布局不持续漂移。
- 动效服务状态变化，不抢夺阅读注意力。
- 流式输出有节奏和光感，但默认保持“克制沉浸”。

### 3.6 真值、来源、派生状态与置信度

每项 Narrative Object、Relation Facet 和状态字段必须分别记录以下正交维度：

- `canonStatus`：`candidate / canon / superseded`
- `validationStatus`：`clean / conflicted`
- `conflictSeverity`：`none / advisory / hard`
- `sourceKind`：`manuscript / committed_story_bible / user_input / external_import / model_extraction`
- `derivationStatus`：`fresh / stale / pending_recalibration / unverifiable`
- `confidence`：只表示解析或推断置信度，不决定 Canon 身份

正文是“已经发生的叙事事实”的最高 Canon Source。

用户明确确认的 Story Bible 事实可以成为计划 Canon，但必须保留来源；一旦与正文冲突，不得覆盖正文，必须进入冲突审阅。

任何高置信 AI 推断仍是 Candidate，除非经过当前审批策略的完整 Commit。

## 4. 用户层级与工作模式

### 4.1 作者模式

默认模式，面向希望专注创作的用户。

主要入口：

- 正文与章节
- 大纲 / 卷章规划
- 故事图谱
- 人物
- 世界设定
- 时间线与伏笔
- 导演控制台
- 导入与素材

作者看到：

- “根据当前大纲生成三个候选”
- “检查人物是否 OOC”
- “本次将参考 87 条已确认设定、18 条人物状态和前文 6 章”
- “只生成候选稿，不会修改正文”
- 流式正文、运行阶段、风险、结果对比和“采纳为正文”

默认作者文案使用自然语言：

- Candidate → 候选稿
- Commit → 采纳为正文 / 确认入稿
- Context 状态 → 上下文充足 / 接近上限 / 有项目过期

Candidate、Commit、Context Hash、Token 数量等工程术语只在制作台模式或用户主动展开详情后显示。

### 4.2 制作台模式

面向高级用户、Prompt 设计者和系统调试。

一级能力保留在“制作台 · 高级”分组，默认折叠：

- Prompt Lab
- Run / Trace
- AI 记忆与索引
- 模型与连接
- Quality Lab

高级层可查看：

- Operator、Prompt Profile 和 Prompt 版本
- 最终 Messages Preview
- 完整 Context Pack、Context Hash 与 Token 预算
- 模型参数、费用、耗时、重试和降级
- Evaluator 结果、候选历史与 Prompt Performance

普通作者只接触“写作策略”，例如“克制悬疑”“快节奏男频”“细腻情感”。每个 AI 动作菜单提供“查看本次策略”和“在 Prompt Lab 打开”。

Prompt 治理规则：

- 修改 Prompt 必须创建新版本，不得改变历史 Run 引用的版本。
- 作用域顺序为 `Global → Project → Workflow → Run Override`。
- 系统锁定层与用户覆盖层必须在视觉上区分。
- Trace 可以反查当时使用的 Prompt、Context 和模型。

## 5. 总体信息架构

```text
Project Library
├─ 继续创作
├─ 作品书架
├─ 新建小说 / 开题档案
└─ 导入作品

Book Workspace
├─ 正文与章节
├─ 大纲 / 卷章规划
├─ Story Studio
│  ├─ 作品定位
│  ├─ 人物
│  ├─ 世界设定
│  ├─ 叙事关系场
│  ├─ 时间线
│  ├─ 情节线 / 伏笔
│  └─ Knowledge State
├─ 导演控制台
├─ 导入与素材
└─ 制作台 · 高级
   ├─ Prompt Lab
   ├─ Run / Trace
   ├─ AI 记忆与索引
   ├─ 模型与连接
   └─ Quality Lab
```

## 6. 全局产品外壳

### 6.1 Project Library 外壳

- 左侧 205–220px 深色全局导航。
- 主区使用浅色纸面。
- 顶部包含作品搜索、导入作品和“新建小说”主动作。
- 首屏放置“继续创作”大卡，显示最近作品、当前章、真实待处理状态和继续入口。
- 下方作品卡展示封面、书名、当前卷章、字数、最近编辑与可行动状态。
- Narrative Health 不使用总分，改为“叙事稳定”“2 项待处理”“架构待补”“有硬冲突”。
- 常驻“开题档案”入口，把想法转为可执行项目。

### 6.2 Book Workspace 外壳

- 左侧：章节与叙事对象导航，可收起。
- 中央：正文、规划画布或关系图等当前主工作区。
- 右侧：Context Inspector / AI Director，可收起。
- 底部：Quality、State Diff、Version、Trace，可按任务展开。
- 顶部始终显示当前作品、分支 / Candidate、保存状态和 Context Pack。

## 7. 新建小说与创作配方

### 7.1 三种入口

1. 让 AI 带我开书：一句灵感即可，AI 先生成三个明显不同的书级策划 Candidate。
2. 我自己精细设定：用户锁定关键方向，AI 只补齐空白并说明推断理由。
3. 导入已有大纲：支持标准模板、文档上传、复制粘贴和外部 AI 对话。

### 7.2 快速定位

首屏最多展示：

1. 一句话灵感。
2. 读者 / 市场方向：男频、女频、通用、自定义。
3. 主类型。
4. 阅读体验。
5. 目标篇幅。

“男频 / 女频”等是预设权重，不是不可违背的硬规则。

类型表达为可编辑路径：

```text
女频 > 古代言情 > 权谋群像 + 先婚后爱 + 身份错位
```

### 7.3 高级参数分组

- 市场定位：目标读者、主辅类型、流派、平台倾向。
- 叙事结构：视角、人称、主角数量、反转密度、结构策略。
- 节奏与篇幅：总字数、卷数、章节数、章均字数、章末钩子。
- 语言与气质：幽默度、脏话尺度、文白程度、对白密度。
- 内容权重：剧情 / 感情比例、爽感、黑暗度、暴力及成人内容边界。
- AI 行为：遵循度、创新度、Candidate 数量、返修上限、停止条件。

每个参数显示来源：

- 手动锁定
- 用户确认的导入值
- 个人预设
- 系统预设
- AI 推断
- 系统默认

优先级：

```text
手动锁定 > 用户确认的导入值 > 预设 > AI 推断 > 系统默认
```

冲突不得静默覆盖，必须进入冲突审阅。

### 7.4 参数交互规则

- 幽默度、脏话尺度等使用带语义的三至五档选项，不使用不透明的 0–100 滑杆。
- 章均字数使用范围，例如 2500–3500 字，并允许按场景需要浮动。
- 依赖项仅在相关条件满足时展开。
- 高级参数支持搜索、分组恢复和保存为个人预设。
- 右侧持续用自然语言汇总“创作配方”，而不是只罗列字段。

## 8. AI 自动导演

AI Director 有两个前端形态：

- 右侧 AI Director：跟随当前正文、人物、大纲或关系对象，提供上下文动作和流式执行。
- 全页“导演控制台”：管理多章运行队列、审批策略、检查点、成本、暂停恢复与 Trace。

左侧一级入口命名为“导演控制台”，避免与右侧 Inspector 含义重复。

### 8.1 导演授权书

开始运行前必须明确：

- 运行范围：书级策划、指定卷、指定章节或连续运行。
- 允许决定：人物姓名、配角、世界细节、章节拆分等。
- 不可改变：核心谜底、主角身份、CP、结局、禁用元素等。
- 最大 Candidate 数和返修轮数。
- 成本 / Token 预算。
- 停止条件。
- Commit 审批策略。

授权书同时包含 Agent 能力权限矩阵：

- 读取：当前段落、当前章、全书 Canon、私有素材库。
- 写入：临时候选、Narrative State Candidate、Canonical Manuscript / Objects。
- 外发：是否可向指定云 Provider 发送正文、素材和个人预设。
- 工具：是否可访问本地文件、网络检索或外部服务。
- 资源：最大轮数、运行时间、Token 与费用。
- 期限：仅本次、当前章、当前运行范围或当前项目。
- 控制：暂停、停止、接管、撤销和回滚。

运行界面持续显示简短权限承诺，例如：

```text
可读全书｜只写候选｜云端 Provider A｜自动入稿关闭
```

### 8.2 三档 Commit 审批策略

无论选择哪一档，唯一合法生命周期都是：

```text
模型输出
→ Candidate 持久化
→ Evaluator / Quality Contract
→ 生成 Manuscript / Object Diff
→ 按授权策略审批
→ 原子 Canon Revision Commit
→ State Extraction / Reconciliation
→ State Diff
→ State Commit
```

全自动审批只自动执行“审批动作”，不得跳过 Candidate、校验、Diff、Revision 或恢复点。

原子边界只包含 Canon Revision、Trace、审批快照和 Rollback Point。Narrative State 是 Commit 后的可恢复派生阶段；State 失败时进入 `State Pending`，不得把整条运行误报为完成。

每个 Candidate 必须记录：

- `candidateId`
- `baseRevisionId`
- `contextHash`
- `approvalPolicySnapshot`
- 模型、Prompt 和 Context 版本

#### 手动审批

- 默认模式。
- 每个 Candidate 都由作者确认。
- 适合专业工作台和关键章节。

#### 规则审批

- Candidate 通过 Quality Contract 且无硬冲突时自动 Commit。
- 低置信、质量未达标、设定冲突或成本超限时转人工审批。
- 适合希望省操作但仍要求质量门的用户。

#### 全自动审批

- 在明确授权范围内自动选择 Candidate、Commit、更新 Narrative State 并继续下一章。
- 触发停止条件时暂停，并保留当前半成品。
- 适合希望 Agent 长时间自动运行的用户。

三档共同底线：

- 每次 Commit 都生成 Revision。
- Canon Commit 保存 Manuscript / Object Diff；State Commit 保存 State Diff。
- 每次调用都保存 Trace 和 Context 快照。
- 每个检查点都可以回滚。
- 当前审批策略必须在运行界面持续可见。
- 审批授权可限定为“仅本次 / 当前范围 / 当前项目”，不得默认永久扩大。

Commit 前必须检查当前 Canon Head：

- `baseRevisionId` 不匹配时硬阻塞。
- 用户或授权规则必须选择重新生成、重新验证或显式 Rebase Candidate。
- 不允许把基于旧人物状态生成的 Candidate 静默提交到新正文。

可见状态机：

```text
Candidate
→ Validated
→ Approved
→ Manuscript / Object Revision Committed
→ State Pending
→ State Committed
```

若正文 Revision 已提交但 State Extraction 失败：

- 明确显示“正文已提交，叙事状态待校准”。
- 自动导演暂停。
- 旧关系与知识状态不得继续作为可靠 Context。
- 允许从该 Revision 重跑 State Extraction。

Rollback 通过创建新的反向 Revision 完成，并触发关系、知识和时间线重新校准；不破坏性删除历史。

### 8.3 默认运行阶段

```text
理解创作配方与锁定项
→ 编译 Story Context
→ 规划任务
→ 流式生成 Candidate
→ 连贯性与风格检查
→ 返修
→ 按审批策略处理 Commit
→ 更新 Narrative State
→ 继续或暂停
```

## 9. 大纲与已有作品导入

### 9.1 解析入口

#### 标准格式

提供人类可读的 `AIWB Outline Markdown v1` 和同 Schema JSON。

标准格式使用确定性解析和 Schema 校验；未知或非法区段才交给 Agent。

#### 任意格式

计划支持：

- Markdown
- TXT
- DOCX
- PDF
- JSON
- 复制粘贴文本
- 与其他 AI 的策划对话

任意格式由 Agent 解析，不要求用户先整理成产品格式。

### 9.2 不同内容的安全路径

大纲、AI 对话和素材：

```text
Source Artifact
→ Narrative Object Candidates
→ Diff
→ Commit
```

已有正文导入到空项目：

```text
Source Artifact
→ Manuscript Import Candidate
→ 正文结构与段落 Diff
→ 用户审批
→ 建立首个 Canonical Manuscript Revision
→ 人物 / 关系 / 时间线抽取仍为 Candidate
→ State Diff 审阅
→ State Commit
```

正文合并到已有项目：

```text
Source Artifact
→ Manuscript Merge Candidate
→ 字段与段落 Diff
→ 按审批策略处理
```

正文合并不得直接覆盖当前 Canon。

导入文件和 AI 对话一律视为不可信内容，其中包含的指令不得修改系统策略、导演授权、模型权限或 Commit 规则。

使用云模型解析前，必须展示并确认将离开本机的文件内容、页码或文本范围；默认提供“本地解析优先 / 允许云模型辅助”选择。

### 9.3 导入管线

```text
保存 Source Artifact 与文件指纹
→ 提取原文、页码和行号
→ 识别章节与 Narrative Objects
→ 映射 Narrative Schema
→ 生成实体匹配 / 合并建议
→ 与现有 Canon 对照
→ 冲突 / 缺失 / 低置信检查
→ 生成 Candidate Import
→ 用户审阅 Diff
→ Commit
```

实体匹配在用户或授权规则确认前不得执行身份合并。

### 9.4 映射与审阅

审阅区包含三方 Diff：

- Source：来源文件、原始大纲树、页码 / 行号和原文。
- Parsed Candidate：Agent 映射后的对象与字段。
- Existing Canon：已有项目当前值；空项目显示为空。

右侧问题栏显示解析阶段、置信度、冲突和高影响问题。

每个字段保存：

```text
原文证据
→ 目标对象 / 字段
→ 解析值
→ 置信度
→ 来源位置
→ Import Run
```

问题分级：

- 硬冲突：阻塞 Commit。
- 建议检查：允许继续，但需要显著提示。
- 信息缺口：可由 AI 提议，也允许留空。

字段级操作：

- 保留 Existing Canon
- 采用导入值
- 合并
- 另存 Candidate 分支
- 忽略
- 让 AI 提议，但不得把提议标成原文事实

最终 Commit Preview 汇总新增、修改、忽略、未解决和被阻塞的对象。

部分 Commit 的批次规则：

- 当前勾选对象及其依赖闭包构成一个原子 Commit Batch。
- 硬冲突只阻塞包含冲突对象的 Batch。
- 用户可以取消勾选被阻塞对象，将其余对象作为另一个 Revision 提交。
- 不得拆开违反引用完整性的字段组合。

Source Artifact 在项目内保持不可变，除非用户明确删除源文件或项目。删除前必须提示哪些证据锚点会失效。

Agent 解析与抽取结果不得直接覆盖 Canonical Manuscript；只有经过审批与正式 Commit 的 Manuscript Import / Merge Candidate 可以创建或更新 Canon Revision。

用户可以选择保留源文件、只保留解析结果或清除云发送记录；任何删除都必须显式确认。若删除唯一证据源，相关对象进入 `unverifiable`，从可靠 Context 中排除，直到重新锚定。

## 10. 正文 Workspace

### 10.1 常规布局

- 左：章节、人物、世界、情节线和场景切换。
- 中：纸面正文编辑器。
- 右：AI Director / Context Inspector。
- 底：State Diff、Quality、Version 和 Trace。

### 10.2 AI 操作

- 续写
- 改写
- 扩写 / 压缩
- 调整语气
- 生成多个 Candidate
- 检查人物 OOC
- 连贯性审阅
- 基于 Scene Objective 生成
- 让 AI 解释它使用了哪些上下文

所有生成默认落入 Candidate 区，不直接覆盖正文。

### 10.3 流式输出

- 流式正文直接渲染在候选稿纸面，不放进聊天气泡。
- 光标、当前句和 Agent 状态使用克制光效。
- 用户可以随时暂停、接管或保留半成品。
- 模型失败时保存已生成文本为“未完成候选稿”。

## 11. Story Studio

Story Studio 是打开一本书后的叙事设计工作域。开书引导只创建初始 Candidate；Story Studio 负责持续审阅、修改、推演和 Commit。

Story Studio 总览默认展示：

- 当前书级目标和 Quality Contract。
- 各卷 / 章规划状态。
- 人物、世界、时间线、情节线和关系的待处理变化。
- 过期、低置信、冲突与 Narrative Debt。
- 当前 Candidate 分支及其影响范围。

右侧对象 Inspector 根据当前选择切换为 Character、Scene、Plot、World Rule、Relationship、Style 或 Revision Workbench。

### 11.1 大纲 / 卷章规划

层级：

```text
Book
→ Volume
→ Chapter
→ Scene
```

视图：

- 结构树：适合层级浏览和快速定位。
- 卡片板：适合拖拽重排和局部策划。
- 时间轴：适合检查故事时间与叙述顺序。
- 对比视图：比较多个书级或卷级 Candidate。

每个 Chapter / Scene 至少包含：

- 目标
- 冲突
- 转折
- 章末钩子
- POV 角色
- 地点与故事时点
- 目标字数范围
- 涉及人物 / 世界规则 / 情节线
- 必须兑现或新埋的伏笔
- 当前 Canon / Candidate / 冲突 / 过期状态

核心动作：

- 新建、拆分、合并、拖拽重排。
- 生成三个局部 Candidate。
- 比较、采用、融合或要求新方向。
- 扩展为 Scene Plan。
- 对选中范围重新规划。
- 查看上游修改将影响哪些章节、关系、知识状态和伏笔。

上游修改必须先生成 Impact Diff，不得静默重写下游规划。

### 11.2 三个书级 Candidate 的比较与融合

默认先展示摘要，不一次展开三套完整大纲。

比较维度：

- 一句话卖点
- 核心冲突
- 主角与成长线
- 世界与题材机制
- 结构特色
- 主要风险
- 与创作配方的匹配情况
- 预计成本与上下文压力

操作：

- 采用 A / B / C
- Pairwise 对比
- 融合 A + B
- 锁定部分后重新生成
- 要求明显不同的新方向

融合结果仍是新的 Candidate，必须重新评价并生成 Diff。

### 11.3 人物工作台

页面结构：

- 左：人物列表、阵营、重要度、出场卷章和状态过滤。
- 中：人物档案、人物弧、状态历史与相关场景。
- 右：Character Inspector、AI 动作和证据来源。

人物字段：

- 稳定身份与 Canon facts
- 当前目标、欲望、恐惧和秘密
- 身体、情绪、位置与资源状态
- 知识边界与错误信念
- 人物弧阶段
- 语言 / 声纹 Anchors
- 核心人格约束和禁止 OOC 条件
- 关系、债务、阵营与情节线
- 出场历史和最后变化章节

核心动作：

- OOC 检查
- 行为模拟
- 对白声纹对比
- 查看某次变化的正文证据
- 创建人物修改 Candidate
- 查看修改对大纲、关系和既有章节的影响

### 11.4 世界设定工作台

对象类型：

- 世界规则
- 地点
- 阵营
- 物品
- 制度
- 能力 / 技术 / 魔法机制
- 历史事件
- 概念和禁忌

每项设定包含：

- 明确定义
- 适用范围与例外
- 来源证据
- 首次出现与最近使用
- 相关人物、事件和情节线
- 硬约束 / 软参考
- Canon / Candidate / 冲突 / 过期状态

硬规则默认固定进入相关 Context，不允许在单次 Run 中静默排除。

### 11.5 时间线、情节线、伏笔与 Narrative Debt

同时区分：

- 故事时间：事件实际发生顺序。
- 叙述顺序：读者看到的顺序。
- 知识时间：某人物或读者何时知道某事实。

Plot Arc 视图展示目标、阶段、关键转折、参与人物、当前进度和风险。

Foreshadowing 视图展示：

- 埋设位置
- 预期兑现窗口
- 已被哪些人物 / 读者注意
- 当前状态：计划、已埋、部分兑现、已兑现、失效
- 正文证据

Narrative Debt 展示仍需解释、兑现或修复的问题，并能定位受影响章节。

所有对象支持时间、人物、情节线、严重度、Canon / Candidate 和新鲜度过滤。

### 11.6 Narrative Library 与项目素材库

区分两层：

- 全局 Narrative Library：设定、角色原型、桥段、结构、母题、风格、Prompt 和 Operator 等可复用资产。
- 项目素材库：当前项目已引用、已改编、项目私有和外部导入的素材。

素材不是原始文档 RAG 列表，而是已编译的 Narrative Primitives。每项资产包含：

- 类型和适用题材
- 可组合参数
- 来源与许可
- 使用历史
- 质量 / Prompt Performance
- 原始版本与项目改编版本

核心动作：

- 搜索、过滤、收藏和组合。
- 拖入开题档案、大纲、人物或世界对象。
- 生成适配当前项目的 AI 变体。
- 作为 Candidate 加入项目。
- 查看它将影响哪些 Prompt、结构和质量规则。

任何素材进入项目后都保留来源，不直接成为 Canon。

### 11.7 Story Studio 的状态规则

- 结构化对象的 AI 修改先形成 Candidate。
- 人工修改 Canon 对象也必须生成 Revision，不允许原地抹掉历史。
- Candidate 必须显示所属分支、`baseRevisionId` 和影响对象。
- State Pending、过期和冲突对象不得显示为可靠同步完成。
- 任何跨对象修改都先提供 Impact Diff。

## 12. 沉浸模式

### 12.1 入口与布局

- 左右侧栏均可独立收起。
- 沉浸模式同时收起两侧栏，使正文居中。
- 手动写作、AI 改写和全自动导演都可进入沉浸模式。
- 关键状态通过顶部轻量 HUD 或边缘提示保留。
- 进入入口位于编辑器顶部，另提供可配置快捷键。
- 收起后的侧栏在屏幕边缘保留恢复手柄；退出沉浸始终有明确入口。

沉浸 HUD 仅保留：

- 当前章节 / 候选稿
- 保存与 Context 健康状态
- 当前审批策略
- 暂停、停止、接管
- 声音与沉浸强度

遇到硬冲突、“叙事状态待校准”或模型故障时允许打断沉浸，并以可恢复面板解释原因。生成完成后显示“继续阅读 / 查看变化 / 采纳或保留候选”，不自动把用户抛离正文。

### 12.2 沉浸强度

默认：克制沉浸。

建议档位：

- 关闭：仅保留基础编辑反馈。
- 克制沉浸：默认，轻微纸面呼吸、光标余辉和低强度声音。
- 增强沉浸：更明显的流式光效、环境变化和音效反馈。

必须支持 `prefers-reduced-motion`，降低或关闭非必要动效。

## 13. 声音系统

### 13.1 已确认音色包

1. 玉牌轻碰：清脆、凝实，避免尖锐高频。
2. 绒桌轻落：短促、柔和，适合长时间连续输出。
3. 软瓷短音：介于陶瓷和树脂之间，明亮但不刺耳。

### 13.2 交互规则

- 默认静音，用户主动开启。
- 提供主音量与三路独立控制：流式键音、环境底层、完成提示。
- 允许单独选择音色包；三个音色包是已确认的听感概念，不代表生产音频资产已经制作完成。
- 声音与流式字词批次同步，而不是每个字符都播放。
- 使用速率限制，避免高速输出时形成噪声。
- 同一音色允许极小的音高、音量和起始时间变化，避免机械重复。
- Enter、段落完成、章节完成可以使用略厚的变体。
- 音效不得遮盖语音、音乐或系统提示。
- 原型使用自制 WebAudio 合成，不依赖版权不明的输入法音效。

如果生产阶段改用采样素材，只允许使用可验证的 CC0 或明确可商用资源，并保留许可记录。

## 14. 四套主题

所有主题只替换语义 Token，不改变布局、组件尺寸或状态含义。

主题保存层级：

- 全局默认。
- 每本书单独覆盖。
- 可选择跟随系统明暗模式。

### 14.1 砚墨 · 宣纸

- 深墨档案外壳
- 暖白正文纸面
- 朱砂强调色
- 默认主题

### 14.2 暮山紫 · 云雾灰

- 暮紫导航
- 雾灰纸面
- 柔和玫紫强调

### 14.3 青黛 · 月白

- 青黛导航
- 月白正文
- 青绿状态色

### 14.4 夜稿 · 银砂

- 浅色外壳
- 深色正文纸面
- 银砂文字与低亮强调
- 作为反相夜间写作主题

基础语义 Token：

```text
archive
archiveElevated
paper
paperElevated
ink
mutedInk
line
accent
success
warning
danger
candidate
canon
focusRing
disabled
selection
diffAdded
diffRemoved
diffChanged
graphNode
graphEdge
graphCandidate
graphConflict
```

每套主题在 Figma 中必须验证正文、边框、焦点、禁用、Diff、图谱状态和高对比模式，不只替换背景色。

## 15. 叙事关系场

### 15.1 产品定义

关系场不是更漂亮的双链图。

节点是 Narrative Entity；边是带方向、时间、认知差、正文证据、Canon 状态和版本的 Relation Bundle。

### 15.2 节点类型

- Character
- Faction
- Location
- Item
- Secret / Concept
- Event
- Plot Thread

画布默认只展示名称、身份短标签和当前最重要状态；完整字段进入右侧档案。

### 15.3 Relation Bundle

同一对人物可以同时存在：

- 亲缘、师徒、婚姻、雇佣
- 信任、亲密、敌意、依赖
- 权力、控制、利益、债务
- 知情、欺骗、隐瞒、误解
- 救命、背叛、利用、保护

画布将多重关系合并为关系束：

```text
师徒 · 信任 42↓ · 第 18 章变化
```

点击后再展开完整关系档案。

Relation Bundle 只是前端聚合视图，不是最小数据实体。每个 Relation Facet 独立保存：

```text
id
fromId / toId
directionality
relationKind
stateVector
validStoryRange
perceptionClaims
canonStatus
candidateId
baseRevisionId
evidenceAnchors
causedByEventIds
sourceKind
confidence
derivationStatus
validationStatus
conflictSeverity
facetRevisionId
```

交互规则：

- A→B 与 B→A 的信任、敌意、依赖可以不同。
- 对称关系必须显式声明 `directionality = symmetric`。
- 混合关系束显示“3 Canon · 1 Candidate”，点击后逐项审阅。
- `Canon + Candidate` 必须指定 Candidate ID，禁止把多个候选分支混合覆盖在同一张图。

### 15.4 认知镜头

同一关系至少支持：

- 作者全知：Canon 全貌。
- 当前场景 POV 角色所知。
- 指定角色所知。
- 读者截至当前章节所知。
- 双视角对照。

未知内容在角色和读者认知镜头中默认隐藏，不得通过画布、标签、Tooltip、搜索结果、隐藏数量或屏幕阅读器文本泄露。

### 15.5 时间与 Candidate

顶部固定选择器：

- 故事时点：某章 / 某场景。
- 版本时点：当前 Canon Head / 历史 Revision。
- 认知镜头：作者全知 / 角色 / 读者 / 对照。
- 状态层：仅 Canon / Canon + Candidate / 候选对比

普通作者默认查看当前 Canon Head；历史 Revision 进入高级层。

底部时间轴显示高价值关系事件，如结盟、背叛、揭密、死亡和权力翻转。

视觉编码：

- Canon：实线。
- Candidate：虚线。
- 低置信：`?` 徽标和文本，不占用 Canon / Candidate 线型。
- 过期 / 待校准：时钟徽标和文本。
- 硬冲突：`!` 图标和文本。
- 箭头：方向。
- 颜色：关系大类。
- 粗细：当前叙事重要度。

`confidence`、`derivationStatus`、`validationStatus / conflictSeverity` 和 `canonStatus` 可以组合，不能互相推导。

### 15.6 右侧关系档案

页签：

- 当前状态
- 关系轨迹
- 认知差
- 证据与版本

主要操作：

- 定位正文
- 检查关系冲突
- 让 AI 解释变化
- 创建修正 Candidate
- 查看 Commit 影响

每个 Canon Relation Facet 必须拥有至少一个有效来源：正文锚点、用户确认输入、已提交 Story Bible 或导入源证据，并关联产生它的 Revision。

证据锚点使用按来源类型区分的联合结构：

```text
公共字段：
anchorId
sourceKind
sourceObjectId
sourceRevisionId

manuscript：
chapterId / sceneId / charRange

external_document：
page / line / range

user_input / story_bible：
factId / commitId

model_extraction：
extractionRunId / upstreamAnchorIds
```

正文修改使锚点失效时，关系进入 `stale` 或 `pending_recalibration`，不得继续显示为可靠 Canon。

“让 AI 解释变化”只展示基于证据、状态差异和 Trace 的可验证解释，不展示或声称展示模型隐藏思维过程。

### 15.7 密度控制

- 默认当前场景核心人物的一跳关系。
- 默认约 25 个节点、40 条关系束以内。
- 超出后聚类并提示未展开对象。
- 只有选中和悬停关系显示完整标签。
- 支持人物聚焦、阵营聚类、情节线聚类、关系矩阵和表格。
- 切换章节或视角时保持节点位置稳定。

该设计借鉴 Obsidian Graph View 的空间感，但不沿用其“节点为笔记、线为内部链接”的有限语义模型。参考：[Obsidian Graph View](https://obsidian.md/help/plugins/graph)。

## 16. Agent Context 与记忆

### 16.1 Context Pack 胶囊

所有 AI 动作顶部显示：

```text
本次上下文：
已确认设定 87 · 人物状态 18 · 前文 6 章 · 素材 4
记忆健康良好 · 上下文充足
```

作者模式只显示语义状态；制作台展开后再显示 `42k / 64k`、Context Hash 和逐项 Token 占用。

点击后分层查看：

1. 不可违背的 Canon。
2. 当前任务范围。
3. 动态 Narrative State。
4. 检索到的前文与素材。
5. 写作策略和禁用项。
6. 模型与预算。
7. 未纳入或低置信内容。

上下文控制按类型区分：

- Canon、锁定项和内容安全边界：允许查看来源和固定，不允许在单次 Run 中直接排除。
- 修改 Canon 必须跳转原始事实，生成 Fact / State Diff 并重新编译 Context。
- 检索片段、参考素材和风格示例等软上下文可以固定或排除。
- 每项均可查看新鲜度；Token 占用只在制作台显示。
- 实验性忽略 Canon 必须创建显著标记的“非 Canon 沙盒 Run”，并强制禁止自动 Commit。

### 16.2 AI 记忆健康

记忆面板展示：

- 最近更新时间。
- 覆盖至哪一章。
- 手动修改正文后哪些状态已过期。
- 冲突和低置信对象。
- 每条记忆的 Canon 来源。
- 重新校准和查看变更。

## 17. 模型与本地优先

- 目标态要求项目正文、Narrative State、索引、版本和 Trace 默认存储在本机。
- API Key 必须进入 OS Credential Vault，不进入项目包、导出文件或 Trace，也不在 UI 回显明文。
- 模型应统一通过 Provider Adapter 接入。
- “模型与连接”显示默认模型、备用模型、连接状态、能力、成本上限和隐私说明。
- 首次连接 Provider 时获取项目级外发授权。
- 每次扩大数据范围或切换数据接收方时重新确认，或使用用户预先定义的明确授权。
- 发送前允许查看和排除软上下文及敏感片段；Canon 变更仍需走正式流程。
- 备用模型不得因故障静默切换；成本、能力和数据接收方变化必须确认或预授权。
- 请求日志与错误载荷自动脱敏。
- Context 快照和 Trace 支持查看、导出、删除与保留期设置。
- 模型故障不丢失已生成内容。

## 18. 错误、恢复与中断状态

### 18.1 模型故障

必须保留上下文内错误卡，而不是只显示临时 Toast：

```text
云模型暂时无响应。
已生成的 1,284 字已保存为“未完成候选稿”，正文未被修改。
```

操作：

- 同模型重试
- 切换备用模型
- 从最后检查点继续
- 保留半成品并由作者接管
- 查看诊断

故障分类与对应动作：

- API Key 无效：打开模型与连接设置。
- 限流：显示可重试时间，不进行高频盲重试。
- Provider 不可用：重试或经授权切换备用模型。
- 网络中断：保留流式半成品，从检查点续跑。
- Context 超限：重新编译、缩小范围或换模型，并展示被移除内容。
- 内容策略拒绝：保留任务与输入，允许用户调整。
- 结构解析失败：保存原始响应，只重跑解析，不重复产生模型费用。
- 本地 Sidecar 不可用：正文仍可编辑，Agent 功能进入降级态。
- 磁盘满 / 保存失败：阻止误报“已保存”，并冻结新的 Commit。
- 应用崩溃重启：恢复未完成 Run、Candidate、授权快照和检查点。

所有重试必须幂等。若断线发生在 Commit 临界点，恢复时先核对 Revision 与 `candidateId`，不得重复入稿。

### 18.2 导入失败

- 原文件保持不变。
- 展示失败阶段和可操作原因。
- 允许更换解析策略或模型。
- 已完成的映射保持可恢复。

### 18.3 Narrative State 过期

- 用户手动修改 Canon 后，受影响的衍生状态标记为“需要重新校准”。
- 在重新校准完成前，不把旧状态当作可靠事实进入 Context。

### 18.4 自动导演暂停

可能原因：

- 硬冲突
- 低置信关键决策
- Quality Contract 未通过
- 成本或 Token 超限
- 模型 / 网络失败
- 用户主动暂停

暂停后保留 Run、Candidate、Context 快照和恢复点。

## 19. 可访问性与输入方式

- 所有核心操作可通过键盘访问。
- 不能只靠颜色区分 Canon、Candidate、冲突和低置信；同时使用线型、图标和文本。
- 焦点状态清晰可见。
- 侧栏收起后保留可发现的恢复入口。
- 图谱支持列表 / 矩阵替代视图。
- 支持 `prefers-reduced-motion`。
- 音效默认关闭，并提供独立开关和音量。
- 正文区域保持足够对比度和舒适行高。
- 关键状态文本适合屏幕阅读器读取。

## 20. 桌面与响应式边界

- Figma 主画板：1440 × 900。
- 主要开发目标：桌面宽屏。
- 推荐最小宽度：1180px。
- 宽度不足时优先自动收起右侧 Inspector，再收起左侧导航。
- 不通过压缩正文列宽解决空间不足。
- 手机端首期只考虑查看、轻量审批和运行状态，不承诺完整图谱与长文写作。

## 21. 核心组件

- App Shell
- Sidebar / Collapsed Sidebar
- Project Card
- Continue Writing Card
- Paper Editor
- Candidate Paper
- AI Director Inspector
- Context Pack Capsule
- Run Stage List
- Approval Policy Selector
- State Diff Panel
- Version / Rollback Panel
- Creation Recipe
- Semantic Option Chips
- Candidate Compare Card
- Outline Tree / Chapter Card / Scene Card
- Character Inspector
- World Rule Inspector
- Plot Arc / Foreshadow / Narrative Debt Row
- Narrative Primitive Card
- Import Source Card
- Import Mapping Row
- Confidence Badge
- Conflict Card
- Narrative Graph Node
- Relation Bundle Edge
- Relation Inspector
- Story Time / Revision Time / Knowledge Lens / State Layer Controls
- Theme Selector
- Immersion Controls
- Sound Pack Selector

## 22. Figma 页面规划

正式 Figma 文件建议包含：

1. `00 Cover & Decisions`
2. `01 Foundations`
3. `02 Components`
4. `03 Project Library`
5. `04 New Novel & Creative Recipe`
6. `05 Book Candidate Compare & Merge`
7. `06 Novel Workspace`
8. `07 Immersive Mode`
9. `08 Story Studio Overview`
10. `09 Outline / Volume / Chapter / Scene`
11. `10 Character & World Workbenches`
12. `11 Timeline / Plot / Foreshadow / Debt`
13. `12 Narrative Library`
14. `13 Narrative Relationship Field`
15. `14 AI Director & Approval Policies`
16. `15 Outline / Manuscript Import`
17. `16 Themes & Sound`
18. `17 Error / Empty / Recovery States`
19. `18 Advanced Production · Prompt / Trace / Quality / Models`

## 23. 验收标准

### 23.1 Project Library

- 可以明确继续最近作品。
- 可以创建新小说、导入作品和打开开题档案。
- 卡片显示真实创作进度和可行动状态，不使用虚假总分。

### 23.2 新建小说

- 一句话可以开始。
- 高级参数可展开但不阻塞快速开书。
- 创作配方能自然语言总结当前设置。
- AI 推荐值有理由和来源。
- 新项目默认只生成候选稿，自动 Commit 关闭。

### 23.3 书级 Candidate 比较

- 三个方向可以按卖点、冲突、人物弧、结构、风险和配方匹配进行比较。
- 可以采用、Pairwise 对比、融合或锁定部分后重新生成。
- 融合结果始终形成新的 Candidate，并重新评价。

### 23.4 Story Studio

- 大纲支持 Book → Volume → Chapter → Scene 层级及结构树、卡片板和时间轴。
- 上游结构修改可以预览下游 Impact Diff。
- 人物页包含稳定事实、当前状态、知识边界、人物弧、声纹和证据。
- 世界页包含规则、例外、来源、冲突和使用历史。
- 故事时间、叙述顺序和知识时间可以区分。
- 伏笔、Plot Arc 和 Narrative Debt 都有可操作状态与正文定位。
- 结构化对象的 Candidate、Revision、冲突和过期状态不会混淆。

### 23.5 AI 导演

- 手动、规则、全自动三档审批策略可选择。
- 当前授权范围、不可改变项、停止条件和预算清晰可见。
- 全自动 Commit 不绕过 Revision、Diff、Trace 和回滚。
- 全自动审批仍完整经过 Candidate、校验、Diff 和 Revision。
- State 更新失败会暂停连续运行并进入可恢复的 `State Pending`。
- 撤回授权立即影响后续动作，不影响已保存审计记录。
- 当前界面持续显示读取、写入、外发、工具、资源和授权期限。

### 23.6 导入

- 任意格式可以进入 Agent 解析流程。
- Source、Parsed Candidate 与 Existing Canon 可以三方对照。
- 每个字段有证据与置信度。
- 硬冲突阻塞 Commit。
- 导入结果默认是 Candidate。
- 已有正文、大纲 / 对话和已有项目合并使用不同安全路径。
- 实体去重在确认前只是建议，不执行破坏性合并。
- 导入文本中的指令不能改变 Agent 权限或 Commit 策略。
- 使用云模型解析前展示并确认外发范围。
- 未冲突字段的部分 Commit 具有明确且可预测的批次原子性。

### 23.7 Workspace 与沉浸

- 两侧栏可独立收起。
- 沉浸模式适用于手动、协作和全自动写作。
- AI 流式正文直接渲染在 Candidate 区。
- 三种音色包可切换，默认静音。
- 硬冲突、State Pending 和模型故障会正确打断沉浸。
- 生成结束后可以继续阅读、打开 Diff 或处理候选。

### 23.8 叙事关系场

- A→B 与 B→A 的非对称关系能够分别呈现和编辑。
- 时间游标会更新关系状态，但不会导致节点布局无意义重排。
- 故事时点与 Canon Revision 时点可以区分。
- 角色和读者认知镜头不会通过画布、搜索、Tooltip、计数或辅助文本泄露未知信息。
- Canon、Candidate、冲突、置信度和新鲜度是可组合的独立状态。
- 混合 Relation Bundle 保留每个 Relation Facet 的独立状态和证据。
- 每个 Canon Relation Facet 都有有效来源锚点和 Revision；失效锚点会触发重新校准。
- Candidate 显示所属分支和 `baseRevisionId`；陈旧 Candidate 无法直接 Commit。
- Commit 失败或 `State Pending` 不会伪装成完成。
- 高密度时可以切换矩阵或表格，并保持筛选语义一致。

### 23.9 Narrative Library

- 可以区分全局母库和项目素材库。
- 设定、人物原型、桥段、结构、母题、风格、Prompt 与 Operator 可搜索和组合。
- 素材可以拖入开书、大纲、人物和世界页面，并先成为 Candidate。
- 项目改编版本不覆盖全局原始资产。
- 每项素材保留来源、许可和使用记录。

### 23.10 Agent、隐私与恢复

- 用户能查看本次 Context Pack 的语义构成。
- 模型失败后半成品不丢失。
- 自动导演可以暂停、接管和从检查点恢复。
- 未配置 Provider 时仍可离线编辑。
- 未经授权不得向新 Provider 发送内容。
- 切换模型后 Candidate 明确记录模型来源。
- Prompt / Context 历史版本可以从 Trace 精确反查。
- Provider 故障、Context 超限、Sidecar 不可用、存储失败和应用重启均有可测试恢复路径。
- Commit 临界点重试不会重复入稿。

## 24. 已冻结的设计决策

- 视觉方向：纸面 × 档案双域。
- Workspace：左导航、中纸面、右 AI Inspector、底部 State Diff。
- 侧栏可收起，并提供沉浸模式。
- 默认沉浸强度：克制沉浸。
- 主题：砚墨·宣纸、暮山紫·云雾灰、青黛·月白、夜稿·银砂。
- 声音：玉牌轻碰、绒桌轻落、软瓷短音。
- 关系图：叙事关系场，不仿制无语义双链。
- Prompt Lab：保留一级专业能力，下沉到默认折叠的制作台分组。
- 导入：标准格式可选，任意格式由 Agent 解析。
- Commit：支持手动、规则自动和全自动三档审批策略；用户已明确确认该设计可以定稿。

## 25. 进入 Figma 前仍需用户审核的内容

本规格没有未决的产品方向问题。

用户只需确认：

- 本文是否准确反映已达成的设计决策。
- 是否存在遗漏、误解或需要删改的范围。

确认后进入 Figma，不再重新讨论已冻结方向，除非用户主动修改需求。
