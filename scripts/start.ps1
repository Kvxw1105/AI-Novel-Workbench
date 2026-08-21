# scripts/start.ps1 — AI Novel Workbench Windows 新手唯一启动入口
#
# 流程：doctor 启动前检查（未通过则中止，不启动任何进程）→ scripts/dev.ps1 启动 API+Web
#       → 轮询 http://127.0.0.1:8765/api/health 直到就绪。
#
# 本脚本绝不打印任何环境变量值（尤其 *_API_KEY 原值）。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts/start.ps1

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$doctor = Join-Path $PSScriptRoot 'doctor.ps1'
$dev = Join-Path $PSScriptRoot 'dev.ps1'

# ---------------------------------------------------------------------------
# 1. 启动前检查（doctor.ps1）
# ---------------------------------------------------------------------------
# 以子进程方式调用，保证退出码隔离：doctor 内部 exit 不会影响本脚本。
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $doctor
$doctorExit = $LASTEXITCODE

if ($doctorExit -ne 0) {
    Write-Output ''
    Write-Output '✘ 启动前检查未通过，未启动任何进程。'
    $reportPath = Join-Path $repoRoot '.runtime\doctor-report.json'
    if (Test-Path -LiteralPath $reportPath) {
        try {
            $report = Get-Content -Raw -LiteralPath $reportPath -Encoding UTF8 | ConvertFrom-Json
            foreach ($check in $report.checks) {
                if ($check.status -eq 'fail') {
                    Write-Output ('  ✘ {0}：{1}' -f $check.name, $check.detail)
                }
            }
        }
        catch {
            Write-Output ('  （无法读取报告文件：' + $_.Exception.Message + '）')
        }
    }
    else {
        Write-Output '  （未生成结构化报告，请直接运行 scripts/doctor.ps1 查看详情）'
    }
    Write-Output ''
    Write-Output '提示：修复上述问题后重试；可用 scripts/doctor.ps1 查看详情；.runtime/doctor-report.json 有结构化报告。'
    exit 1
}

# ---------------------------------------------------------------------------
# 2. 启动 API + Web（沿用 dev.ps1 的日志与进程记录约定）
# ---------------------------------------------------------------------------
Write-Output ''
Write-Output '✔ 启动前检查通过，正在启动 API 与 Web……'
try {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $dev
    if ($LASTEXITCODE -ne 0) {
        Write-Output ''
        Write-Output ('✘ scripts/dev.ps1 启动失败（退出码 ' + $LASTEXITCODE + '）。请查看 .runtime\api.err.log 与 .runtime\web.err.log。')
        exit 1
    }
}
catch {
    Write-Output ''
    Write-Output ('✘ scripts/dev.ps1 执行出错：' + $_.Exception.Message)
    Write-Output '请查看 .runtime\api.err.log 与 .runtime\web.err.log。'
    exit 1
}

# ---------------------------------------------------------------------------
# 3. 就绪轮询（0.5s 间隔，最多约 30 秒）
#    /api/health 只代表进程存活；成功以 /api/readiness 的
#    status=ready（数据库可用 + 模型配置齐备）为准。
# ---------------------------------------------------------------------------
$readinessUrl = 'http://127.0.0.1:8765/api/readiness'
$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $response = Invoke-RestMethod -Uri $readinessUrl -Method Get -TimeoutSec 2
        if ($response.status -eq 'ready') {
            $ready = $true
            break
        }
    }
    catch {
        # API 尚未就绪，继续等待
    }
    Start-Sleep -Milliseconds 500
}

$runtimeLogHint = (Join-Path $repoRoot '.runtime') + '\（api.out.log / api.err.log / web.out.log / web.err.log，进程记录见 dev-processes.json）'

if ($ready) {
    Write-Output ''
    Write-Output '✔ 启动完成，服务已就绪：'
    Write-Output '  Web：http://127.0.0.1:5173'
    Write-Output '  本地 API：http://127.0.0.1:8765'
    Write-Output '  API 文档：http://127.0.0.1:8765/docs'
    Write-Output ''
    Write-Output '停止开发服务：'
    Write-Output '  powershell -ExecutionPolicy Bypass -File scripts/stop-dev.ps1'
    Write-Output ('日志位置：' + $runtimeLogHint)
    exit 0
}

Write-Output ''
Write-Output '✘ API 未能在 30 秒内进入就绪状态（status=ready），启动可能失败。'
$diagSummary = ''
try {
    $diag = Invoke-RestMethod -Uri $readinessUrl -Method Get -TimeoutSec 2
    $diagSummary = ('（readiness: status=' + $diag.status +
        ' database=' + $diag.checks.database +
        ' model_config=' + $diag.checks.model_config + '）')
}
catch {
    $diagSummary = '（readiness 端点不可用，进程可能未启动）'
}
Write-Output $diagSummary
Write-Output '请查看 .runtime\api.err.log（最常见原因：端口冲突或配置错误）以及 .runtime\web.err.log：'
Write-Output ('  ' + (Join-Path $repoRoot '.runtime\api.err.log'))
Write-Output ('  ' + (Join-Path $repoRoot '.runtime\web.err.log'))
Write-Output ('日志位置：' + $runtimeLogHint)
Write-Output '进程仍在运行（如有残留），可用 scripts/stop-dev.ps1 安全停止后修复重试。'
exit 1