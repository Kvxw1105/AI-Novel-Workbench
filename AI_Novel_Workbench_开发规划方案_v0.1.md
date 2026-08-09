# AI Novel Workbench / Narrative Intelligence Studio
## AI 长篇小说创作工作台开发规划方案 v0.1

版本：v0.1  
日期：2026-08-10  
状态：PLANNED  
核心定位：面向长篇小说创作的 Narrative Intelligence Runtime + Professional Creative Workbench

---

# 一、项目决策

建议正式立项，并直接按照“专业 AI 小说创作工作台”建设。

产品目标包含四个彼此独立、又需要统一运行的能力：

**持续写。**  
能够支撑几十万字乃至更长作品，维护人物、设定、时间、关系、信息差、伏笔、剧情线和叙事债。

**写得好。**  
建立小说技法、人物真实性、情节质量、语言质量、场景功能和审美评价体系。

**写得对。**  
能够按照不同小说类型、目标读者、作品定位、作者偏好和质量等级产生不同结果。

**越写越懂。**  
从作者的接受、拒绝、改写、A/B 选择和已完成正文中逐渐建立作品级与作者级 Taste Profile。

最终产品不以“一次生成一段文字”为核心完成点。

真正的完成链：

```text
创作意图
→ 叙事设计
→ Narrative Objects
→ Prompt Compiler
→ 模型生成
→ Quality Engine
→ 修改与候选竞争
→ 人类确认
→ Commit
→ Narrative State 更新
→ 下一轮创作
```

---

# 二、开发最高原则

## 2.1 功能落地优先

优先让真实功能跑起来，再让抽象体系逐步稳定。

任何架构、Schema、Agent、Prompt、知识图谱和设计系统，如果暂时没有服务真实创作链路，不允许长期单独建设。

每个开发节点都必须回答：

> 用户现在多获得了一项什么真实可用能力？

禁止用“已经搭好了框架”“接口预留好了”“以后可以扩展”冒充功能推进。

## 2.2 大步推进，默认激进

本项目不采用“先做极薄 MVP，几个月以后再慢慢补”的开发思想。

每个里程碑直接推进一个**完整纵向能力簇**。

例如正文生成第一次落地时，就同时带上：

```text
场景目标
+ Narrative Context
+ Prompt Compile
+ 多候选
+ 基础评价
+ 接受/拒绝
+ Commit
+ State Update
```

不允许长期停留在：

```text
输入框
→ 调 LLM
→ 返回文字
```

激进的对象是**功能范围和产品能力**。

数据库、用户数据、Canonical Manuscript、版本历史和已经确认的故事状态仍然要求可回滚、可追踪、可验证。

## 2.3 每次推进都形成真实纵切

禁止“前端做完以后等后端”“Schema 全设计完再写业务”“Agent 架构做完再接小说”。

采用：

```text
UI
→ Runtime
→ Domain Logic
→ LLM
→ Artifact
→ Evaluation
→ Persistence
→ UI Feedback
```

一次贯通。

## 2.4 正文是作品 Canonical Source

小说正文必须长期保留为最高价值原始资产。

Narrative State、Knowledge Graph、摘要、人物状态、RAG Chunk、质量报告等均属于衍生状态。

任何 AI 提取错误都不得反向静默修改正文。

## 2.5 AI 候选不自动成为 Canon

生成稿、剧情方案、人物设定和 State Extraction 默认属于 Candidate。

只有用户确认或系统处于明确授权的自动导演模式时，才能 Commit。

Commit 必须生成：

```text
Revision
State Diff
Prompt Trace
Evaluation Record
Rollback Point
```

## 2.6 Prompt 是正式产品资产

Prompt 不作为散落字符串管理。

统一进入 Prompt Runtime：

```text
Prompt Atom
→ Prompt Module
→ Narrative Operator
→ Workflow
→ Prompt Profile
```

需要版本号、作用域、输入输出、约束、Evaluator 和历史表现。

## 2.7 模型可替换

GPT、Claude、Gemini、DeepSeek、本地模型及后续模型统一通过 Model Runtime Adapter 接入。

UI 和 Narrative Runtime 不直接依赖某家模型协议。

模型是执行器。

小说项目、Prompt、Narrative State、Taste Data 和质量标准属于我们的产品资产。

## 2.8 前端从第一阶段开始就是正式产品

