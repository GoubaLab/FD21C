# FD21C RevC4.6 Windows setup / Windows 初始化
# PowerShell 对应 setup.sh：建 .venv、离线装随包 wheel、让 fd21c 可导入、列串口。
# 用法：在包根目录执行  .\setup.ps1   （或双击 setup.cmd）
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new() } catch {}

$Root = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
Set-Location $Root

function Resolve-Python {
    # 优先 py -3，其次 python / python3；要求 >= 3.10
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue)      { $candidates += ,@('py',      @('-3')) }
    if (Get-Command python -ErrorAction SilentlyContinue)  { $candidates += ,@('python',  @()) }
    if (Get-Command python3 -ErrorAction SilentlyContinue) { $candidates += ,@('python3', @()) }
    foreach ($c in $candidates) {
        $exe = $c[0]; $pre = $c[1]
        try {
            $probe = & $exe @pre -c "import sys; print('%d.%d' % sys.version_info[:2]); sys.exit(0 if sys.version_info[:2] >= (3,10) else 2)"
            if ($LASTEXITCODE -eq 0) { return [pscustomobject]@{ Exe = $exe; Pre = $pre; Ver = ($probe | Select-Object -Last 1) } }
        } catch { }
    }
    return $null
}

Write-Host '== 检查 Python 3.10+ =='
$py = Resolve-Python
if (-not $py) {
    Write-Error '未找到 Python 3.10+。请安装 Python 3.11 x64（勾选 Add Python to PATH），然后重试。'
    exit 1
}
Write-Host ("找到 Python {0}（{1}）" -f $py.Ver, $py.Exe)

$venv   = Join-Path $Root '.venv'
$venvPy = Join-Path $venv 'Scripts\python.exe'
Write-Host '== 创建虚拟环境 .venv =='
if (-not (Test-Path $venvPy)) {
    & $py.Exe @($py.Pre) -m venv $venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { Write-Error '创建 .venv 失败。'; exit 1 }
} else {
    Write-Host '.venv 已存在，跳过创建。'
}

Write-Host '== 升级 pip（可跳过联网失败） =='
& $venvPy -m pip install --upgrade pip 2>&1 | Out-Null

$wheels = Join-Path $Root 'dev\packages'
Write-Host '== 离线安装核心依赖 pySerial（随包 wheel） =='
& $venvPy -m pip install --no-index --find-links $wheels pyserial
if ($LASTEXITCODE -ne 0) {
    Write-Error '安装 pyserial 失败。请确认已完整解压 dev\packages\ 中的 wheel。'
    exit 1
}

Write-Host '== 让 fd21c / inspection 可被 .venv 导入 =='
# 先尝试 editable 安装（与 setup.sh 一致，会生成 fd21c 命令）；
# 联网或构建后端缺失时自动改用 .pth 离线方式，核心控制台一样可用。
$installed = $false
try {
    & $venvPy -m pip install -e (Join-Path $Root 'host')
    if ($LASTEXITCODE -eq 0) { $installed = $true }
} catch { }
if (-not $installed) {
    Write-Host '   editable 安装不可用（可能离线），改用 .pth 指向 host\。'
    $site = & $venvPy -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
    $pth  = Join-Path ($site.Trim()) 'fd21c-host.pth'
    [IO.File]::WriteAllText($pth, (Join-Path $Root 'host'), (New-Object Text.UTF8Encoding $false))
    Write-Host ("   已写入 {0}" -f $pth)
}

Write-Host '== 可选：设备仿真依赖 facedancer（需联网装传递依赖） =='
try {
    & $venvPy -m pip install --find-links $wheels facedancer
    if ($LASTEXITCODE -ne 0) { throw 'pip returned non-zero' }
    Write-Host '   facedancer 已安装。'
} catch {
    Write-Warning '   facedancer 未安装（装它的传递依赖需要联网）。核心控制台、诊断与 Fuzz 报告不受影响；设备仿真需要时再联网安装。'
}

Write-Host '== 自检：列出串口 =='
try { & $venvPy -m fd21c.cli list } catch { Write-Warning '列串口失败，稍后可单独运行 .\run-cli.ps1 -Command list' }

Write-Host ''
Write-Host '初始化完成。下一步：'
Write-Host '  1) 安装 CH341 串口驱动（插入 CONTROL 后设备管理器出现 USB-SERIAL CH341A (COMx)）'
Write-Host '  2) 启动完整控制台（8713）： .\serve-control.ps1    或双击 serve-control.cmd'
Write-Host '  3) 启动网页烧录 / 免驱体检（8712）： .\serve-web.ps1'
