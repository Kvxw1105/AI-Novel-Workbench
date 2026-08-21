# scripts/doctor.ps1 — AI Novel Workbench 启动前检查
#
# 只检查「是否配置」并输出结构化结果，绝不回显任何环境变量值
# （尤其是 *_API_KEY 原值，只输出「已配置 / 未配置」）。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts/doctor.ps1         # 人类可读中文摘要
#   powershell -ExecutionPolicy Bypass -File scripts/doctor.ps1 -Json   # 仅向 stdout 输出结构化 JSON
#
# 退出码：0 = 无 fail（ok / warn / info 均可启动）；1 = 存在 fail（阻止启动）。
#
# 结构化报告始终写入 .runtime/doctor-report.json：
#   {"ok": bool, "generated_at": ISO8601, "checks": [{"name","status","detail"}], "summary": "..."}

[CmdletBinding()]
param(
    [switch]$Json
)

$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$runtimeDir = Join-Path $repoRoot '.runtime'
$python = Join-Path $repoRoot 'apps\api\.venv\Scripts\python.exe'

$checks = [System.Collections.Generic.List[object]]::new()

function Add-Check {
    param(
        [string]$Name,
        [string]$Status,
        [string]$Detail,
        [string]$Kind = 'check'
    )
    $script:checks.Add([pscustomobject]@{
        name   = $Name
        status = $Status
        detail = $Detail
        kind   = $Kind
    })
}

function Format-CheckLine {
    param($Check)
    $symbol = switch ($Check.status) {
        'ok'   { '✔' }
        'warn' { '！' }
        'fail' { '✘' }
        default { '？' }
    }
    return '{0} {1}：{2}' -f $symbol, $Check.name, $Check.detail
}

# ---------------------------------------------------------------------------
# 1. python_venv（critical）
# ---------------------------------------------------------------------------
if (Test-Path -LiteralPath $python) {
    Add-Check -Name 'python_venv' -Status 'ok' -Detail 'Python 虚拟环境存在（apps/api/.venv）。'
}
else {
    Add-Check -Name 'python_venv' -Status 'fail' -Detail '缺少 apps/api/.venv（Python 虚拟环境）。请先执行：python -m venv apps/api/.venv 并安装依赖。'
}

# ---------------------------------------------------------------------------
# 2. python_deps（critical）：fastapi / uvicorn / pytest / httpx2 可导入
# ---------------------------------------------------------------------------
if (Test-Path -LiteralPath $python) {
    try {
        $depsOutput = @(& $python -c 'import fastapi, uvicorn, pytest, httpx2' 2>&1)
        if ($LASTEXITCODE -eq 0) {
            Add-Check -Name 'python_deps' -Status 'ok' -Detail 'fastapi / uvicorn / pytest / httpx2 均可导入。'
        }
        else {
            $depsHint = (($depsOutput | Where-Object { $_ -and $_.ToString().Trim() } | Select-Object -First 1) -as [string])
            if (-not $depsHint) { $depsHint = '依赖缺失' }
            if ($depsHint.Length -gt 200) { $depsHint = $depsHint.Substring(0, 200) + '…' }
            Add-Check -Name 'python_deps' -Status 'fail' -Detail "Python 依赖缺失：$depsHint。请运行：apps/api/.venv/Scripts/python.exe -m pip install -r apps/api/requirements-dev.txt"
        }
    }
    catch {
        Add-Check -Name 'python_deps' -Status 'fail' -Detail ('Python 依赖检查失败：' + $_.Exception.Message + '。请用 requirements-dev.txt 安装。')
    }
}

# ---------------------------------------------------------------------------
# 3. node（critical）
# ---------------------------------------------------------------------------
$node = Get-Command node.exe -ErrorAction SilentlyContinue
if (-not $node) { $node = Get-Command node -ErrorAction SilentlyContinue }
if ($node) {
    try {
        $nodeVersion = (& $node.Source --version 2>&1 | Select-Object -First 1)
        if ($nodeVersion) { $nodeVersion = $nodeVersion.ToString().Trim() }
        if ($nodeVersion) {
            Add-Check -Name 'node' -Status 'ok' -Detail "Node.js 可用（$nodeVersion）。"
        }
        else {
            Add-Check -Name 'node' -Status 'warn' -Detail 'node 命令存在但未能输出版本。'
        }
    }
    catch {
        Add-Check -Name 'node' -Status 'fail' -Detail ('node 存在但无法运行：' + $_.Exception.Message)
    }
}
else {
    Add-Check -Name 'node' -Status 'fail' -Detail '未找到 node 命令。请安装 Node.js 20+ 并确保其加入 PATH。'
}

