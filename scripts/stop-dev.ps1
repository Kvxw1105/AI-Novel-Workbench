$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$statePath = Join-Path $repoRoot '.runtime\dev-processes.json'

if (-not (Test-Path -LiteralPath $statePath)) {
    Write-Output 'No recorded development processes.'
    exit 0
}

$state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json

function Stop-ProcessTree([int]$targetId) {
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $targetId")
    foreach ($child in $children) {
        Stop-ProcessTree -targetId $child.ProcessId
    }
    if (Get-Process -Id $targetId -ErrorAction SilentlyContinue) {
        Stop-Process -Id $targetId -Force
        Write-Output "Stopped PID $targetId"
    }
}

foreach ($targetId in @($state.apiPid, $state.webPid)) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $targetId"
    if ($process -and $process.CommandLine -like "*$repoRoot*") {
        Stop-ProcessTree -targetId $targetId
    } elseif ($process) {
        Write-Warning "Skipped PID $targetId because it no longer belongs to this workspace."
    }
}

Remove-Item -LiteralPath $statePath
