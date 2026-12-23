# 硬件边界、控制协议与 FAQ

> **语言 / Language:** 中文 · [English](protocol_and_faq.en.md)

## 控制协议与固件分区

- **双区 IAP 布局**：
  - `0x08000000`：常驻 CONTROL IAP 引导程序（负责 DTR 复位检测、1.5 秒握手窗口、固件校验与跳转）；
  - `0x08004000`：主应用固件区（`fd21c-revc4.6.bin`）。
- **串口链路**：CONTROL 默认 921600 bps，带帧校验与 5 秒看门狗超时保护；挂起恢复后自动重建会话。

## 常见问题排查（FAQ）

### 1. 预检失败：TARGET 主机当前不枚举
- 确认 TARGET 使用的是**数据线**（非纯充电线），且被测手机/电脑处于**亮屏解锁**状态；
- 若上一轮测试导致目标 USB 端口挂起，拔插一次 TARGET 线或重启目标主机后再试。

### 2. 测手机时中途触发 `host-suspended` 暂停
- Android 手机在息屏锁屏或连续高频热插拔后，系统会自动关闭/挂起 OTG 端口；
- 建议在手机「开发者选项」中开启**保持唤醒**，并配合**无线 ADB**（`adb connect <IP>:<端口>`）实时查看 `adb logcat | grep -iE "usb|xhci|dwc3|UsbHostManager"`；
- 亮屏重插 TARGET 线后，直接在工作台点击 **`断点续跑`** 即可接着跑。

### 3. 为什么 USB GPS 模拟在手机地图上不生效？
- `gps_nmea.py` 是标准 CDC-ACM 串口 NMEA 数据源，PC/Linux/车机打开串口（9600 8N1）即可直接读取 `$GPRMC/$GPGGA`；
- **Android** 需配合第三方 USB GPS 模拟定位桥接 App 并在开发者选项中授权；
- **iOS (iPhone)** 不支持通过通用 USB 串口修改系统定位（外接硬件需苹果 MFi 认证芯片与 iAP2 协议；开发调试请改用 Xcode 或 `pymobiledevice3`）。

### 4. 如何将本文档发布到 ReadTheDocs？
1. 将仓库推送至 GitHub / GitLab；
2. 登录 [readthedocs.org](https://readthedocs.org/) 点击 **Import a Project** 选择该仓库；
3. ReadTheDocs 会自动识别根目录的 `.readthedocs.yaml` 并构建 `docs-site/`，几分钟内即可获得与 Facedancer 同款的在线文档站。
