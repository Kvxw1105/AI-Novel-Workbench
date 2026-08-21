"""真实子进程 + 真实 HTTP 的 Smoke Run（全程不 mock）。

这是「本地可用性与数据安全」交付的自动冒烟测试：用真实子进程启动
uvicorn（独占的临时 SQLite 数据库 + 空闲端口），再用真实 HTTP 客户端
（httpx2）走通完整链路：

  创建项目 → 蓝图解析/应用 → 批量生成 2 候选并接受第 1 → 应用叙事状态 →
  多章生成/接受（连续上下文注入）→ 重启恢复 → 导出备份包 → 导入为新项目并
  校验 Canon + 蓝图 + 已应用 state → 在新项目继续生成 → 反向确认原项目未被
  改动 → 垃圾字节导入被拒绝且零写入

使用默认 deterministic-local 适配器，不需要任何密钥。
"""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import httpx2

REPO_ROOT = Path(__file__).resolve().parents[3]  # 仓库根目录
API_SRC = REPO_ROOT / "apps" / "api" / "src"  # uvicorn --app-dir 的绝对路径

assert API_SRC.is_dir(), f"API source dir missing: {API_SRC}"

OUTLINE = """前提：雾城疑案，主角沈砚循着失踪者留下的线索追查真相。
- 角色：沈砚：主角：雾城调查员
- 规则：近未来科幻设定，科技服务于悬疑推进
第1章：开端
第二章：推进
第3章：高潮
"""


