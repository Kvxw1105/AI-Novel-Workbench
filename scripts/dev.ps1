$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $repoRoot 'apps\api\.venv\Scripts\python.exe'
$runtimeDir = Join-Path $repoRoot '.runtime'
$database = Join-Path $repoRoot 'data\workbench.db'

if (-not (Test-Path -LiteralPath $python)) {
    throw 'Python environment missing. Create apps/api/.venv and install apps/api/requirements-dev.txt first.'
}

$node = Get-Command node.exe -ErrorAction SilentlyContinue
if (-not $node) {
    $node = Get-Command node -ErrorAction Stop
}
$vite = Join-Path $repoRoot 'apps\desktop\node_modules\vite\bin\vite.js'
$desktopRoot = Join-Path $repoRoot 'apps\desktop'
if (-not (Test-Path -LiteralPath $vite)) {
    throw 'Frontend dependencies missing. Run pnpm install first.'
}

New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
$env:NOVEL_WORKBENCH_DB = $database

$api = Start-Process `
    -FilePath $python `
    -ArgumentList '-m', 'uvicorn', 'novel_workbench.api:app', '--app-dir', 'apps/api/src', '--host', '127.0.0.1', '--port', '8765' `
    -WorkingDirectory $repoRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $runtimeDir 'api.out.log') `
    -RedirectStandardError (Join-Path $runtimeDir 'api.err.log') `
    -PassThru

$web = Start-Process `
    -FilePath $node.Source `
    -ArgumentList $vite, '--host', '127.0.0.1', '--port', '5173', '--strictPort' `
    -WorkingDirectory $desktopRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $runtimeDir 'web.out.log') `
    -RedirectStandardError (Join-Path $runtimeDir 'web.err.log') `
    -PassThru

@{
    apiPid = $api.Id
    webPid = $web.Id
    startedAt = (Get-Date).ToString('o')
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $runtimeDir 'dev-processes.json') -Encoding UTF8

Write-Output "API: http://127.0.0.1:8765 (PID $($api.Id))"
Write-Output "Web: http://127.0.0.1:5173 (PID $($web.Id))"
Write-Output "Stop: powershell -ExecutionPolicy Bypass -File scripts/stop-dev.ps1"
