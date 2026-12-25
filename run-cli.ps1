# FD21C 上位机 CLI 封装 / Windows
# 对应 run-cli.sh。用法：
#   .\run-cli.ps1 -Command list
#   .\run-cli.ps1 -Port COM5 [-Command info|uid|status|selftest|ping|leds|recover ...]
#   -Rest 之后的参数原样透传，例如： .\run-cli.ps1 -Port COM5 -Command ping hello
param(
    [string]$Port,
    [string]$Command = 'info',
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new() } catch {}

$Root   = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    Write-Error '未找到 .venv，请先运行 .\setup.ps1。'
    exit 1
}

$argv = @('-m', 'fd21c.cli')
if ($Port) { $argv += @('--port', $Port) }
if ($Command) { $argv += $Command }
if ($Rest) { $argv += $Rest }

& $venvPy @argv
exit $LASTEXITCODE