禁止“功能先用 Bootstrap/默认组件凑合，以后再美化”。

UI 会反过来决定复杂小说系统是否真的可用，因此第一阶段就建立正式 Design System、Application Shell 和两个真实 Showcase。

主产品原型：

**C：创作工作台型**

辅助原型：

**D：内容叙事型**

工作区负责效率，项目入口、作品展示、空状态与关键生成节点负责情绪和品牌表达。

---

# 三、已有资产直接成为项目冷启动优势

现有 Notion 已经形成相当完整的小说素材母库。

当前总库明确包含男频 300 设定、女频 300 设定、脑洞短篇 300 设定，共约 900 个设定。

此外已经存在：

- 角色模板库，约 300 个角色原型；
- 经典桥段 / Trope 库；
- 情节结构模板库；
- 情感内核 / 母题库；
- 金句 / 台词模板库；
- 氛围 / 风格参考库。

这些数据不能只作为 RAG 文档塞给模型。

需要建立：

```text
Raw Narrative Library
        ↓
Normalization
        ↓
Narrative Object Classification
        ↓
Narrative Primitive
        ↓
Narrative Operator
        ↓
Prompt
        ↓
Evaluator
```

形成真正可执行的：

**Compiled Narrative Library。**

---

# 四、产品总体架构

```text
AI NOVEL WORKBENCH
│
├── Product Shell
│   ├── Project Library
│   ├── Manuscript Editor
│   ├── Story Studio
│   ├── Prompt Lab
│   ├── Quality Lab
│   ├── Narrative Library
│   └── Run / Trace / Version
│
├── Writing Runtime
│   ├── Semantic Scope
│   ├── Writing Actions
│   ├── Semantic Patch
│   ├── Diff
│   └── Version
│
├── Narrative Runtime
│   ├── Narrative Objects
│   ├── Story Bible
│   ├── Narrative State
│   ├── Timeline
│   ├── Character State
│   ├── Knowledge State
│   ├── Relationship State
│   ├── Plot Threads
│   ├── Foreshadowing
│   └── Narrative Debt
│
├── Prompt Runtime
│   ├── Prompt Atom
│   ├── Prompt Module
│   ├── Narrative Operator
│   ├── Prompt Compiler
│   ├── Prompt Profile
│   └── Prompt Experiment
│
├── Creative Runtime
│   ├── Plot Engine
│   ├── Character Simulator
│   ├── World Simulator
│   ├── Scene Designer
│   ├── Trope Engine
│   ├── Theme Engine
│   └── What-if Simulator
│
├── Quality Runtime
│   ├── Quality Contract
│   ├── Hard Constraint Checker
│   ├── Character Critic
│   ├── Human Texture
│   ├── Prose Critic
│   ├── Reader Simulator
│   ├── Pairwise Judge
│   └── Repair Engine
│
├── Taste Runtime
│   ├── Book Taste
│   ├── Author Preference
│   ├── Style Anchors
│   ├── Accept / Reject Learning
│   └── Prompt Performance
│
└── Model Runtime
    ├── Provider Adapter
    ├── Capability Detection
    ├── Model Router
    ├── Cost / Token
    ├── Retry / Fallback
    └── Trace
```

---

# 五、推荐工程形态

首发采用：

**Desktop-first + Local-first + Web-capable。**

建议技术形态：

```text
Electron
+
React / TypeScript
+
Python Local Sidecar / FastAPI
+
SQLite
```

Python 侧负责：

```text
LLM orchestration
Narrative Runtime
Prompt Compiler
Evaluation
RAG
Graph / State Extraction
```

TypeScript 侧负责：

```text
Product Shell
Editor
Story UI
Prompt Lab
Quality Lab
Visual System
Desktop Integration
```

SQLite 第一阶段同时承担：

```text
项目数据
版本
Narrative Objects
Prompt Assets
Evaluation
Taste Events
Runtime Logs
```

全文检索、Embedding 和 Graph 先通过本地适配层完成。

不在第一阶段强制引入 Neo4j、微服务、Kafka 等大型基础设施。

目标是**大功能，低基础设施摩擦**。

---

# 六、核心数据对象

第一版必须正式定义以下对象：