# ---------------------------------------------------------------------------
# 4. pnpm（critical）
# ---------------------------------------------------------------------------
$pnpm = Get-Command pnpm -ErrorAction SilentlyContinue
if ($pnpm) {
    try {
        $pnpmVersion = (& $pnpm.Source --version 2>&1 | Select-Object -First 1)
        if ($pnpmVersion) { $pnpmVersion = $pnpmVersion.ToString().Trim() }
        if ($pnpmVersion) {
            Add-Check -Name 'pnpm' -Status 'ok' -Detail "pnpm 可用（$pnpmVersion）。"
        }
        else {
            Add-Check -Name 'pnpm' -Status 'warn' -Detail 'pnpm 命令存在但未能输出版本。'
        }
    }
    catch {
        Add-Check -Name 'pnpm' -Status 'fail' -Detail ('pnpm 存在但无法运行：' + $_.Exception.Message)
    }
}
else {
    Add-Check -Name 'pnpm' -Status 'fail' -Detail '未找到 pnpm 命令。请安装 pnpm（例如 npm install -g pnpm）并加入 PATH。'
}

# ---------------------------------------------------------------------------
# 5. frontend_deps（critical）：node_modules 与 vite 存在
# ---------------------------------------------------------------------------
$nodeModules = Join-Path $repoRoot 'apps\desktop\node_modules'
$vite = Join-Path $nodeModules 'vite\bin\vite.js'
if ((Test-Path -LiteralPath $nodeModules) -and (Test-Path -LiteralPath $vite)) {
    Add-Check -Name 'frontend_deps' -Status 'ok' -Detail '前端依赖已安装（node_modules 与 vite 存在）。'
}
else {
    Add-Check -Name 'frontend_deps' -Status 'fail' -Detail '前端依赖缺失（apps/desktop/node_modules 或 vite 不存在）。请在仓库根目录运行：pnpm install'
}

# ---------------------------------------------------------------------------
# 6. data_dir（critical）：data/ 存在或可创建，且可写
# ---------------------------------------------------------------------------
$dataDir = Join-Path $repoRoot 'data'
try {
    if (-not (Test-Path -LiteralPath $dataDir)) {
        New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
    }
    $probe = Join-Path $dataDir ('doctor-write-probe-' + [guid]::NewGuid().ToString('N') + '.tmp')
    [System.IO.File]::WriteAllText($probe, 'probe')
    Remove-Item -LiteralPath $probe -Force
    Add-Check -Name 'data_dir' -Status 'ok' -Detail '数据目录 data/ 存在且可写（SQLite 数据库存放于此）。'
}
catch {
    Add-Check -Name 'data_dir' -Status 'fail' -Detail ('数据目录 data/ 缺失或不可写：' + $_.Exception.Message + '。请检查仓库目录权限后重试。')
}

# ---------------------------------------------------------------------------
# 7. ports（critical）：8765 与 5173 各自检查 TCP 监听状态
# ---------------------------------------------------------------------------
foreach ($port in @(8765, 5173)) {
    $occupants = @()
    try {
        $occupants = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    }
    catch {
        Add-Check -Name "port_$port" -Status 'warn' -Detail "无法查询端口 $port 的监听状态：$($_.Exception.Message)。启动时如遇端口冲突会失败。"
        continue
    }
    if ($occupants.Count -eq 0) {
        Add-Check -Name "port_$port" -Status 'ok' -Detail "端口 $port 空闲。"
        continue
    }
    $ownerPid = $occupants[0].OwningProcess
    $owner = $null
    try {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerPid" -ErrorAction SilentlyContinue
    }
    catch {
        $owner = $null
    }
    $ownerName = if ($owner -and $owner.Name) { $owner.Name } else { "PID $ownerPid" }
    $isWorkspace = $false
    if ($owner -and $owner.CommandLine) {
        $isWorkspace = $owner.CommandLine.Contains($repoRoot)
    }
    if ($isWorkspace) {
        Add-Check -Name "port_$port" -Status 'warn' -Detail "端口 $port 被本工作区进程占用（$ownerName，PID $ownerPid），可能已在运行；可用 scripts/stop-dev.ps1 停止（进程记录见 .runtime/dev-processes.json）。"
    }
    else {
        Add-Check -Name "port_$port" -Status 'fail' -Detail "端口 $port 被其他程序占用（$ownerName，PID $ownerPid）。请先停止该程序，或调整端口配置。"
    }
}

# ---------------------------------------------------------------------------
# 8. model_config（critical）：只报告是否配置，绝不回显任何值
# ---------------------------------------------------------------------------
$provider = $env:NOVEL_WORKBENCH_MODEL_PROVIDER
if ([string]::IsNullOrWhiteSpace($provider)) { $provider = 'deterministic-local' }
$provider = $provider.Trim().ToLowerInvariant()

