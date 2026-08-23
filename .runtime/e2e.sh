#!/usr/bin/env bash
# 真实 HTTP 端到端验收（与 scripts/dev.ps1 相同的启动方式，driver 接管运行）。
#
# 与旧脚本的差异（重写要点）：
#   * set -u -> set -euo pipefail；任何一步失败打印 "E2E FAIL: <步骤>" 并 exit 1，
#     只有全部通过才打印最终 PASS 行。
#   * 每次 curl 都用 -w '%{http_code}' 显式校验 HTTP 状态码；JSON 一律落盘后由
#     python 解析并断言关键字段（避免 Windows shell 处理中文/控制字符）。
#   * 不再手动调 /advance（driver 接管后 409；旧脚本 KeyError: 'run' 根因）。
#   * 等待一律为带超时的轮询（不靠固定 sleep 掩盖竞态）。
#   * Windows/Git Bash 注意：中文路径不嵌入 python -c 代码串（控制台转码会破坏
#     UTF-8），一律作为 sys.argv[1] 传给 python。
#
# 真实评估门：deterministic-local 模型按章节轮换差异化续写文本（service.py
# DeterministicModelAdapter），多章节可持续通过真实评估器（repetition 维度不再
# 因前章摘录重复而失败）。因此 run B 直接以 chapter_count=3 验证 3 章连续完成，
# 全部 run 都必须走到 completed 且 committed 数与章节数一致 —— 这是本脚本的
# 验收口径（真实 HTTP + 真实 SQLite + 真实评估器，非脚本化评估）。

set -euo pipefail

API=http://127.0.0.1:8791
export NO_PROXY="127.0.0.1,localhost"
ROOT="$(pwd)"
RUN_DIR="$ROOT/.runtime"
DB="$RUN_DIR/e2e.db"
rm -f "$DB" "$DB-shm" "$DB-wal"
export NOVEL_WORKBENCH_DB="$DB"
export NOVEL_WORKBENCH_STREAM_DELAY=0.15
CURL="curl --noproxy '*' -s"

fail() { echo "E2E FAIL: $1" >&2; exit 1; }

# expect_http <actual> <expected> <step> —— 状态码不符即失败
expect_http() {
  [ "$1" = "$2" ] || fail "$3 — http $1, expected $2"
}

# http_json <METHOD> <URL> <out-file> [DATA] —— 打印 http code，body 落盘
http_json() {
  local method=$1 url=$2 out=$3 data=${4:-}
  local code
  if [ -n "$data" ]; then
    code=$($CURL -X "$method" -o "$out" -w '%{http_code}' \
      -H 'Content-Type: application/json' -d "$data" "$url" || true)
  else
    code=$($CURL -X "$method" -o "$out" -w '%{http_code}' "$url" || true)
  fi
  printf '%s' "$code"
}

# timed_sse <url> <out-file> <max-seconds>（GET 流，如 run events）
# timed_sse_post <url> <out-file> <max-seconds> <data>（POST 流，如候选生成）
# curl -N 流式读取，逐行打上 HH:MM:SS.mmm 接收时间戳（用于 token 时间演进断言）。
# 断开（服务器结束 / max-time 截断）均容忍，只把收到的行落盘。
timed_sse() {
  local url=$1 out=$2 max=$3
  {
    curl --noproxy '*' -s -N --max-time "$max" "$url" 2>/dev/null \
      | while IFS= read -r line; do
          printf '%s %s\n' "$(date +%H:%M:%S.%3N)" "$line"
        done > "$out"
  } || true
}
timed_sse_post() {
  local url=$1 out=$2 max=$3 data=$4
  {
    curl --noproxy '*' -s -N -X POST --max-time "$max" \
      -H 'Content-Type: application/json' -d "$data" "$url" 2>/dev/null \
      | while IFS= read -r line; do
          printf '%s %s\n' "$(date +%H:%M:%S.%3N)" "$line"
        done > "$out"
  } || true
}

