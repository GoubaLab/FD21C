# FD21C RevC4.6 完整 Web Control（8713）启动脚本 / Windows
# 对应 serve-control.sh。用法： .\serve-control.ps1 [-Port 8713]
param([int]$Port = 8713)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new() } catch {}

$Root   = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    Write-Error '未找到 .venv，请先运行 .\setup.ps1（或双击 setup.cmd）。'
    exit 1
}

Write-Host "FD21C 控制界面：http://127.0.0.1:$Port/"
Write-Host '按 Ctrl+C 停止服务器。'
& $venvPy (Join-Path $Root 'web-control\server.py') --port $Port
exit $LASTEXITCODE
