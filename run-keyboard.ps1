# FD21C HID 键盘示例 / Windows
# 对应 examples\hid_keyboard.py。用法： .\run-keyboard.ps1 -Port COM5
# 需要设备仿真依赖 facedancer（见 setup.ps1 的可选安装）。
param([Parameter(Mandatory = $true)][string]$Port)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new() } catch {}

$Root   = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
$venvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    Write-Error '未找到 .venv，请先运行 .\setup.ps1。'
    exit 1
}

& $venvPy -m fd21c.runner --port $Port (Join-Path $Root 'examples\hid_keyboard.py')
exit $LASTEXITCODE