```text
NovelProject

ManuscriptDocument
Volume
Chapter
Scene

NarrativeObject
Character
Relationship
WorldRule
Faction
Location
Item
Concept

PlotThread
Event
TimelineEntry
Foreshadow
NarrativeDebt

NarrativeStateSnapshot

PromptAtom
PromptModule
NarrativeOperator
PromptProfile

NovelQualityContract

Candidate
Evaluation
Revision
Commit

TasteEvent
StyleAnchor
PreferenceProfile
```

其中 `NarrativeObject` 统一使用：

```text
type
schemaVersion
properties
relations
source
confidence
canonStatus
createdAt
updatedAt
```

这样角色、设定、桥段、母题等可以统一进入 Narrative Runtime，同时仍保持各自 Schema。

---

# 七、Prompt Runtime

Prompt Runtime 是核心研发主线之一。

每一个可执行 Prompt 必须拥有结构化定义。

建议基本 Contract：

```yaml
id:
version:

domain:
object_type:
operation:
scope:

goal:

reads:
writes:

required_context:

constraints:

prompt_template:

examples:

evaluators:

repair_strategy:

model_preferences:

performance:
```

例如：

```text
domain: character
object: character
operation: simulate

reads:
- character_state
- relationship_state
- current_scene
- character_knowledge

goal:
推演人物在当前刺激下最可信的行为

constraints:
不得使用人物未知信息
不得为了推动剧情改变核心人格
```

这会让 Prompt 从“提示词收藏”升级为**可执行创作程序**。

---

# 八、Narrative Operator

第一批 Operator 不追求数量爆炸。

先把最关键的几十项做到真正能工作，例如：

```text
CREATE_CHARACTER
DEEPEN_CHARACTER
SIMULATE_CHARACTER
REPAIR_OOC

CREATE_CONFLICT
ESCALATE_CONFLICT
CREATE_DILEMMA

GENERATE_PLOT_BRANCH
SIMULATE_CONSEQUENCE
REPAIR_PLOT_HOLE

PLANT_FORESHADOW
REINFORCE_FORESHADOW
PAYOFF_FORESHADOW

INCREASE_SUBTEXT
REMOVE_OVER_EXPLANATION
ADD_EMOTIONAL_LAG
BREAK_DIALOGUE_COOPERATION

ADD_HUMAN_TEXTURE
REDUCE_AI_REGULARITY

CREATE_SCENE
RESTRUCTURE_SCENE
INCREASE_SCENE_TENSION

GENERATE_CHAPTER
REPAIR_CHAPTER
```

Notion 里的 Trope、人物原型、母题、结构模板逐步编译成这些 Operator 可以调用的 Narrative Primitive。

---

# 九、Novel Quality Contract

“符合标准”必须成为程序能理解的对象。

第一版 Contract 至少包括七组指标。

## Hard Constraints

```text
Canon consistency
Timeline consistency
POV consistency
Knowledge boundary
World rule consistency
Character identity
```

## Narrative

```text
Scene function
Forward motion
Conflict
Cause-effect
Information change
Power shift
Emotional turn
Payoff
```

## Character

```text
Behavior credibility
Motivation
Voice distinction
Self-deception
Emotional inertia
Relationship consistency
Author convenience
```

## Prose

```text
Narrative distance
Sentence rhythm
Concrete detail
Dialogue quality
Subtext
Explanation ratio
Abstraction ratio
Repetition
Paragraph rhythm
Voice consistency
```

## Human Texture

```text
Over-explanation
Over-rationalization
Dialogue cooperation
Emotional neatness
AI regularity
Life noise
Behavioral leakage
Human contradiction
```

## Reader Experience

```text
Curiosity
Concern
Desire
Anticipation
Anger
Identification
Fantasy
Shock
Payoff
```

## Genre / Target

不同类型通过 Quality Profile 改变权重。

因此：

```text
精品商业男频
现实主义
悬疑
言情
甜宠
都市
科幻
文学小说
实验小说
```

拥有不同质量函数。

---

# 十、Creative Search：正文禁止只生成一次

关键场景和章节默认允许生成多个 Candidate。

```text
Plan
↓
Candidate A
Candidate B
Candidate C
↓
Hard Check
↓
Evaluator Jury
↓
Pairwise Compare
↓
Diagnosis
↓
Targeted Repair
↓
Candidate D
↓
Human / Auto Select
↓
Commit
```

参考开源方向包括：

