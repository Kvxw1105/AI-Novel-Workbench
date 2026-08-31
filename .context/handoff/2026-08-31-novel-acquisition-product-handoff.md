# Novel Acquisition 书名获取产品 Codex 交接包

- 生成时间：2026-08-31（Asia/Shanghai）
- Codex 项目：`Kvxw1105/AI-Novel-Workbench` 中的 Novel Acquisition Core 验收与产品编排工作
- 本地仓库：`C:\Users\kvxkf\Documents\Codex\2026-08-31\local-agent-final-acceptance-md-v0\work\AI-Novel-Workbench`
- 来源会话：`01a0541b-c435-70e1-9005-7bade2102e20`
- 当前分支：`novel-acquisition-live-acceptance`
- 状态：已完成当前 v0.4 验收；用户更深层的“输入书名后得到可直接使用的全书”结果仍未满足

## 一、用户明确要求

以下是用户明确表达过的目标与约束，不是上一任 Agent 的推断：

1. 项目的用途是获取小说，不只是整理用户已经准备好的全文。
2. 用户通常只知道书名，不知道具体网址；希望系统自行搜索来源。
3. 用户最终期望的产品体验是：

   ```text
   输入一本书的名字
   -> 搜出多个真实候选
   -> 根据书名、作者、来源选择正确版本
   -> 获取这本书
   -> 输出可以直接使用的资源文件
   -> 告诉用户保存在哪里
   ```

4. 自动选择采用 C 方案：高置信度、唯一匹配时自动继续；同名书、作者不明或来源冲突时让用户选择。
5. Discovery 只负责发现书和来源；不能因为 `rights_status=unknown` 就隐藏或拒绝搜索结果。来源不可用、访问失败、导出失败应在后续阶段按真实原因反馈。
6. 底层要优先复用最新 Novel Acquisition Core 和 `spiritLHLS/novel-downloader`：不要另写站点搜索器、章节下载器、登录/重试栈或 EPUB/HTML exporter。
7. 已有 UI、候选选择、自动匹配、下载进度、文件保存、错误提示等产品能力应保留；重复底层能力应 WRAP/REPLACE，而不是推倒重来。
8. 不修改 main；优先使用 `novel-acquisition-live-acceptance` 分支和 PR #11。
9. 用户最新的直接诉求是：“把这个全书给我”。截至交接时，全书没有交付；现有输出是两章真实验收样本。
10. 用户要求接手 Agent 先理解和核验，再独立判断，再行动；不得机械延续上一任 Agent 的方案或重复已完成工作。

## 二、用户真正想解决的问题

从用户的连续反馈可以确认：用户不满意“先自己找到网址或准备全文，再让工具整理”的工作流。他要的是一个以书名为入口、能替他完成来源发现、版本辨认、获取、导出和路径交付的实际产品。

用户不是只要一个爬虫库、CLI 子命令或验收报告；他关心的可观察结果是：说出一本书的名字后，拿到能直接打开或继续使用的小说资源文件，并知道文件在哪里。

## 三、长期目标

长期目标应保持在结果层，而不是锁死为当前 v0.4 的实现方式：

- 给用户一个低门槛的“按书名获取小说资源”入口；
- 正确处理同名作品、作者、版本和多个来源；
- 对获取进度、来源失败、访问状态、部分完成和导出结果给出可理解反馈；
- 输出适合人直接使用的 TXT/EPUB/HTML，以及适合 AI/知识库处理的 Canonical/Raw/manifest 资产；
- 让用户无需理解 `site key`、`book_id`、`spirit://` 或仓库内部结构。

具体产品形态、整合位置和长期架构仍应由接手 Agent结合仓库现状重新判断。

## 四、仓库中已经证实的事实

### 4.1 Git / PR 状态

- 远端：`https://github.com/Kvxw1105/AI-Novel-Workbench.git`
- 分支：`novel-acquisition-live-acceptance`
- 交接前已验证代码/报告 head：`ace981e5c0894ecded9a043fb7b8c9beb0975f9a`
- PR #11：`CI: Novel acquisition live acceptance`
- PR 状态：Draft、Open、merge state `CLEAN`
- base：`main`
- main 没有被本轮工作修改或合并。

### 4.2 已接受的底层基线

