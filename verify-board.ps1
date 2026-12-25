# FD21C 一键开箱验板 / Windows
# 对应 verify-board.sh（scripts\verify_board.py）。用法： .\verify-board.ps1 [-Port COM5]
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new() } catch {}

$Root   = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    Write-Error '未找到 .venv，请先运行 .\setup.ps1。'
    exit 1
}

$argv = @((Join-Path $Root 'scripts\verify_board.py'), '--python', $venvPy)
if ($Rest) { $argv += $Rest }

& $venvPy @argv
exit $LASTEXITCODE