- NousResearch/autonovel：Foundation、逐章生成、adversarial editing、reader panel、rewrite、head-to-head comparison。
- AuthorAgent：contradiction detection、per-character voice critic、anti-slop、judge → reflect → revise。

我们的差异化重点继续向前推进：

**Quality Contract + Targeted Repair + Taste Learning。**

---

# 十一、Evaluator 架构

Evaluator 不采用单一“总分 92”。

建立 Jury：

```text
Continuity Judge
Character Judge
Plot Judge
Humanity Judge
Prose Judge
Genre Judge
Reader Judge
```

机械检测和 LLM 判断分开。

机械检测：

```text
重复
禁词
句式异常
长度
POV 标记
角色名称
时间冲突
知识越界候选
Prompt / Schema 完整性
```

LLM Judge：

```text
人物可信度
剧情力度
潜台词
真人感
情感
文风
读者欲望
```

高主观项目优先：

**Pairwise A/B → Ranking → Elo/Glicko。**

我们可以借鉴 Creative Writing Benchmark / Longform Writing Bench 等评估形态，再加入中文小说专属指标。

---

# 十二、Narrative State Engine

正文 Commit 后运行：

```text
Accepted Manuscript
↓
State Extraction
↓
State Diff Preview
↓
Validate
↓
Commit State
```

需要追踪：

```text
Character State
Character Knowledge
Reader Knowledge
Relationship State
Location
Physical State
Possessions
Goals
Secrets
Timeline
Plot Threads
World Facts
Foreshadowing
Narrative Debt
```

Story Bible 和 Knowledge Graph 分开。

Story Bible 管当前明确事实。

Knowledge Graph 管跨章节关系与隐含连接。

---

# 十三、Notion Narrative Library 编译计划

现有 Notion 保持原状，作为：

**Raw Narrative Library。**

新增内部 Compiled Schema：

```text
NarrativePrimitive

objectType
function
genre
readerEffect
scale

preconditions
requiredInputs

stateEffects

compatibleWith
conflictsWith

setupCost
payoffPattern

clicheRisk
freshnessStrategy

failureModes

operators
promptAtoms
evaluators
```

第一批优先编译：

```text
Trope
Plot Structure
Character Archetype
Theme
Setting
```

金句/台词数据第一阶段主要提炼：

```text
台词机制
情绪机制
结构模式
改写技巧
```

避免直接形成“照抄句子库”。

---

# 十四、前端总体方向

视觉命题：

> **冷静的文学编辑室 × 可视化叙事档案 × 活着的时间流。**

媒介核心：

```text
纸
墨
档案
批注
时间线
关系线
版本痕迹
```

强调“写作者正在控制一个活着的故事世界”。

不采用：

```text
通用紫蓝渐变
满屏玻璃拟态
所有内容大圆角卡片
无意义粒子
假数据仪表盘
满屏 AI 光效
```

品牌艺术集中于：

```text
Project Library
New Novel
Empty State
Book Cover
Story Generation
Major Payoff
Simulation
```

高频工作区保持克制、精确、高密度。

---

# 十五、前端核心页面

## 1. Project Library

作品书架。

展示：

```text
封面
当前卷 / 章
字数
主要剧情状态
最近编辑
Narrative Health
```

视觉允许较强作品感。

## 2. Novel Workspace

全产品核心。

布局：

```text
左：
Story Navigator

中：
Manuscript / Scene Editor

右：
Context Inspector / AI Director

底：
Quality / State Diff / Version / Trace
```

左栏可以切换：

```text
章节
人物
世界
情节线
时间线
伏笔
叙事债
素材
```

右栏不只是聊天。

根据当前选中对象自动变成：

```text
Character Workbench
Scene Workbench
Plot Workbench
Style Workbench
Revision Workbench
```

## 3. Story Studio

视觉化处理：

```text
Plot Arc
Timeline
Relationship
Knowledge Difference
Foreshadow
Narrative Debt
```

这里的图不是装饰。

每个节点都是真实 Narrative Object。

## 4. Prompt Lab

必须成为一级页面。

能力包括：

```text
Prompt Atom 管理
Prompt Module
Operator
Prompt Profile
变量
Context Preview
最终 Messages Preview
A/B Test
模型对比
版本
Performance
```

## 5. Quality Lab

展示：

```text
当前 Quality Contract
各维度诊断
Hard Violations
Human Texture
Character Critic
Reader Feedback
Candidate Comparison
Repair Suggestions
```

