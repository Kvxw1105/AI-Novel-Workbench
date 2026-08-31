# MVP Acceptance Dashboard

第一阶段终点定义：**从用户明确授权/公开可访问的小说来源出发，至少通过两个真实站点完成多章节采集，并稳定落入自有 Canonical Store；任何上游都可被替换。**

| Gate | 验收标准 | 当前状态 |
| --- | --- | --- |
| G1 Canonical Core | 本地两章混合格式 -> Raw/Schema/MD/TXT | PASS |
| G2 Immutable Raw | 相同内容重复导入不重写 SHA-256 Raw | PASS |
| G3 Upstream Contract | `spiritLHLS` 的 metadata + SQLite -> Canonical 多章节 | PASS（契约级） |
| G4 Completeness Guard | 缺章 / inaccessible / need_refetch 必须失败 | PASS |
| G5 Live Site E2E | 至少两个不同公开/授权真实站点，各完成 2 章最小 live 下载 | PASS |
| G6 Installed CLI | v0.2 Wheel 安装后完成本地 + Spirit-cache E2E，并能生成 live 验收报告 | PASS |

## 当前距离

按 6 个 Gate 计：**6/6 已通过，第一阶段 100%，MVP 可验收。**

G5 已由 GitHub Actions run [`33331368102`](https://github.com/Kvxw1105/AI-Novel-Workbench/actions/runs/33331368102) 在 2026-08-30 19:37:25 UTC 完成。运行分支 `novel-acquisition-live-acceptance`，head `8fb8bb276b83c34a3b9b3420fa1cd894813241dc`，workflow conclusion 为 `success`。

- `n17k/1318165`：2 章，report `PASS`，manifest `book-ffde4e3ce349`，`raw_fidelity=upstream-saved-html`；
- `quanben5/sidamingzhu`：2 章，report `PASS`，manifest `book-d4d506e0f66f`，`raw_fidelity=upstream-saved-html`；
- 两站均由 installed CLI 执行 Raw → Canonical → MD/TXT export，verifier 检查 Raw SHA-256、source ID、provenance、manifest 与导出文件后返回总体 `PASS`；
- artifact：`novel-acquisition-live-acceptance`，含完整 `live-verification-report.json` 与两个 manifest。

因此当前阶段为 **ACCEPT / 6 of 6**，距离第一阶段可验收终点还差 **0**。

## v0.2 最终离线验收证据

- `12/12` 自动测试 PASS；
- 最终 Wheel：`novel_acquisition_core-0.2.0-py3-none-any.whl`；
- Wheel SHA-256：`2e4c1764f4c5182ef80e543964639d02aeaf56f48f46be390e8a8cba3a9fb27d`；
- 干净虚拟环境安装后，本地来源 E2E PASS；
- 干净虚拟环境安装后，Spirit 两章缓存 E2E PASS；
- 分卷保真 PASS：安装态 `full.md` 包含 `## 第一卷` 与对应三级章节标题；
- `verify-live` 在缺少可选上游包时退出码为 `1` 并生成 FAIL JSON，证明失败不会被误报为验收通过。

因此当前仍是 **VERIFY / 5 of 6**，不能标记 ACCEPT。


## v0.2.1 验收准备增量

- `verify-live` 现在强制要求两个不同 `site key`，同站两本书不能通过 G5；
- live runner 增加最小采样模式，只下载前 N 个可访问章节，G5 默认 N=2；
- 完整 metadata 另存为 `book_info.full.raw.json`，采样后的 metadata 仅用于证明选定章节闭环；
- GitHub Actions 工作流已加入，具备联网仓库后一次 push / workflow_dispatch 即可执行最终 G5；
- 本轮离线自动测试：15/15 PASS。

因此 Gate 数仍为 **5/6（约 83%）**。工程准备度已经提高，但在两个不同真实站点产生 PASS 报告前，不能把这 17% 记为完成。


## v0.2.1 最终离线交付证据

- 自动测试：`15/15 PASS`；
- Wheel：`novel_acquisition_core-0.2.1-py3-none-any.whl`；
- Wheel SHA-256：`d92066f27ecbde15c14d1a46e53e5fcdf41e1bc9bcc5a5a60730c5909a102e27`；
- 干净虚拟环境安装 PASS；
- 安装态本地两章 `ingest -> inspect` PASS；
- 安装态两站 `verify-live` 在缺少上游包时按预期 `exit 1 + FAIL JSON`，没有误报成功；
- `.github/workflows/live-acceptance.yml` 可被 YAML 解析，并固定执行两个不同 site key 的最小两章 live 验收。

**当前最终状态仍为 VERIFY / 5 of 6。剩余 17% 不是待写代码，而是一次联网 G5 运行产生两个真实站点的 PASS 证据。**