- 原 v0.2.2 第一阶段验收已经是 `6/6`，剩余 0。
- v0.3 扩展验收已经是 `7/7 PASS`，剩余 0。
- v0.3 Discovery 是对 Spirit `novel_downloader.plugins.search.search()` 的薄包装，不是自研多站搜索器。
- v0.2.2 的 Canonical Model、不可变 Raw Archive、provenance、完整性门禁和 Spirit acquisition adapter 被保留。

### 4.3 当前 v0.4 产品实现

当前实现位于 overlay：

`acceptance/novel-acquisition-v0.4-product-delta/`

它新增了：

- 候选 ID、书名/作者/来源匹配和歧义处理；
- `BookNameAcquisitionService` 书名获取编排；
- `novel-acquire get` CLI；
- 获取阶段和导出阶段的错误区分；
- Canonical 保存路径与 Spirit 资源路径返回；
- Spirit 原生 TXT/EPUB/HTML exporter 的路径保留；
- HTML exporter 目录型结果支持；
- 显式候选重新搜索时按候选 site 限定，避免全站结果截断后误报“不在候选中”。

当前应用层 `apps/api` 与 `apps/desktop` 并没有集成这套书名获取流程。当前已验收产品入口是组装后的 Core CLI，而不是正式桌面 UI。

### 4.4 KEEP / WRAP / REPLACE / DELETE 审计事实

- KEEP：Canonical、Raw、完整性门禁、v0.3 Discovery contract、现有应用代码。
- WRAP：Spirit Search、站点 client acquisition、TXT/EPUB/HTML `export_book()`。
- REPLACE：审计时未发现另一套本地站点搜索器、章节下载器或 EPUB exporter。
- DELETE：无。

详细审计：`acceptance/CODEX_BOOKNAME_ACQUISITION_AUDIT.md`。

## 五、已经完成并真实验证的工作

### 5.1 自动化测试

在全新的 v0.4 组装目录、未安装可选 Spirit 依赖的虚拟环境中：

- `41/41` 测试通过；
- 0 failures；
- 运行时间 4.238 秒；
- 退出码 0。

覆盖候选解析、歧义、显式候选、`rights_status=unknown`、编排、失败阶段、CLI、Spirit exporter 委托、HTML 目录以及原 v0.2.2/v0.3 回归。

### 5.2 《刀剑神皇》真实 E2E

实际查询：`刀剑神皇`

实际选择：

- title：`刀剑神皇`
- author：`乱世狂刀`
- site：`quanben5`
- book ID：`daojianshenhuang`
- locator：`spirit://quanben5/daojianshenhuang`

实际执行的是两章有界验收，不是整本下载：

- 真实多站 Discovery 成功；
- 候选选择成功；
- 两章 acquisition 成功；
- 两个 Raw HTML 保存且 SHA-256 与 manifest 一致；
- Canonical `full.md`、`full.txt` 成功；
- Spirit TXT 成功；
- Spirit EPUB 成功；
- Spirit HTML 目录成功，包含 `index.html`、两章 HTML、CSS、JS 和封面。

### 5.3 GitHub Actions 最终证据

最终 branch-head 运行：

- run：`33380126500`
- head：`ace981e5c0894ecded9a043fb7b8c9beb0975f9a`
- conclusion：`success`
- job：`99450371367`
- artifact：`9753425549`
- artifact name：`novel-acquisition-v0.4-bookname-evidence`
- digest：`sha256:c4e153dfb7f27a2e0891701b18413ddf91f22d736ae9f91514772cc2a7914c85`

下载 artifact 后又做了离线核验：结果 JSON 为 completed，manifest 是 2 章，Raw 文件存在且重算哈希与 manifest 一致，Canonical 与三种 Spirit 资源均存在。

GitHub Actions 只有一条非阻塞 annotation：Actions 使用的 Node.js 20 被平台提示弃用并强制到 Node.js 24；运行仍成功。

## 六、关键决策及其性质

### 用户明确批准的决策

- 自动选择采用 C 方案：唯一高置信度匹配自动继续，歧义时选择。
- 底层对齐最新 Core/Spirit，不自研重复搜索/下载/exporter。
- `rights_status=unknown` 不阻止 Discovery。
- 不修改 main，继续使用验收分支与 PR #11。

