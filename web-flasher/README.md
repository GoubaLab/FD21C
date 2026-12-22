# FD21C RevC4.6 网页烧录 v0.2.0

本版提供 **CONTROL 单线升级** 与 **首次安装 / 救援（TARGET）** 两种方式，配套固件为 v0.8.0。CONTROL 直接接电脑，同时给整板供电和传输升级数据，无需专用电源。首次需通过 TARGET 安装包含引导程序的完整镜像；之后升级只插 CONTROL 一根线。

当前为工程预览。网页、协议及发布文件已完成软件验证，**尚未在 RevC4.6 实物上完成网页首刷、单线升级、DTR 复位、掉电恢复与应用运行验收**。真实浏览器外观和权限弹窗也未验收。首页保留冻结的 RevC4.6 / E2 外壳 CAD 预览，点击可看完整双视角图；图片不是实物照片。

## 本地运行

在工作区运行：

```sh
python3 -m http.server 8765 --bind 127.0.0.1 --directory firmware/revc4.6/web-flasher
```

在提供 Web Serial / WebUSB 的桌面 Chrome 或 Edge 打开 `http://localhost:8765/`。若使用 ZIP，先解压，在解压目录运行 `python3 -m http.server 8765 --bind 127.0.0.1`。不能直接双击 HTML；模块和固件加载需要 HTTP。Python 仅提供静态文件，设备通信由浏览器完成，无需烧录后台服务或 npm 运行依赖。

## 设备身份（WebUSB，免系统驱动）

页面下方“设备身份”区块直接用 WebUSB 打开 CONTROL 的 CH341 桥，不经过系统串口驱动：

- `ch341.js`：按 Linux `ch341.c` 的序列初始化 UART（版本 → SERIAL_INIT → 分频 → LCR 8N1 → modem）
- `fd21c.js`：FD21C 帧协议与 `INFO → LINK_OPEN → 切 921600 → LINK_CONFIRM → UID → RELEASE` 握手
- 读取结果：固件版本、板卡版本、芯片 96 位 UID、派生序列号 `FD21C-<UID>`

注意两点：

1. 这条路径与烧录流程相互独立，失败不会影响烧录状态。
2. 若其他程序（终端、`fd21c` 会话、或本页的烧录连接）正占用该串口，WebUSB 无法同时使用；先释放再连接。系统串口驱动已安装时通常仍可访问，只要没有进程持有端口。

## 首次安装 / 救援

适用于空白芯片、尚未安装 CONTROL 引导程序的旧固件，或需要重装引导程序时。

1. 选择“首次安装 / 救援（TARGET）”。CONTROL 与 TARGET 都接同一台电脑：CONTROL 供电，TARGET 数据线传输完整安装镜像。TARGET 不能独立给整板供电。
2. 关闭占用设备的其他程序。按住 BOOT，按下并松开 RESET，再松开 BOOT，进入厂家 ROM ISP。
3. 点击“连接设备”，选择 TARGET 的 WCH USB ISP。连接只读取芯片信息；尚未擦写。
4. 核对板卡为 **FD21C RevC4.6**，勾选确认框，点击“烧录并校验”。完整安装镜像会覆盖引导区和原有应用。
5. 全部数据校验通过后，确认 BOOT 已松开，按 RESET。随后使用配套主机工具验证应用运行；以后升级选择 CONTROL 模式。

本模式使用 `install-manifest.json` 和 `firmware/fd21c-revc4.6-v0.8.0-install.bin`，BIN 为 **127,008 字节**，从用户 Flash 零偏移写入。它包含 boot、应用和提交元数据。网页 ROM 下载按 1 KiB 规则补齐至 **128,000 字节**，请求擦除 **126 KiB**，以 56 字节块写入、发送结束包，再逐块 VERIFY 全部补齐字节。

## 后续 CONTROL 单线升级

1. 仅将 CONTROL 用 USB 数据线连接电脑，退出占用该串口的主机工具；TARGET 无需连接。
2. 保持默认“CONTROL 单线升级”，点击“连接设备”，选择 CH341 串口。网页尝试通过 DTR 自动复位；连接失败时按一下 RESET 后重新连接。**不要按 BOOT**，BOOT 会进入厂家 ROM ISP。
3. 核对板卡并勾选确认框，点击“烧录并校验”。网页顺序擦除应用区、分块写入、请求设备重新计算 Flash CRC32，再提交应用元数据。
4. 提交成功后发送启动指令。若启动指令未确认，按 RESET 运行；网页不会把一次启动 ACK 表述为已完成应用功能验收。