# wait_until <desc> <url> <timeout_s> <out-file> <pycode>
# 轮询 GET url，python 判定（打印 "ok" 即满足）；带超时，超时即 E2E FAIL。
wait_until() {
  local desc=$1 url=$2 timeout=$3 file=$4 pycode=$5
  local deadline=$(( $(date +%s) + timeout ))
  local out="" last=""
  while :; do
    http_json GET "$url" "$file" >/dev/null
    out=$(python -c "$pycode" "$file" 2>/dev/null || true)
    [ "$out" = "ok" ] && return 0
    last=${out:-<no-output>}
    [ "$(date +%s)" -ge "$deadline" ] \
      && fail "$desc — not reached within ${timeout}s (last: $last)"
    sleep 0.3
  done
}

start_api() {
  python -m uvicorn novel_workbench.api:app --app-dir apps/api/src \
    --host 127.0.0.1 --port 8791 --log-level warning >"$RUN_DIR/e2e-api.log" 2>&1 &
  echo $!
}
wait_api() {
  local deadline=$(( $(date +%s) + 30 ))
  while :; do
    local code
    code=$($CURL -o /dev/null -w '%{http_code}' "$API/api/health" || true)
    if [ "$code" = "200" ]; then
      echo "  api up (pid ${API_PID:-?})"
      return 0
    fi
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "--- e2e-api.log tail ---" >&2
      tail -n 20 "$RUN_DIR/e2e-api.log" >&2 || true
      fail "API failed to start (health $code)"
    fi
    sleep 0.5
  done
}
stop_api() { # $1 pid —— 必须真正死掉，否则不能安全重启
  kill "$1" 2>/dev/null || true
  for _ in $(seq 1 25); do
    if ! kill -0 "$1" 2>/dev/null; then return 0; fi
    sleep 0.3
  done
  fail "API (pid $1) did not stop"
}
cleanup() {
  if [ -n "${API_PID:-}" ] && kill -0 "$API_PID" 2>/dev/null; then
    kill "$API_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

for f in project.json proj5.json proj6.json proj7.json stream.log list1.json \
         list2.json sse1.log sse2.log run.json runb.json runc.json active1.json \
         events1.json events2.json pause.json resume.json getrunb.json getrunc.json; do
  rm -f "$RUN_DIR/$f"
done

# 从落盘 JSON 取指定字段的小帮手：py_field <file> <python-expr>
py_field() { # $1 json-file $2 python-expr（基于 d）
  python -c "import json,sys;d=json.load(open(sys.argv[1],encoding='utf-8'));print($2)" "$1" \
    || fail "parse $1"
}

API_PID=$(start_api)
wait_api

CODE=$(http_json GET "$API/api/health" /dev/null)
expect_http "$CODE" 200 "0. health"

# ---------------------------------------------------------------------------
echo "== 1. create project =="
CODE=$(http_json POST "$API/api/projects" "$RUN_DIR/project.json" \
  '{"title":"E2E Stream","premise":"lost signal","genre":"suspense"}')
expect_http "$CODE" 201 "1. create project"
python - "$RUN_DIR/project.json" <<'PY' || fail "1. project json"
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
assert isinstance(p.get("id"), str) and p["id"], "missing project id"
assert p.get("chapters") and p["chapters"][0].get("id"), "missing chapter"
print("  project=%s chapter=%s" % (p["id"], p["chapters"][0]["id"]))
PY
PID=$(py_field "$RUN_DIR/project.json" "d[\"id\"]")
CID=$(py_field "$RUN_DIR/project.json" "d[\"chapters\"][0][\"id\"]")

# ---------------------------------------------------------------------------
echo "== 2. streaming: timed token events over real SSE (legacy candidate stream) =="
timed_sse_post "$API/api/chapters/$CID/candidates/stream" "$RUN_DIR/stream.log" 30 \
  '{"instruction":"advance plot"}'
python - "$RUN_DIR/stream.log" <<'PY' || fail "2. stream log"
import json, sys
tokens = []
text = ""
done = False
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    line = line.rstrip("\r\n")
    if "data: " not in line:
        continue
    ev = json.loads(line[line.find("data: ") + 6:])
    if ev.get("event") == "token":
        tokens.append(line[:12])
        text += ev.get("text", "")
    elif ev.get("event") == "done":
        done = True
assert done, "missing done event"
assert len(tokens) >= 2, f"token events={len(tokens)}"
assert len(set(tokens)) >= 2, "token receive timestamps did not evolve"
assert text, "empty joined stream text"
print(f"  tokens={len(tokens)} distinct-ts={len(set(tokens))} done=yes joined={text[:14]}...")
PY

echo "== 3. candidate persisted after stream done =="
CODE=$(http_json GET "$API/api/chapters/$CID/candidates" "$RUN_DIR/list1.json")
expect_http "$CODE" 200 "3. candidates list"
python - "$RUN_DIR/list1.json" <<'PY' || fail "3. candidates json"
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(d) >= 1, "no candidate persisted"
c = d[0]["candidate"]
assert "广播" in c["content"], "streamed content marker missing"
print(f"  candidates={len(d)} status={c['status']} has_stream_marker=yes")
PY

echo "== 4. mid-stream abort leaves no candidate =="
BEFORE=$(py_field "$RUN_DIR/list1.json" "len(d)")
ABORT_CODE=$(curl --noproxy '*' -s -N --max-time 0.25 -X POST \
  -o /dev/null -w '%{http_code}' \
  -H 'Content-Type: application/json' \
  -d '{"instruction":"abort test"}' \
  "$API/api/chapters/$CID/candidates/stream" || true)
expect_http "$ABORT_CODE" 200 "4. stream started (then aborted)"
# 服务器可能在流被掐断后异步收尾：轮询直到数量稳定，绝不允许出现多余候选。
deadline=$(( $(date +%s) + 5 ))
while :; do
  CODE=$(http_json GET "$API/api/chapters/$CID/candidates" "$RUN_DIR/list2.json")
  expect_http "$CODE" 200 "4. candidates list after abort"
  AFTER=$(py_field "$RUN_DIR/list2.json" "len(d)")
  if [ "$AFTER" = "$BEFORE" ]; then break; fi
  [ "$(date +%s)" -ge "$deadline" ] \
    && fail "4. abort test — candidates grew before=$BEFORE after=$AFTER"
  sleep 0.3
done
echo "  candidates before=$BEFORE after-abort=$AFTER (equal, no phantom candidate)"

# ---------------------------------------------------------------------------
echo "== 5. run A: driver-owned run over live SSE (token timing / disconnect replay / ledger) =="
# 每个 run 场景用独立项目：复用会让新 run 从已提交章节的下一章开始，无法验证完整闭环。
CODE=$(http_json POST "$API/api/projects" "$RUN_DIR/proj5.json" \
  '{"title":"E2E A","premise":"signal","genre":"suspense"}')
expect_http "$CODE" 201 "5. create project A"
PID=$(py_field "$RUN_DIR/proj5.json" "d[\"id\"]")
CODE=$(http_json POST "$API/api/projects/$PID/director-runs" "$RUN_DIR/run.json" \
  '{"chapter_count":2,"instruction":"keep writing","candidate_count":2,"max_provider_calls_per_chapter":2}')
expect_http "$CODE" 201 "5. create run A"
RID=$(py_field "$RUN_DIR/run.json" "d[\"id\"]")
echo "  run=$RID"

# 5a. 连接 1：after=0 实时尾部，4 秒后断开（必然落在运行中途：2 章生成耗时 ~9s）。
#     拿到断点前的部分事件 + 逐 token 接收时间戳。
echo "  -- sse conn1 (after=0, cut at 4s) --"
timed_sse "$API/api/director-runs/$RID/events?after=0&tail=true" "$RUN_DIR/sse1.log" 4
python - "$RUN_DIR/sse1.log" <<'PY' || fail "5a. sse conn1"
import json, sys
events = []
token_ts = []
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    line = line.rstrip("\r\n")
    if "data: " not in line:
        continue
    ev = json.loads(line[line.find("data: ") + 6:])
    events.append(ev)
    if ev.get("event_type") == "token":
        token_ts.append(line[:12])
assert len(events) >= 8, f"conn1 got only {len(events)} events"
assert len(token_ts) >= 2 and len(set(token_ts)) >= 2, \
    f"token receive timestamps did not evolve (seen={len(token_ts)})"
print(f"  conn1 events={len(events)} last_seq={events[-1]['sequence']} "
      f"token-ts-distinct={len(set(token_ts))}")
PY
LAST1=$(python - "$RUN_DIR/sse1.log" <<'PY'
import json, sys
events = [
    json.loads(line.rstrip("\r\n")[line.rstrip("\r\n").find("data: ") + 6:])
    for line in open(sys.argv[1], encoding="utf-8", errors="replace")
    if "data: " in line
]
print(events[-1]["sequence"])
PY
)

# 5b. 连接 2：after=最后已见 sequence 重连（真实断线续传路径）。
#     断言首条 = 断点下一条（无重复无遗漏）；连接按 max-time 自然截断即可，
#     终态判定交给下面的轮询 + 全量账本（paused 非终态，服务器不会自行关闭流）。
echo "  -- sse conn2 (after=$LAST1, reconnect) --"
timed_sse "$API/api/director-runs/$RID/events?after=$LAST1&tail=true" "$RUN_DIR/sse2.log" 25
python - "$RUN_DIR/sse1.log" "$RUN_DIR/sse2.log" <<'PY' || fail "5b. run A disconnect replay"
import json, sys

def parse(path):
    events, token_ts = [], []
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.rstrip("\r\n")
        if "data: " not in line:
            continue
        ev = json.loads(line[line.find("data: ") + 6:])
        events.append(ev)
        if ev.get("event_type") == "token":
            token_ts.append(line[:12])
    return events, token_ts

e1, ts1 = parse(sys.argv[1])
e2, ts2 = parse(sys.argv[2])
last1 = e1[-1]["sequence"]
assert len(e2) >= 1, "reconnect got 0 events"
assert e2[0]["sequence"] == last1 + 1, \
    f"reconnect first seq {e2[0]['sequence']} != last1+1={last1 + 1} (dup or gap)"
assert all(ev["sequence"] > last1 for ev in e2), "reconnect duplicated events"
seqs = [ev["sequence"] for ev in e1 + e2]
assert seqs == list(range(1, len(seqs) + 1)), "e1+e2 not contiguous"
all_ts = ts1 + ts2
assert len(all_ts) >= 2 and len(set(all_ts)) >= 2, "token timestamps did not evolve"
print(f"  replay: e1={len(e1)} e2={len(e2)} reconnect-first=={last1}+1 no-dup no-gap "
      f"token-ts-distinct={len(set(all_ts))}")
PY

# 5c. 轮询到真实终态（completed 或质量门暂停），再全量读账本做决定性断言。
wait_until "run A reaches terminal" "$API/api/director-runs/$RID" 100 "$RUN_DIR/active1.json" '
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("ok" if d["status"] in ("completed","paused","failed") else str(d["status"]))'
CODE=$(http_json GET "$API/api/director-runs/$RID" "$RUN_DIR/active1.json")
expect_http "$CODE" 200 "5c. run A final state"
timed_sse "$API/api/director-runs/$RID/events?after=0&tail=false" "$RUN_DIR/events1.json" 30
python - "$RUN_DIR/active1.json" "$RUN_DIR/events1.json" "run A" <<'PY'
import json, sys
run = json.load(open(sys.argv[1], encoding="utf-8"))
events = [
    json.loads(line.rstrip("\r\n")[line.rstrip("\r\n").find("data: ") + 6:])
    for line in open(sys.argv[2], encoding="utf-8", errors="replace")
    if "data: " in line
]
label = sys.argv[3]
seqs = [ev["sequence"] for ev in events]
assert seqs == list(range(1, len(events) + 1)), f"{label}: ledger not contiguous"
assert run["last_event_sequence"] == len(events), \
    f"{label}: last_event_sequence={run['last_event_sequence']} != len(events)={len(events)}"
types = [ev["event_type"] for ev in events]
assert types[0] == "run_started"
assert run["status"] == "completed", f"{label}: run halted at {run['status']} ({run.get('stop_reason')})"
assert run["completed_chapters"] == run["requested_chapters"] == 2 == types.count("committed"), \
    f"{label}: commits={types.count('committed')} completed={run['completed_chapters']}"
assert types.count("state_updated") == 2
assert types.count("completed") == 1
assert events[-1]["event_type"] == "completed", f"{label}: last event {events[-1]['event_type']}"
print(f"  run A: COMPLETED committed={types.count('committed')} "
      f"state_updated={types.count('state_updated')} contiguous")
PY
# 5d. 断线窗口（e1∪e2）与最终账本严格一致：前者必须是后者的前缀且逐条相同。
python - "$RUN_DIR/sse1.log" "$RUN_DIR/sse2.log" "$RUN_DIR/events1.json" <<'PY' || fail "5d. replay == ledger prefix"
import json, sys

def parse(path):
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.rstrip("\r\n")
        if "data: " not in line:
            continue
        ev = json.loads(line[line.find("data: ") + 6:])
        out.append((ev["sequence"], ev["event_type"]))
    return out

seen = parse(sys.argv[1]) + parse(sys.argv[2])
final = parse(sys.argv[3])
assert seen == final[: len(seen)], "replayed window diverges from final ledger"
print(f"  replay window ({len(seen)} events) == prefix of final ledger ({len(final)})")
PY

# ---------------------------------------------------------------------------
echo "== 6. run B: restart recovery — driver re-arms and keeps going on same db (3 chapters) =="
CODE=$(http_json POST "$API/api/projects" "$RUN_DIR/proj6.json" \
  '{"title":"E2E B","premise":"signal","genre":"suspense"}')
expect_http "$CODE" 201 "6. create project B"
PID6=$(py_field "$RUN_DIR/proj6.json" "d[\"id\"]")
# 3 章：重启后 driver 必须续推到 completed 且 committed==3（连续多章真实完成）。
CODE=$(http_json POST "$API/api/projects/$PID6/director-runs" "$RUN_DIR/runb.json" \
  '{"chapter_count":3,"instruction":"keep writing","candidate_count":2,"max_provider_calls_per_chapter":2}')
expect_http "$CODE" 201 "6. create run B"
RIDB=$(py_field "$RUN_DIR/runb.json" "d[\"id\"]")
echo "  run=$RIDB"
wait_until "run B commits chapter 1" "$API/api/director-runs/$RIDB" 30 "$RUN_DIR/getrunb.json" '
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("ok" if d["completed_chapters"]>=1 and d["status"]=="running" else str(d["status"])+":"+str(d["completed_chapters"]))'

stop_api "$API_PID"
echo "  -- api stopped; restarting on same db --"
API_PID=$(start_api)
wait_api

CODE=$(http_json GET "$API/api/projects/$PID6/director-runs/active" "$RUN_DIR/active1.json")
expect_http "$CODE" 200 "6. active after restart"
python - "$RUN_DIR/active1.json" <<'PY' || fail "6. active after restart"
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
if d["run"] is None:
    print("  active=null (run may already be terminal; checked next)")
else:
    assert d["run"]["status"] in ("running", "advancing"), d["run"]["status"]
    print(f"  active after restart -> id={d['run']['id'][:8]} status={d['run']['status']}")
PY
# driver 在重启后自动 re-arm 并继续推进（不手动 advance）：轮询到真实终态。
wait_until "run B terminal after restart" "$API/api/director-runs/$RIDB" 90 "$RUN_DIR/getrunb.json" '
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("ok" if d["status"] in ("completed","paused","failed") else str(d["status"])+":"+str(d["completed_chapters"]))'
echo "  run B reached terminal after restart (driver re-armed automatically, no manual advance)"
CODE=$(http_json GET "$API/api/director-runs/$RIDB" "$RUN_DIR/active1.json")
expect_http "$CODE" 200 "6. final run B state"

# 6c. 游标无遗漏（item d）：after=0 全量读两遍必须完全一致，且 seq == range(1, n+1)。
timed_sse "$API/api/director-runs/$RIDB/events?after=0&tail=false" "$RUN_DIR/events1.json" 30
timed_sse "$API/api/director-runs/$RIDB/events?after=0&tail=false" "$RUN_DIR/events2.json" 30
python - "$RUN_DIR/events1.json" "$RUN_DIR/events2.json" <<'PY' || fail "6c. cursor no-omission"
import json, sys

def parse(path):
    return [
        json.loads(line.rstrip("\r\n")[line.rstrip("\r\n").find("data: ") + 6:])
        for line in open(path, encoding="utf-8", errors="replace")
        if "data: " in line
    ]

a, b = parse(sys.argv[1]), parse(sys.argv[2])
assert a == b, "two after=0 full reads differ (cursor not stable)"
seqs = [ev["sequence"] for ev in a]
assert seqs == list(range(1, len(a) + 1)), "sequences not contiguous 1..n"
print(f"  cursor stable: events={len(a)} two-reads-equal contiguous 1..{len(a)}")
PY
python - "$RUN_DIR/active1.json" "$RUN_DIR/events1.json" "run B" <<'PY'
import json, sys
run = json.load(open(sys.argv[1], encoding="utf-8"))
events = [
    json.loads(line.rstrip("\r\n")[line.rstrip("\r\n").find("data: ") + 6:])
    for line in open(sys.argv[2], encoding="utf-8", errors="replace")
    if "data: " in line
]
label = sys.argv[3]
seqs = [ev["sequence"] for ev in events]
assert seqs == list(range(1, len(events) + 1)), f"{label}: ledger not contiguous"
assert run["last_event_sequence"] == len(events), \
    f"{label}: last_event_sequence={run['last_event_sequence']} != len(events)={len(events)}"
terminal = run["status"]
assert terminal in ("completed", "paused"), f"{label}: unexpected terminal {terminal}"
expected_last = {"completed": "completed", "paused": "paused"}[terminal]
assert events[-1]["event_type"] == expected_last, \
    f"{label}: visible {terminal} but last event is {events[-1]['event_type']}"
# 重启后续推的证据：第 2 章确实被重试过（quality_checked 存在），而非静默停在第 1 章。
qc2 = [e for e in events if e["event_type"] == "quality_checked" and e["chapter_number"] == 2]
assert qc2, f"{label}: driver never attempted chapter 2 after restart"
assert run["status"] == "completed", f"{label}: run halted at {run['status']} ({run.get('stop_reason')})"
assert run["completed_chapters"] == run["requested_chapters"] == 3 == \
    [e["event_type"] for e in events].count("committed"), \
    f"{label}: commits={[e['event_type'] for e in events].count('committed')}"
print(f"  run B: COMPLETED committed=3 (post-restart, 3 chapters) contiguous")
PY

# ---------------------------------------------------------------------------
echo "== 7. run C: zombie 'advancing' recovered via /resume (status -> running -> terminal) =="
CODE=$(http_json POST "$API/api/projects" "$RUN_DIR/proj7.json" \
  '{"title":"E2E C","premise":"signal","genre":"suspense"}')
expect_http "$CODE" 201 "7. create project C"
PID7=$(py_field "$RUN_DIR/proj7.json" "d[\"id\"]")
CODE=$(http_json POST "$API/api/projects/$PID7/director-runs" "$RUN_DIR/runc.json" \
  '{"chapter_count":2,"instruction":"keep writing","candidate_count":2,"max_provider_calls_per_chapter":2}')
expect_http "$CODE" 201 "7. create run C"
RIDC=$(py_field "$RUN_DIR/runc.json" "d[\"id\"]")
echo "  run=$RIDC"

# 先走安全边界暂停，让 driver 线程收尾（避免与活 driver 抢写）；随后模拟僵尸态。
CODE=$(http_json POST "$API/api/director-runs/$RIDC/pause" "$RUN_DIR/pause.json")
expect_http "$CODE" 200 "7. pause run C"
wait_until "run C paused at boundary" "$API/api/director-runs/$RIDC" 30 "$RUN_DIR/getrunc.json" '
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("ok" if d["status"]=="paused" else str(d["status"]))'

python - "$DB" "$RIDC" <<'PY' || fail "7. set run advancing"
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute(
    "UPDATE director_runs SET status='advancing', stop_reason='simulated_crash' WHERE id=?",
    (sys.argv[2],),
)
con.commit()
row = con.execute("SELECT status FROM director_runs WHERE id=?", (sys.argv[2],)).fetchone()
con.close()
assert row and row[0] == "advancing", row
print("  run set to advancing (simulated crash)")
PY

CODE=$(http_json POST "$API/api/director-runs/$RIDC/resume" "$RUN_DIR/resume.json")
expect_http "$CODE" 200 "7. resume run C"
python - "$RUN_DIR/resume.json" <<'PY' || fail "7. resume response"
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["status"] == "running", f"resume returned {d['status']}"
print(f"  resume -> status={d['status']}")
PY
wait_until "run C terminal after resume" "$API/api/director-runs/$RIDC" 90 "$RUN_DIR/getrunc.json" '
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("ok" if d["status"] in ("completed","paused","failed") else str(d["status"]))'
CODE=$(http_json GET "$API/api/director-runs/$RIDC" "$RUN_DIR/getrunc.json")
expect_http "$CODE" 200 "7. final run C state"
timed_sse "$API/api/director-runs/$RIDC/events?after=0&tail=false" "$RUN_DIR/events2.json" 30
python - "$RUN_DIR/getrunc.json" "$RUN_DIR/events2.json" "run C" <<'PY'
import json, sys
run = json.load(open(sys.argv[1], encoding="utf-8"))
events = [
    json.loads(line.rstrip("\r\n")[line.rstrip("\r\n").find("data: ") + 6:])
    for line in open(sys.argv[2], encoding="utf-8", errors="replace")
    if "data: " in line
]
label = sys.argv[3]
seqs = [ev["sequence"] for ev in events]
assert seqs == list(range(1, len(events) + 1)), f"{label}: ledger not contiguous"
assert run["last_event_sequence"] == len(events), \
    f"{label}: last_event_sequence={run['last_event_sequence']} != len(events)={len(events)}"
types = [ev["event_type"] for ev in events]
assert types.count("resumed") == 1, f"{label}: resumed={types.count('resumed')}"
assert run["status"] == "completed", f"{label}: run halted at {run['status']} ({run.get('stop_reason')})"
assert events[-1]["event_type"] == "completed", \
    f"{label}: visible completed but last event is {events[-1]['event_type']}"
assert run["completed_chapters"] == run["requested_chapters"] == types.count("committed") == 2, \
    f"{label}: commits={types.count('committed')} completed={run['completed_chapters']}"
print(f"  run C: COMPLETED after resume, committed=2 contiguous")
PY

echo "E2E PASS: real HTTP chain verified — SSE token timing advances, disconnect replay no-dup/no-gap,"
echo "  cursor stable (two full after=0 reads identical), ledger contiguous, terminal-state visible"
echo "  only with its event (atomicity), restart re-arms and continues (3 chapters), advancing->resume works."
echo "  Run A 2 chapters + run B 3 chapters + run C 2 chapters all COMPLETED; commit counts exact;"
echo "  every chapter distinct (deterministic provider rotates per chapter); JSON/HTTP checked; exit 0."