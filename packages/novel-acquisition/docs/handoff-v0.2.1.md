# Handoff v0.2.1

## 当前阶段
VERIFY — 5/6 MVP gates PASS.

## 本轮增量
- G5 从“两个不同 locator”收紧为“两个不同 site key”。
- `spirit_runner.py` 支持 `--max-chapters` 最小采样；G5 每站仅抓 2 个可访问章节。
- 采样时保留 `book_info.full.raw.json` 与 SHA-256 provenance。
- 新增 `.github/workflows/live-acceptance.yml`，默认站点为 `guidaye` 与 `hetushu`。
- 新增 sampling 单元测试；总计 15/15 PASS。

## 剩余唯一阻塞
需要一个可联网且能安装 `novel-downloader-spiritlhl` 的运行环境执行 GitHub Actions / `novel-acquire verify-live`，并取得两个不同站点均 PASS 的 JSON 报告。

## 验收终点
G5 PASS -> docs/acceptance.md 6/6 -> ProjectCase current_stage 从 VERIFY 切到 ACCEPT。