点击一个问题，直接定位正文。

## 6. Narrative Library

浏览：

```text
设定
角色
桥段
结构
母题
风格
Prompt
Operator
```

允许：

```text
收藏
组合
拖入项目
让 AI 变体
编译成项目资产
```

---

# 十六、前端实施硬规则

实际开发前端时，默认遵循以下前端能力：

```text
kv-frontend-upgrade-director
guided-ui-art-director
huashu-design-cn
browser-driven-product-auditor
```

优先先做两个真实 Showcase：

**Project Library / New Novel**

和

**Novel Workspace**

Showcase 必须连接真实状态和真实接口。

禁止做两张漂亮静态页面以后声称前端完成。

---

# 十七、开发里程碑

每个里程碑都是“大切片”。

## M0 — Product Foundation Big Bang

一次完成项目真正能够开发和使用的底座。

交付：

```text
Electron Product Shell
正式 Design Tokens
Project Library
Novel Workspace
Manuscript Editor
SQLite Project Store
Model Runtime Adapter
模型配置
Prompt Registry
Prompt Compiler v0
Narrative Object Schema v0
Run Event / Trace
Undo / Version 基础
```

同时建立：

```text
AGENTS.md
docs/product/
docs/architecture/
docs/ui/
.agent-harness/
```

完成门：

应用能够真实启动；

可以创建小说项目；

可以编辑和保存正文；

可以调用至少两类 Provider Adapter；

可以运行一个真实 Prompt；

可以查看 Prompt 最终上下文；

可以保存版本并恢复。

## M1 — First Real Novel Production Loop

这一阶段直接打通小说主链。

```text
Idea
↓
Book Positioning
↓
Premise
↓
Characters
↓
World
↓
Plot Structure
↓
Volume / Chapter Plan
↓
Scene Plan
↓
Draft Candidates
↓
Basic Evaluation
↓
Accept
↓
Commit Chapter
↓
Update Narrative State
↓
Next Chapter
```

同时加入：

```text
自动导演模式
专业工作台模式
章节 Candidate
Scene Objective
Context Compiler
基础 State Extraction
```

完成门：

一个真实小说项目可以连续生成多章；

后一章能够读取前文 Canon 与 State；

修改一章以后状态可以重新计算；

拒绝 Candidate 不污染 Canon；

整个链有 Trace。

## M2 — Quality Engine War Machine

第二阶段直接把“写得好”做成产品。

交付：

```text
Novel Quality Contract
Character Critic
Plot Critic
Human Texture Evaluator
Prose Evaluator
Reader Simulator

Multi Candidate
Pairwise Comparison
Candidate Tournament
Targeted Repair
AI Regularity Rules

Style Anchor
Good / Bad Example
Quality Report
```

开始建立测试集：

```text
优秀样本
失败样本
AI味样本
人物OOC样本
剧情便利样本
高追读样本
低追读样本
```

完成门：

同一个 Scene 能生成多个候选；

系统能够解释各自主要问题；

可以针对单一问题定点 Repair；

Repair 后重新评价；

用户可以盲选；

选中结果进入 Prompt Performance 数据。

## M3 — Long Novel Intelligence

开始真正解决超长篇。

交付：

```text
Story Bible
Character State
Knowledge Matrix
Relationship State
Timeline
Plot Threads
Foreshadow Ledger
Narrative Debt
RAG
Knowledge Graph
Context Budget Manager
Existing Novel Import
```

关键能力：

系统可以回答：

```text
这个人物现在在哪里？
他知道什么？
他不知道什么？
他和谁关系恶化了？
哪些伏笔还没收？
这个设定第一次在哪里出现？
这一章有没有和前文矛盾？
```

完成门：

导入长篇作品后可以建立 Story Bible；

能够定位跨章节事实；

可以对新章节做 Continuity Review；

能够在长上下文之外工作。

## M4 — Narrative Primitive & Prompt Operating System

此阶段把 Notion 资产真正变成发动机。

交付：

```text
Notion Importer
Narrative Primitive Compiler
Operator Registry
Trope Engine
Character Archetype Engine
Theme Engine
Plot Structure Engine
Genre Pack

Prompt Lab Pro
Prompt A/B
Prompt Version
Prompt Performance
Workflow Composer
```