### 仓库已有决策

- Discovery / Resolve / Acquire / Ingest 是分开的操作。
- 上游可替换，Canonical/Raw/provenance 由项目持有。
- 不绕过付费墙、DRM、CAPTCHA 或访问控制。
- 人类资源输出和 Canonical AI 资产是两个不同契约，可以同时生成。

### 上一任 Agent 的实现选择，不应视为永久事实

- 使用 v0.4 overlay 而不是直接把代码整合进一个正式 Core 发布包。
- 以 CLI `novel-acquire get` 作为第一版产品入口。
- 候选 resolver 的具体打分、ID 形式和自动选择阈值。
- 资源输出目录结构和结果 dataclass。
- 用 `quanben5:daojianshenhuang` 作为《刀剑神皇》的两章实测候选。

接手 Agent 可以质疑这些选择，但必须先理解测试、验收合同和已验证行为，避免无理由重写。

## 七、上一任 Agent 的推断与待验证假设

以下不是已证实事实：

1. 用户可能真正想要的是“像消费级下载工具一样，报书名就拿到整本”，而不是开发者 CLI。需要继续验证他对桌面 UI、Agent 自动操作或命令行的真实偏好。
2. 用户可能把“项目通过验收”和“已经能稳定交付任意一本整书”视为同一件事；当前证据只证明两个公开/授权来源的底层验收，以及《刀剑神皇》的两章产品流，不证明任意现代网文全书稳定可得。
3. 用户对来源的首要偏好可能是“能拿到书”，而不是来源治理；但具体允许的访问方式、账号、授权和失败边界仍需接手 Agent按当前规则独立判断。
4. 当前 overlay/CLI 可能只是验收形态，不一定是长期最佳产品结构。
5. 用户可能希望输入书名后完全不出现候选技术细节，只在真正歧义时看到书名、作者、封面和来源品牌。

## 八、已知问题和风险

1. **全书未交付、未验证。** 当前《刀剑神皇》文件是两章验收样本。`max_chapters=0` 表示完整可访问章节计划，但没有对这本书执行或证明整书成功。
2. **站点能力会漂移。** 搜索、目录、章节和 exporter 都依赖 Spirit 及目标站点的实时状态；历史成功不保证未来每次成功。
3. **当前是 overlay。** v0.4 代码在 `acceptance/novel-acquisition-v0.4-product-delta`，依赖工作流将 v0.2.2 zip、v0.3 delta、v0.4 delta 依次覆盖组装。是否应发布为正式 Core 版本尚未决定。
4. **没有正式 UI 集成。** `apps/api` / `apps/desktop` 没有书名搜索、候选选择、下载进度或文件打开入口。
5. **Windows 控制台编码。** 本地 PowerShell 通过管道保存中文 CLI JSON 时曾出现替换字符；设置 `PYTHONUTF8=1` 与 `PYTHONIOENCODING=utf-8` 后正常。Linux Actions 无此问题。是否应在产品层主动保证 UTF-8 仍可评估。
6. **HTML 是目录资源。** Spirit 原生 HTML exporter 返回目录而不是单一 `.html` 文件；入口是目录内 `index.html`。
7. **结果中的绝对路径不可移植。** Actions 结果 JSON 记录的是 runner 当时的绝对路径；下载 artifact 后需要按 artifact 目录重新定位。
8. **PR 尚未合并。** PR #11 仍是 Draft/Open；main 未修改。不要把分支状态说成已发布。
9. **现代版权作品整书获取边界。** 用户明确要全书，但上一任 Agent没有执行全书获取。接手 Agent需要在当前政策、访问授权、来源条件和用户真正目标之间重新判断可行路径，不能把两章验收冒充整书。

## 九、重要文件与路径

### 必须优先阅读

1. `acceptance/CODEX_BOOKNAME_ACQUISITION_INTEGRATION.md`
2. `acceptance/BOOKNAME_ACQUISITION_PRODUCT_ACCEPTANCE.md`
3. `acceptance/CODEX_BOOKNAME_ACQUISITION_AUDIT.md`
4. `acceptance/V0.3_FINAL_ACCEPTANCE.md`
5. `acceptance/novel-acquisition-v0.3-delta/AGENTS.md`
6. `.github/workflows/novel-acquisition-live-acceptance.yml`