本模式使用 `update-manifest.json` 和 `firmware/fd21c-revc4.6-v0.8.0-app.bin`，BIN 为 **19,432 字节**，链接地址为 **0x08004000**，应用容量为 **108 KiB**。CONTROL 引导程序保留在前 16 KiB，最后 4 KiB 保存提交元数据。**不能用厂家 ISP 从零地址烧录 app.bin，也不能把 install.bin 当作 CONTROL 应用升级文件。** 页面按角色、地址和容量阻止混用。

升级期间保持 CONTROL 连接。写入失败会停止并释放会话，不自动重发擦写命令。导出日志，按 RESET 后重新连接升级；未完成的应用不会启动，已安装的引导程序仍可用于恢复。未提供旧版自动回滚。若引导程序本身损坏，使用 TARGET 首次安装 / 救援重装。

## 系统与部署

- 页面要求安全上下文及 Web Crypto。CONTROL 模式检查 `navigator.serial`，TARGET 模式检查 `navigator.usb`。远程站点使用 HTTPS，本机使用 localhost。
- CONTROL 需要操作系统能识别 CH341 串口；网页按 115200、8N1、无 RTS/CTS 打开端口，并尝试 DTR=true 保持 100 ms 后置 false。驱动不支持 DTR 时需手动 RESET。Windows/macOS/Linux 的驱动和复位行为均待本板实测。
- Windows 的 TARGET ISP 设备可能需要绑定 WinUSB。应针对 VID `4348` 或 `1A86` / PID `55E0` 的 TARGET 下载设备处理，不能把 CONTROL 的 CH341 串口驱动改成 WinUSB。Linux 需要相应串口/USB设备访问权限；macOS 需要接口未被其他程序占用。
- 把整个目录部署到自有 HTTPS 静态主机；入口为 `index.html`，在顶层页面打开。两份清单、`firmware/`、JS/CSS 和 `assets/` 须一起部署。网页没有第三方脚本、CDN、遥测或跨站固件请求。
- 推荐响应头 `Permissions-Policy: usb=(self), serial=(self)`，清单及 BIN 使用 `Cache-Control: no-store`；页面同样以 no-store 请求，并拒绝重定向。SHA-256 和 CRC32 检测文件损坏与版本混搭，不提供发布者签名认证。

本任务没有发布公网网站或修改系统驱动。旧 `manifest.json` 与 v0.6.0 BIN 作为历史回归资源保留，v0.2.0 页面不再使用旧清单。

## 实现和验证

厂家 ISP 仅接受 CH32V305RBT6（chipID=0x50 / family=0x17），使用 USB configuration 1、interface 0、bulk endpoint 2 IN/OUT。不发送 WRITE_CONFIG、OTP、DataFlash 或解除保护命令；读写保护异常时停止。

CONTROL 使用本项目 FD 帧与升级协议，核对协议版本、board ID、nonce、Flash 布局、逐块偏移和应答 CRC。只有 HELLO 可重试；BEGIN、WRITE、COMMIT 均一问一答且不自动重试。COMMIT 必须返回正确的长度和 CRC32 才记为成功；此后的 RUN 错误不会撤销已提交成功这一事实。协议见 `../docs/control-update-protocol.md`。

```sh
cd firmware/revc4.6/web-flasher
npm test
```

Node 内置测试无需 `npm install`。当前 **86 项测试通过**，包括实际 v0.8.0 完整安装镜像的 ROM 模型烧录/校验、跨 64 KiB 地址和元数据尾段、CONTROL 串口流、错误处理、清单与 E2 图片检查。四个生产 JS 模块通过语法检查。详细记录见 `Validation/report.md`；协议出处与许可见 `SOURCES.md` / `LICENSE`。模拟边界测试不能代替实板或浏览器验收。

## 重新构建和打包

在工作区根目录执行以下命令，构建 boot 与应用、检查 ELF/BIN 一致性、生成完整安装镜像，并刷新网页双清单和固件：

```sh
python3 firmware/revc4.6/scripts/package_control_update.py --build
```

复核固件和网页验证记录后，以同一脚本打包：

```sh
python3 firmware/revc4.6/scripts/package_control_update.py --deliver
```

打包使用 `firmware/revc4.6/build/control-update/Validation/` 的固件验收记录与本目录网页验证记录，默认生成 `deliverables/FD21C-RevC4.6-Firmware-v0.8.0` 和 `deliverables/FD21C-RevC4.6-WebFlasher-v0.2.1` 及对应 ZIP。脚本拒绝覆盖已有目录/ZIP；替代输出路径可用 `--firmware-output` 与 `--web-output` 指定。发布前重新检查实际文件、测试记录与哈希属于同一版本。