一个用户可以说：

> 给我设计一个都市悬疑故事，要有集体记忆篡改母题，主角是落魄调查员，中段使用身份误导，结尾做全程回忆反转。

系统会自动完成：

```text
检索 Primitive
↓
组合
↓
检查冲突
↓
形成 Narrative Architecture
↓
编译 Prompt
↓
生成方案
```

## M5 — Taste Learning & Self Evolution

建立真正难复制的长期能力。

记录：

```text
Accept
Reject
Manual Edit
A/B Selection
Rewrite Distance
Favorite Passage
Deleted Pattern
Repeated Correction
```

形成：

```text
Book Taste Profile
Author Preference Profile
Genre Taste Profile
Prompt Performance Profile
Model Performance Profile
```

然后参与：

```text
Prompt Selection
Candidate Ranking
Style Control
Evaluator Weight
Model Routing
```

系统开始知道：

> 这个作者经常删掉解释性句子。

> 这本书的对白倾向短句、回避和潜台词。

> 某 Prompt 在感情戏上表现稳定，在动作戏上表现差。

## M6 — Professional Productization

完成真正产品级闭环：

```text
Backup
Crash Recovery
Autosave
Migration
Export
Import
ePub / Markdown / DOCX
Project Package
Prompt Pack
Narrative Pack
Agent Handoff
Diagnostics
Cost Dashboard
Provider Fallback
Installer
Upgrade
Rollback
```

此阶段再考虑：

```text
Cloud Sync
Account
Collaboration
Marketplace
Publishing
Platform Data Feedback
```

---

# 十八、v0.1 Release Gate

v0.1 不以“功能数量”定义。

必须完成以下真实路径：

```text
创建一本书
↓
生成完整书级架构
↓
产生人物 / 世界 / 情节对象
↓
规划章节和场景
↓
生成多个正文候选
↓
运行质量评价
↓
用户选择或返修
↓
Commit
↓
Narrative State 更新
↓
继续生成下一章
```

并通过一轮连续多章节自动 Smoke Run。

这才允许叫：

**AI Novel Workbench v0.1。**

---

# 十九、工程目录建议

```text
ai-novel-workbench/

apps/
  desktop/
  api/

packages/
  narrative-core/
  manuscript-core/
  prompt-runtime/
  quality-engine/
  taste-engine/
  model-runtime/
  narrative-library/
  shared-schemas/
  ui-system/

data/
  primitives/
  genre-packs/
  prompt-packs/
  evals/

docs/
  product/
  architecture/
  decisions/
  ui/
  evals/
  checkpoints/

.agent-harness/
  current-state.md
  decisions.md
  protected-behavior.md
  acceptance.md
  handoff.md

AGENTS.md
README.md
TASK.md
```

---

# 二十、Agent 开发治理

开发从第一天就适配本地 Agent。

根级 `AGENTS.md` 规定：

```text
项目目标
架构
数据不变量
Canonical Source
保护区
测试命令
Git 规则
完成定义
```

每个里程碑形成单独 Task Card：

```text
CURRENT REALITY
TARGET
SCOPE
NON-GOALS
FILES / MODULES
ACCEPTANCE
TESTS
ROLLBACK
HANDOFF
```

状态严格区分：

```text
PLANNED
IMPLEMENTED
LOCAL_VERIFIED
COMMITTED
PUSHED
PR_OPEN
CI_PASSED
RELEASED
```

这样 Codex、Claude Code 或其他 Agent 不容易把“写了代码”误报成“功能完成”。

---

# 二十一、测试战略

同时维护四类测试。

## 软件测试

```text
Unit
Schema
API
Persistence
Migration
UI
E2E
```

## Narrative State 测试

人为制造：

```text
时间矛盾
死亡角色复活
知识越权
关系错乱
世界规则冲突
伏笔遗忘
物品凭空出现
```

验证系统能否发现。

## Writing Quality Eval

建立固定 Scene Set。

同一任务测试：

```text
不同 Prompt
不同 Operator
不同模型
不同 Quality Profile
不同 Context Strategy
```

保留所有 Candidate 与人类盲选结果。

## Long-form Regression

持续执行：

```text
连续多章写作
长篇导入
State 更新
中途修改
重新规划
断点恢复
模型失败
Retry
```

---

# 二十二、第一批质量基准

至少建立这些基准任务：

