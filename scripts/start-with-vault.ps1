# 从 Agent Vault Gateway 以 brokered use 方式注入真实模型配置，
# 然后复用现有 start.ps1 启动工作台。脚本本身不读取、保存或输出密钥。
[CmdletBinding()]
param(
    [string]$AgentVaultCliPath,
    [string]$BaseUrlAlias = 'NOVEL_WORKBENCH_OPENAI_BASE_URL',
    [string]$ModelAlias = 'NOVEL_WORKBENCH_OPENAI_MODEL',
    [string]$ApiKeyAlias = 'NOVEL_WORKBENCH_OPENAI_API_KEY'
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$startScript = Join-Path $PSScriptRoot 'start.ps1'

if ([string]::IsNullOrWhiteSpace($AgentVaultCliPath)) {
    $command = Get-Command 'agent-vault.exe' -ErrorAction SilentlyContinue
    if (-not $command) { $command = Get-Command 'agent-vault' -ErrorAction SilentlyContinue }
    if ($command) { $AgentVaultCliPath = $command.Source }
}

if ([string]::IsNullOrWhiteSpace($AgentVaultCliPath) -or
    -not (Test-Path -LiteralPath $AgentVaultCliPath -PathType Leaf)) {
    [Console]::Error.WriteLine('未找到 Agent Vault CLI。请先安装/构建 Agent Vault Gateway，或用 -AgentVaultCliPath 指定 agent-vault.exe。')
    exit 2
}

foreach ($alias in @($BaseUrlAlias, $ModelAlias, $ApiKeyAlias)) {
    if ([string]::IsNullOrWhiteSpace($alias)) {
        [Console]::Error.WriteLine('Vault alias 不能为空。请检查 BaseUrlAlias、ModelAlias 与 ApiKeyAlias 参数。')
        exit 2
    }
}

$previousProvider = [Environment]::GetEnvironmentVariable('NOVEL_WORKBENCH_MODEL_PROVIDER', 'Process')
try {
    $env:NOVEL_WORKBENCH_MODEL_PROVIDER = 'openai-compatible'
    & $AgentVaultCliPath run `
        --project $repoRoot `
        --secret "NOVEL_WORKBENCH_OPENAI_BASE_URL=$BaseUrlAlias" `
        --secret "NOVEL_WORKBENCH_OPENAI_MODEL=$ModelAlias" `
        --secret "NOVEL_WORKBENCH_OPENAI_API_KEY=$ApiKeyAlias" `
        -- powershell.exe -NoProfile -ExecutionPolicy Bypass -File $startScript
    $vaultExitCode = $LASTEXITCODE
}
catch {
    [Console]::Error.WriteLine('Agent Vault 启动失败。请确认 Gateway 已启动并解锁、本项目已注册且 brokered use 已获批准。详情：' + $_.Exception.Message)
    exit 1
}
finally {
    if ($null -eq $previousProvider) {
        [Environment]::SetEnvironmentVariable('NOVEL_WORKBENCH_MODEL_PROVIDER', $null, 'Process')
    }
    else {
        $env:NOVEL_WORKBENCH_MODEL_PROVIDER = $previousProvider
    }
}

if ($vaultExitCode -ne 0) {
    [Console]::Error.WriteLine("Agent Vault 未能启动工作台（退出码 $vaultExitCode）。请在 Vault 管理界面检查解锁、项目注册、alias 与授权状态。")
    exit $vaultExitCode
}

exit 0