### v0.4 代码

- `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/resolution.py`
- `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/orchestration.py`
- `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/cli.py`
- `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/adapters/spirit.py`
- `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/adapters/spirit_runner.py`

### v0.4 测试

- `acceptance/novel-acquisition-v0.4-product-delta/tests/test_resolution.py`
- `acceptance/novel-acquisition-v0.4-product-delta/tests/test_bookname_orchestration.py`
- `acceptance/novel-acquisition-v0.4-product-delta/tests/test_get_cli.py`
- `acceptance/novel-acquisition-v0.4-product-delta/tests/test_spirit_exports.py`

### 用户可见输出

`C:\Users\kvxkf\Documents\Codex\2026-08-31\local-agent-final-acceptance-md-v0\outputs\刀剑神皇-书名获取验收`

其中包括两章 TXT、EPUB、HTML、Canonical manifest、结果 JSON 和离线核验 JSON。

## 十、不可破坏的约束

1. 不要修改或重置 main；不要擅自合并 PR #11。
2. 不要丢失或覆盖用户工作、已提交验收证据、Raw/Canonical 资产或输出文件。
3. 不要降低完整性、Raw 哈希、provenance 或缺章门禁来制造“成功”。
4. 不要另写 Spirit 已经提供的多站搜索、站点 parser、章节下载、HTTP retry、登录/Cookie、断点续传或 TXT/EPUB/HTML exporter，除非先以实际证据证明现有能力确实不满足，并记录复用评估。
5. 不要因为 `rights_status=unknown` 就抑制 Discovery；访问问题只在实际 Acquire/Export 阶段反馈。
6. 不要把两章样本、CLI 通过或 Actions 绿灯冒充“已经交付整本小说”或“已发布到 main”。
7. 重要结论必须区分本地测试、真实来源 E2E、已提交、已推送、CI 通过和发布/合并状态。
8. 保留用户能够重新选择候选、看到失败阶段和找到保存位置的产品语义；具体实现可以重评。

## 十一、未完成事项

- 用户最新要求的《刀剑神皇》全书尚未交付。
- 尚未证明 `max_chapters=0` 对该书可以完成整个可访问章节计划和全部 exporter。
- 尚未决定 v0.4 是否应从 acceptance overlay 变为正式发布的 Core 包。
- 尚未把书名获取流程接入 `apps/api` 或 `apps/desktop`。
- PR #11 尚未合并；是否合并、如何拆分或是否继续作为验收载体由用户/接手 Agent重新判断。
- Windows UTF-8 用户体验是否需要产品级修复尚未决定。

## 十二、可能的下一步（不是既定路线）

接手 Agent可以重新评估：

- 用户此刻最优先的是拿到某一本全书、获得一个可重复使用的桌面入口，还是把当前分支正式产品化；
- 哪些来源和访问方式能满足用户期望，哪些需要账号、授权、Cookie 或来源替换；
- 是否继续用当前 CLI/overlay，还是将已验证能力整合到更合适的产品边界；
- 如何在不重复造底层轮子的前提下，提供更接近“只说书名就拿到结果”的交互；
- 对全书、部分章节、不可访问章节和导出失败，产品应如何准确表达结果。

不要在未核验仓库、实时来源和用户当前优先级前，直接选择其中任一路线。

## 十三、新 Agent 接管指令

先完整阅读本交接包和“必须优先阅读”的文件，再核验实际 Git 根、当前分支、未提交修改、PR #11、最新 Actions、v0.4 组装方式和现有输出。把用户原始目标与当前产品形态对照起来，主动推测更深层需求，但把推测明确标为待验证假设。

**先理解和核验，再独立判断，再行动。**

不要机械延续上一任 Agent 的具体实现思路；可以质疑 overlay、CLI、候选规则或产品边界。也不要重复已经有强证据完成的 41 项回归、v0.3 7/7 或 v0.4 两章 E2E，除非代码、依赖、站点或目标发生变化，需要新的验证。

接管后的第一份汇报应明确区分：用户明确要求、仓库已证实事实、你的新推断、仍需验证的假设，以及你决定采取的下一步和理由。

