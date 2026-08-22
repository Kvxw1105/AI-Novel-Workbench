[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$sourceScript = Join-Path $PSScriptRoot 'start-with-vault.ps1'
$testRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('novel workbench vault test ' + [guid]::NewGuid().ToString('N'))
$repoRoot = Join-Path $testRoot 'repo with spaces'
$scriptsDir = Join-Path $repoRoot 'scripts'
$stubDir = Join-Path $testRoot 'vault cli with spaces'
$stubPath = Join-Path $stubDir 'agent-vault-stub.ps1'
$capturePath = Join-Path $testRoot 'capture.json'

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

try {
    New-Item -ItemType Directory -Path $scriptsDir, $stubDir -Force | Out-Null
    Copy-Item -LiteralPath $sourceScript -Destination (Join-Path $scriptsDir 'start-with-vault.ps1')
    Set-Content -LiteralPath (Join-Path $scriptsDir 'start.ps1') -Value "exit 0" -Encoding UTF8
    @'
$payload = [pscustomobject]@{
    arguments = @($args)
    provider = $env:NOVEL_WORKBENCH_MODEL_PROVIDER
}
$payload | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $env:VAULT_STUB_CAPTURE -Encoding UTF8
if ($env:VAULT_STUB_EXIT_CODE) { exit [int]$env:VAULT_STUB_EXIT_CODE }
exit 0
'@ | Set-Content -LiteralPath $stubPath -Encoding UTF8

    $env:VAULT_STUB_CAPTURE = $capturePath
    $env:VAULT_STUB_EXIT_CODE = '0'
    $env:SYNTHETIC_SECRET_FOR_LEAK_TEST = 'synthetic-secret-must-not-appear'
    $wrapper = Join-Path $scriptsDir 'start-with-vault.ps1'
    $output = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $wrapper `
        -AgentVaultCliPath $stubPath `
        -BaseUrlAlias 'vault-base-url' `
        -ModelAlias 'vault-model' `
        -ApiKeyAlias 'vault-api-key' 2>&1)
    Assert-True ($LASTEXITCODE -eq 0) '成功路径没有返回 0。'

    $capture = Get-Content -Raw -LiteralPath $capturePath -Encoding UTF8 | ConvertFrom-Json
    $arguments = @($capture.arguments)
    Assert-True ($capture.provider -eq 'openai-compatible') '没有向 Vault 子进程声明 openai-compatible provider。'
    Assert-True ($arguments[0] -eq 'run') '缺少 agent-vault run 子命令。'
    $projectIndex = [Array]::IndexOf($arguments, '--project')
    Assert-True ($projectIndex -ge 0 -and $arguments[$projectIndex + 1] -eq $repoRoot) '含空格的 canonical project root 未作为单个参数传递。'
    foreach ($mapping in @(
        'NOVEL_WORKBENCH_OPENAI_BASE_URL=vault-base-url',
        'NOVEL_WORKBENCH_OPENAI_MODEL=vault-model',
        'NOVEL_WORKBENCH_OPENAI_API_KEY=vault-api-key'
    )) {
        Assert-True ($arguments -contains $mapping) "缺少 Vault 参数映射：$mapping"
    }
    Assert-True ((($output -join "`n") + (Get-Content -Raw $capturePath)) -notmatch [regex]::Escape($env:SYNTHETIC_SECRET_FOR_LEAK_TEST)) '输出中出现 synthetic secret。'

    $env:VAULT_STUB_EXIT_CODE = '7'
    $previousErrorPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $failureOutput = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $wrapper -AgentVaultCliPath $stubPath 2>&1)
    $failureExitCode = $LASTEXITCODE
    $ErrorActionPreference = $previousErrorPreference
    Assert-True ($failureExitCode -eq 7) '没有透传 Agent Vault 的非零退出码。'
    Assert-True (($failureOutput -join "`n") -notmatch [regex]::Escape($env:SYNTHETIC_SECRET_FOR_LEAK_TEST)) '失败输出中出现 synthetic secret。'

    Write-Output 'start-with-vault synthetic acceptance: PASS'
}
finally {
    Remove-Item Env:VAULT_STUB_CAPTURE -ErrorAction SilentlyContinue
    Remove-Item Env:VAULT_STUB_EXIT_CODE -ErrorAction SilentlyContinue
    Remove-Item Env:SYNTHETIC_SECRET_FOR_LEAK_TEST -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $testRoot) { Remove-Item -LiteralPath $testRoot -Recurse -Force }
}
