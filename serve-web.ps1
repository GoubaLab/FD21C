# FD21C 网页烧录 / 免驱体检（8712）启动脚本 / Windows
# 对应 serve-web.sh：用标准库 http.server 托管 web-flasher。用法： .\serve-web.ps1 [-Port 8712]
param([int]$Port = 8712)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new() } catch {}

$Root = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }

# http.server 只用标准库：优先用 .venv，没有就用系统 Python。
$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (Test-Path $venvPy) {
    $py = $venvPy; $pyArgs = @()
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $py = 'py'; $pyArgs = @('-3')
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $py = 'python'; $pyArgs = @()
} else {
    Write-Error '未找到 Python。请先安装 Python 3.10+，或运行 .\setup.ps1。'
    exit 1
}

$url = "http://127.0.0.1:$Port/"
Write-Host "启动 FD21C 网页工具台（烧录 / 免驱体检）：$url"
Write-Host '提示：请使用桌面版 Chrome 或 Edge 打开（Safari 不支持 Web Serial / WebUSB）。'
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 1; Start-Process $u } -ArgumentList $url | Out-Null
& $py @pyArgs -m http.server $Port --bind 127.0.0.1 --directory (Join-Path $Root 'web-flasher')
exit $LASTEXITCODE
