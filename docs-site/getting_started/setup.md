# 环境启动与固件更新
> **语言 / Language:** 中文 · [English](setup.en.md)

FD21C RevC4.6 提供 macOS 与 Windows x64 离线交付包，并支持单线日常升级与首次恢复两种固件更新方式。

## 1. 启动本地控制台

- **macOS**：在 `FD21C-RevC4.6-macOS` 目录运行虚拟环境中的 `web-control/server.py`，浏览器访问本地控制台地址。
- **Windows**：在 `FD21C-RevC4.6-Windows-x64` 目录使用内置 Python 运行 `web-control/server.py`，浏览器访问本地控制台地址。
- 服务默认仅绑定本机回环地址，防止外部未授权访问。

## 2. CONTROL 单线日常升级（推荐）

1. 保持 **CONTROL** 口连接电脑，确认控制台右上角任务状态为 **空闲**；
2. 打开左侧 **`08 固件升级`**，选择 **`CONTROL 单线升级`** 模式；
3. 从列表选择固件（自动扫描本地编译目录与 `Binaries/`），或点击 **`导入本地 .bin`**；
4. 点击 **`连接设备`** → **`烧录并校验`**，自动完成校验与重启。

## 3. TARGET 首次安装与恢复

1. CONTROL 接供电，TARGET 接电脑，按住 `BOOT` 并按一下 `RESET` 进入芯片原厂 USB ISP 模式；
2. 在浏览器 **`08 固件升级 → TARGET 首次安装 / 救援`** 完成写入，或使用内置 `scripts/isp_flash.py` 工具；
3. 完成后松开 `BOOT` 再按一次 `RESET` 即可启动正常固件。
