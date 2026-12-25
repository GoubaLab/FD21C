# FD21C 设备侧 Fuzz 封装 / Windows
# 对应 scripts\fuzz_run.py。用法： .\run-fuzz.ps1 -Port COM5 [-Cases 15]
# -Rest 之后的参数原样透传给 fuzz_run.py，例如： .\run-fuzz.ps1 -Port COM5 -Base hid -Rest --seed 7
param(
    [Parameter(Mandatory = $true)][string]$Port,
    [int]$Cases = 15,
    [string]$Base,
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

$argv = @((Join-Path $Root 'scripts\fuzz_run.py'), '--port', $Port, '--cases', $Cases, '--python', $venvPy)
if ($Base) { $argv += @('--base', $Base) }
if ($Rest) { $argv += $Rest }

& $venvPy @argv
exit $LASTEXITCODE