def _free_port() -> int:
    """绑定 127.0.0.1:0 取空闲端口后立即关闭（启动前极小概率被抢占，可接受）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _port_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        try:
            sock.connect(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _wait_port_free(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _port_listening(port):
            return
        time.sleep(0.25)
    raise AssertionError(f"port {port} still listening after {timeout}s")


def _stop_server(proc: subprocess.Popen) -> None:
    """终止 API 子进程；Windows 上进程树残留时用 taskkill /T /F 兜底。"""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
            proc.wait(timeout=10)


def _start_server(db_path: Path, port: int, tag: str, tmp_path: Path) -> subprocess.Popen:
    """以独立 DB + 空闲端口启动真实 uvicorn，日志写到 tmp_path 下的文件。"""
    env = dict(os.environ)
    env["NOVEL_WORKBENCH_DB"] = str(db_path)
    env["NOVEL_WORKBENCH_MODEL_PROVIDER"] = "deterministic-local"
    out_log = tmp_path / f"{tag}.out.log"
    err_log = tmp_path / f"{tag}.err.log"
    with out_log.open("wb") as out, err_log.open("wb") as err:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "novel_workbench.api:app",
                "--app-dir",
                str(API_SRC),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=out,
            stderr=err,
        )
    return proc


def _tail(path: Path, max_lines: int = 60) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return f"(no such log: {path})"
    lines = content.splitlines()
    if not lines:
        return "(empty log)"
    return "\n".join(lines[-max_lines:])


def _dump_logs(paths: list[Path]) -> str:
    chunks = []
    for path in paths:
        if path.exists():
            chunks.append(f"--- {path.name} (tail) ---\n{_tail(path)}")
    return "\n\n".join(chunks) if chunks else "(no logs written)"


def _wait_ready(
    client: httpx2.Client, logs: list[Path], timeout: float = 30.0
) -> dict:
    """轮询 GET /api/health 直到 200；超时则带子进程日志一起失败。"""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = client.get("/api/health", timeout=2.0)
            if response.status_code == 200:
                payload = response.json()
                if payload.get("status") == "ok":
                    return payload
        except Exception as error:  # noqa: BLE001 - 任何网络异常都视为“未就绪”
            last_error = error
        time.sleep(0.5)
    raise AssertionError(
        f"/api/health 未在 {timeout:.0f}s 内就绪（最后错误：{last_error!r}）。\n"
        f"{_dump_logs(logs)}"
    )


def _context(response: httpx2.Response) -> str:
    return (
        f"HTTP {response.status_code} {response.request.method} {response.request.url}\n"
        f"body: {response.text[:500]}"
    )


def test_smoke_run_real_backup_restore_roundtrip(tmp_path: Path) -> None:
    """真实子进程 + 真实 HTTP 的全链路 Smoke Run：创建→蓝图→多章→重启→导出→导入校验。"""
    db_dir = tmp_path / "smoke"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "workbench.db"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    server1 = _start_server(db_path, port, "server1", tmp_path)
    server2: subprocess.Popen | None = None
    all_logs = [
        tmp_path / "server1.out.log",
        tmp_path / "server1.err.log",
        tmp_path / "server2.out.log",
        tmp_path / "server2.err.log",
    ]

    canon_by_number: dict[int, str] = {}
    revision_by_number: dict[int, int] = {}
    p1 = ""
    state_word_count: int | None = None
    state_chapter_revision: int | None = None
    backup_bytes: bytes = b""

    try:
        # ---------------- 阶段一：server1 ----------------
        with httpx2.Client(base_url=base_url, timeout=10.0) as client:
            _wait_ready(client, logs=[tmp_path / "server1.err.log", tmp_path / "server1.out.log"])

            # a. 创建项目：201，第一章 number==1
            response = client.post(
                "/api/projects",
                json={"title": "烟雨测试", "premise": "雾城疑案", "genre": "科幻"},
            )
            assert response.status_code == 201, _context(response)
            project1 = response.json()
            p1 = project1["id"]
            assert project1["chapters"][0]["number"] == 1
            assert project1["chapters"][0]["revision"] == 0
            assert project1["chapters"][0]["canon_text"] == ""
            chapter_ids = {1: project1["chapters"][0]["id"]}

            # b. 蓝图：解析 Markdown 大纲 → 候选 → 应用（revision==1）
            response = client.post(
                f"/api/projects/{p1}/blueprint-candidates",
                json={"source_text": OUTLINE, "source_format": "markdown"},
            )
            assert response.status_code == 201, _context(response)
            blueprint_candidate = response.json()
            assert blueprint_candidate["status"] == "pending"
            assert [plan["number"] for plan in blueprint_candidate["chapter_plans"]] == [
                1,
                2,
                3,
            ]
            response = client.post(
                f"/api/blueprint-candidates/{blueprint_candidate['id']}/accept"
            )
            assert response.status_code == 200, _context(response)
            assert response.json()["blueprint"]["revision"] == 1

            # c. 第1章：批量生成 2 个候选（真实 batch 端点），接受第 1 个
            batch_response = client.post(
                f"/api/chapters/{chapter_ids[1]}/candidates/batch",
                json={"instruction": "推进主线", "count": 2},
            )
            assert batch_response.status_code == 200, _context(batch_response)
            batch = batch_response.json()
            assert batch["requested_count"] == 2
            assert batch["calls_made"] == 2
            assert len(batch["candidates"]) == 2
            first_candidate = batch["candidates"][0]
            assert first_candidate["status"] == "pending"
            # 尚未应用叙事状态：此时不应有【叙事状态】注入
            assert "【叙事状态】" not in first_candidate["content"]
            accept_1 = client.post(f"/api/candidates/{first_candidate['id']}/accept")
            assert accept_1.status_code == 200, _context(accept_1)
            accepted_1 = accept_1.json()
            assert accepted_1["chapter"]["revision"] == 1
            assert accepted_1["chapter"]["canon_text"] == first_candidate["content"]
            canon_by_number[1] = accepted_1["chapter"]["canon_text"]
            revision_by_number[1] = accepted_1["chapter"]["revision"]
            state_chapter_revision = accepted_1["state_snapshot"]["chapter_revision"]
            state_word_count = accepted_1["state_snapshot"]["state"]["word_count"]

            # c2. 应用叙事状态：生成 state 候选 → 接受 → applied_states 建立
            state_candidate = client.post(
                f"/api/chapters/{chapter_ids[1]}/state-candidates"
            )
            assert state_candidate.status_code == 201, _context(state_candidate)
            applied_response = client.post(
                f"/api/state-candidates/{state_candidate.json()['id']}/accept"
            )
            assert applied_response.status_code == 200, _context(applied_response)
            applied_body = applied_response.json()
            assert applied_body["applied_state"]["version"] == 1
            applied_state_id = applied_body["applied_state"]["id"]
            applied_state_json = applied_body["applied_state"]["state"]

            # d. 第2、3章：创建章节、批量生成并接受第 1 个；生成必须读取
            #    连续上下文（已应用的【叙事状态】+ 正确【前章摘要】）
            for number in (2, 3):
                created = client.post(f"/api/projects/{p1}/chapters")
                assert created.status_code == 201, _context(created)
                chapter = created.json()
                assert chapter["number"] == number
                chapter_ids[number] = chapter["id"]
                batch_response = client.post(
                    f"/api/chapters/{chapter_ids[number]}/candidates/batch",
                    json={"instruction": "推进主线", "count": 2},
                )
                assert batch_response.status_code == 200, _context(batch_response)
                next_batch = batch_response.json()
                next_first = next_batch["candidates"][0]
                # 连续上下文注入：已应用叙事状态 + 正确的前一章摘要
                assert f"【叙事状态】v1" in next_first["content"], next_first["content"]
                assert f"【前章摘要】第{number - 1}章" in next_first["content"], (
                    next_first["content"]
                )
                accept = client.post(f"/api/candidates/{next_first['id']}/accept")
                assert accept.status_code == 200, _context(accept)
                accepted = accept.json()
                assert accepted["chapter"]["revision"] == 1
                assert accepted["chapter"]["canon_text"] == next_first["content"]
                canon_by_number[number] = accepted["chapter"]["canon_text"]
                revision_by_number[number] = accepted["chapter"]["revision"]
                state_chapter_revision = accepted["state_snapshot"]["chapter_revision"]
                state_word_count = accepted["state_snapshot"]["state"]["word_count"]

        # d. 重启恢复：终止 server1，等待端口释放，用同一 DB 再起 server2
        _stop_server(server1)
        _wait_port_free(port)
        server2 = _start_server(db_path, port, "server2", tmp_path)

        with httpx2.Client(base_url=base_url, timeout=10.0) as client:
            _wait_ready(client, logs=[tmp_path / "server2.err.log", tmp_path / "server2.out.log"])

            # 每章 canon 与 revision 与重启前一致
            reloaded = client.get(f"/api/projects/{p1}")
            assert reloaded.status_code == 200, _context(reloaded)
            reloaded_project = reloaded.json()
            assert len(reloaded_project["chapters"]) == 3
            for chapter in reloaded_project["chapters"]:
                assert chapter["canon_text"] == canon_by_number[chapter["number"]]
                assert chapter["revision"] == revision_by_number[chapter["number"]]

            # 叙事状态快照与最新接受一致
            state = client.get(f"/api/projects/{p1}/state")
            assert state.status_code == 200, _context(state)
            state_body = state.json()
            assert state_body["chapter_revision"] == state_chapter_revision
            assert state_body["state"]["word_count"] == state_word_count

            # 蓝图 revision 仍为 1
            blueprint = client.get(f"/api/projects/{p1}/blueprint")
            assert blueprint.status_code == 200, _context(blueprint)
            assert blueprint.json()["revision"] == 1

            # 已应用叙事状态在重启后仍在（id 不变）
            reloaded_applied = client.get(f"/api/projects/{p1}/applied-state")
            assert reloaded_applied.status_code == 200, _context(reloaded_applied)
            assert reloaded_applied.json()["id"] == applied_state_id
            assert reloaded_applied.json()["version"] == 1

            # e. 导出：zip 备份包，含 manifest.json 与 project.json，
            #    且 payload 携带已应用叙事状态（含版本与指纹）
            export = client.get(f"/api/backup/projects/{p1}/export")
            assert export.status_code == 200, _context(export)
            content_type = export.headers.get("content-type", "")
            assert content_type.split(";")[0].strip() == "application/zip", content_type
            backup_bytes = export.content
            assert len(backup_bytes) > 0
            with zipfile.ZipFile(io.BytesIO(backup_bytes)) as archive:
                names = archive.namelist()
                assert any(name.endswith("manifest.json") for name in names), names
                assert any(name.endswith("project.json") for name in names), names
            exported_payload = json.loads(
                zipfile.ZipFile(io.BytesIO(backup_bytes)).read("project.json")
            )
            assert exported_payload.get("applied_state") is not None
            assert exported_payload["applied_state"]["version"] == 1
            assert exported_payload["applied_state"]["canon_fingerprint"][0] == [
                1,
                1,
            ]

            # f. 导入为新项目：201，新项目 p2 != p1，逐章 Canon / 蓝图 / 状态一致
            before = client.get("/api/projects")
            assert before.status_code == 200, _context(before)
            project_count_before = len(before.json())

            imported = client.post(
                "/api/backup/import",
                files={"file": ("backup.zip", backup_bytes, "application/zip")},
            )
            assert imported.status_code == 201, _context(imported)
            imported_body = imported.json()
            # 兼容两种响应形态：{"project": {...}} 或项目 dict 直接返回
            p2 = imported_body.get("project", {}).get("id") or imported_body.get("id")
            assert p2 is not None, f"import response missing project id: {imported_body}"
            assert p2 != p1

            imported_project = client.get(f"/api/projects/{p2}")
            assert imported_project.status_code == 200, _context(imported_project)
            p2_body = imported_project.json()
            assert len(p2_body["chapters"]) == 3
            for chapter in p2_body["chapters"]:
                assert chapter["canon_text"] == canon_by_number[chapter["number"]]
                assert chapter["revision"] == revision_by_number[chapter["number"]]

            imported_blueprint = client.get(f"/api/projects/{p2}/blueprint")
            assert imported_blueprint.status_code == 200, _context(imported_blueprint)
            assert imported_blueprint.json()["revision"] == 1

            imported_state = client.get(f"/api/projects/{p2}/state")
            assert imported_state.status_code == 200, _context(imported_state)
            assert imported_state.json()["state"]["word_count"] == state_word_count

            # f2. 已应用叙事状态随导入迁移（指纹重映射到新章节 id 后仍新鲜）
            imported_applied = client.get(f"/api/projects/{p2}/applied-state")
            assert imported_applied.status_code == 200, _context(imported_applied)
            imported_applied_body = imported_applied.json()
            assert imported_applied_body["version"] == 1
            assert imported_applied_body["state"] == applied_state_json

            # f3. 导入后能继续生成：新项目第 2 章批量生成，且因为指纹已重映射，
            #     连续上下文依然生效（叙事状态新鲜 + 正确的上一章摘要）
            p2_chapter2 = next(
                chapter
                for chapter in p2_body["chapters"]
                if chapter["number"] == 2
            )
            continued = client.post(
                f"/api/chapters/{p2_chapter2['id']}/candidates/batch",
                json={"instruction": "推进主线", "count": 2},
            )
            assert continued.status_code == 200, _context(continued)
            continued_content = continued.json()["candidates"][0]["content"]
            assert "【叙事状态】v1" in continued_content, continued_content
            assert "【前章摘要】第1章" in continued_content, continued_content

            # g. 反向确认：导入未触碰原项目
            original = client.get(f"/api/projects/{p1}")
            assert original.status_code == 200, _context(original)
            original_body = original.json()
            assert len(original_body["chapters"]) == 3
            for chapter in original_body["chapters"]:
                assert chapter["canon_text"] == canon_by_number[chapter["number"]]
                assert chapter["revision"] == revision_by_number[chapter["number"]]

            # h. 真实负例：垃圾字节导入 → 4xx，项目数量不变（零写入）
            garbage = client.post(
                "/api/backup/import",
                files={
                    "file": (
                        "garbage.bin",
                        b"this is definitely not a zip archive",
                        "application/octet-stream",
                    )
                },
            )
            assert garbage.status_code >= 400, garbage.status_code
            after = client.get("/api/projects")
            assert after.status_code == 200, _context(after)
            assert len(after.json()) == project_count_before + 1  # 只有导入的新项目

    except AssertionError as error:
        # 断言失败时把子进程日志一并带出，便于定位（保留原始断言作为 cause）
        raise AssertionError(f"{error}\n\n--- 子进程日志 ---\n{_dump_logs(all_logs)}") from error
    finally:
        if server2 is not None:
            _stop_server(server2)
        _stop_server(server1)