```text
对白真人感
人物OOC
心理过度解释
场景没有状态变化
剧情作者便利
廉价反转
世界规则推演
人物行为模拟
伏笔植入
伏笔兑现
悬念
爽点
情绪戏
关系升级
复杂反派
多人物声纹
```

每个任务包含：

```text
Input
Context
Hard Constraints
Good Anchor
Bad Anchor
Rubric
Pairwise Questions
Expected Failure Modes
```

---

# 二十三、开源项目借鉴策略

重点研究：

- AI-Novel-Writing-Assistant：整本生产、Agent、世界观、RAG、写法引擎、Prompt 管理和桌面工作台方向。
- NovelForge：Schema-first 卡片、字段级 AI 生成、Prompt Workshop、上下文、知识图谱和代码式 Workflow。
- creative-writing-skills / howells/fiction：story architecture、character simulation、reader simulation、critique、continuity、craft。
- NousResearch/autonovel：质量循环、reader panel、rewrite、pairwise comparison。
- AuthorAgent：角色 Critic、反 AI 味、Judge → Reflect → Revise。
- graphify-novel：Story Bible + Knowledge Graph。
- EQ-Bench：Creative Writing / Longform Writing 评估方法。

代码许可证必须提前隔离。

默认策略：

```text
研究产品机制
研究 Schema
研究工作流
研究 Prompt 组织
研究 Evaluator 思路

↓

Clean-room Reimplementation
```

---

# 二十四、明确禁止的开发路线

禁止先做：

```text
万能聊天框
Prompt 商店
多 Agent 炫技 Canvas
插件市场
复杂云架构
几十个无验证 Prompt
大量漂亮但无真实数据的 Dashboard
```

禁止把所有能力塞进一个超级 Prompt。

禁止依靠上下文窗口替代 Story State。

禁止一个 Judge 决定所有小说质量。

禁止把一次 LLM 生成直接写入 Canon。

禁止用户修改正文后 Narrative State 不重新校准。

禁止先把后端做半年再设计工作台。

禁止等“功能全部稳定”以后才处理审美。

---

# 二十五、当前最优开发顺序

优先级固定为：

```text
1. Product Shell + Manuscript
2. Model Runtime
3. Narrative Object
4. Prompt Compiler
5. First Novel Loop
6. Quality Engine
7. Narrative State
8. Notion Primitive Compiler
9. Long-form Intelligence
10. Taste Learning
11. Professional Delivery
```

依赖逻辑：

**Prompt Runtime 很早进入。**

**Quality Engine 紧随正文生成。**

**复杂 Prompt 库在 Quality Engine 之后大规模扩张。**

因为没有评价能力，就无法判断 Prompt 是真提升还是只让结果看起来变化很大。

---

# 二十六、项目真正的核心壁垒

长期来看，本项目最重要的资产会逐渐变成五层：

```text
Narrative State
故事事实与状态

Narrative Primitive Library
叙事知识与可组合机制

Prompt Genome
如何让模型稳定执行创作动作

Quality / Taste Engine
如何判断什么更好

Preference Data
这个作者、这本书真正喜欢什么
```

最终形成闭环：

```text
Knowledge
↓
Prompt
↓
Generation
↓
Evaluation
↓
Human Choice
↓
Taste Learning
↓
Better Prompt
```

到这一阶段，产品真正拥有的已经不只是“AI 写小说能力”。

它开始拥有自己的：

**Narrative Intelligence。**

---

# 二十七、第一开发节点的明确目标

开工以后第一节点不再继续讨论宏观架构。

直接建立仓库并实现：

```text
Desktop Shell
+
Project Library
+
Novel Workspace
+
SQLite Project
+
Model Adapter
+
Narrative Object Schema
+
Prompt Registry / Compiler
+
Scene Planner
+
Chapter Candidate Generator
+
Basic Evaluator
+
Accept / Reject / Commit
+
Narrative State Update
```

然后用一部真实小说完成：

```text
开书
→ 规划
→ 写第一章
→ 审稿
→ Commit
→ 写第二章
```

只要这条链真正跑起来，我们就拥有了第一块可以持续长大的产品实体。

后续所有高级系统——知识图谱、Notion 原语库、Candidate Tournament、Human Texture、Taste Learning——全部沿这条真实生产链继续加厚。

这就是本项目的开发主线。