if ($provider -eq 'deterministic-local') {
    Add-Check -Name 'model_config' -Status 'ok' -Detail '模型供应商：deterministic-local（本地确定性适配器，无需密钥）。'
}
elseif ($provider -eq 'openai-compatible') {
    $configVars = @('NOVEL_WORKBENCH_OPENAI_BASE_URL', 'NOVEL_WORKBENCH_OPENAI_MODEL', 'NOVEL_WORKBENCH_OPENAI_API_KEY')
    $parts = @()
    $missing = @()
    foreach ($name in $configVars) {
        # 只读进程级环境（与 $env: 一致）；绝不把值写入任何输出
        $value = [Environment]::GetEnvironmentVariable($name)
        if (-not [string]::IsNullOrWhiteSpace($value)) {
            $parts += "$name configured: true"
        }
        else {
            $parts += "$name configured: false"
            $missing += $name
        }
    }
    $detail = '模型供应商 openai-compatible：' + ($parts -join '，')
    if ($missing.Count -eq 0) {
        Add-Check -Name 'model_config' -Status 'ok' -Detail ($detail + '。配置完整，可以启动。')
    }
    else {
        Add-Check -Name 'model_config' -Status 'fail' -Detail ($detail + '。缺失配置会导致 API 进程启动时直接失败。')
    }
}
else {
    Add-Check -Name 'model_config' -Status 'fail' -Detail '模型供应商配置不受支持（仅支持 deterministic-local 与 openai-compatible）。'
}

# ---------------------------------------------------------------------------
# 9. already_running（info 项，kind=info）
# ---------------------------------------------------------------------------
$statePath = Join-Path $runtimeDir 'dev-processes.json'
if (Test-Path -LiteralPath $statePath) {
    try {
        $state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
        $alivePids = @()
        foreach ($target in @($state.apiPid, $state.webPid)) {
            if ($target -and (Get-CimInstance Win32_Process -Filter "ProcessId = $target" -ErrorAction SilentlyContinue)) {
                $alivePids += $target
            }
        }
        if ($alivePids.Count -gt 0) {
            Add-Check -Name 'already_running' -Status 'ok' -Kind 'info' -Detail ("检测到已在运行 apiPid=$($state.apiPid) webPid=$($state.webPid)。如无需运行请先停止：scripts/stop-dev.ps1")
        }
        else {
            Add-Check -Name 'already_running' -Status 'ok' -Kind 'info' -Detail '存在进程记录（.runtime/dev-processes.json），但对应进程均已退出。'
        }
    }
    catch {
        Add-Check -Name 'already_running' -Status 'ok' -Kind 'info' -Detail '.runtime/dev-processes.json 存在但无法解析。'
    }
}

# ---------------------------------------------------------------------------
# 汇总 + 报告 + 输出
# ---------------------------------------------------------------------------
$fails = @($checks | Where-Object { $_.status -eq 'fail' })
$warns = @($checks | Where-Object { $_.status -eq 'warn' })
$okAll = $fails.Count -eq 0

if ($okAll) {
    if ($warns.Count -gt 0) {
        $summary = "检查完成：全部通过，但有 $($warns.Count) 项提示（warn），可以启动。"
    }
    else {
        $summary = '检查完成：全部通过，可以启动。'
    }
}
else {
    $summary = "检查完成：发现 $($fails.Count) 项未通过（critical），请修复后重试。"
}

$report = [pscustomobject]@{
    ok           = $okAll
    generated_at = (Get-Date).ToString('o')
    checks       = $checks
    summary      = $summary
}
$reportJson = $report | ConvertTo-Json -Depth 5

New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
# 注意：PowerShell 变量不区分大小写，报告变量必须避开参数名 $Json，故命名为 $reportJson
[System.IO.File]::WriteAllText((Join-Path $runtimeDir 'doctor-report.json'), $reportJson, $utf8NoBom)

if ($Json) {
    # -Json 模式：stdout 只包含 JSON，禁止混入任何其他文本。
    # 显式用 UTF-8 输出，避免外部工具按 GBK 误解码。
    try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
    Write-Output $reportJson
}
else {
    Write-Output 'AI Novel Workbench 启动前检查'
    foreach ($check in $checks) {
        Write-Output (Format-CheckLine $check)
    }
    Write-Output ''
    Write-Output $summary
    Write-Output ('结构化报告已写入：' + (Join-Path $runtimeDir 'doctor-report.json'))
}

if ($okAll) { exit 0 } else { exit 1 }