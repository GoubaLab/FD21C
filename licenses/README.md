# 许可范围与第三方来源

Copyright 2026 FD21C contributors

除另附 LICENSE / NOTICE 的第三方内容外，本仓库自有内容采用按内容分层的开放许可：

| 内容 | 许可 |
|---|---|
| 软件：`firmware/revc4.6/`（`vendor/wch/` 除外）、`host/`、`dev/`（`dev/packages/` 除外）、`web/`（`web/flash/` 除外）、`web-control/`、`examples/`、`scripts/`、`automation-scripts/`、`Binaries/`、根目录脚本与测试 | Apache-2.0，见 [LICENSE](../LICENSE) 与 [Apache-2.0.txt](Apache-2.0.txt) |
| Web Flasher：`web/flash/` 与 `web-flasher/` 整个目录 | GPL-2.0-only，见 [web/flash/LICENSE](../web/flash/LICENSE) 与 [web-flasher/LICENSE](../web-flasher/LICENSE) |
| 硬件设计：`hardware/`（KiCad 官方库内容见下） | CERN-OHL-P-2.0，见 [CERN-OHL-P-2.0.txt](CERN-OHL-P-2.0.txt) |
| 文档、说明与图片：`README.md`、`AGENTS.md`、`guide/`、`docs/`、`docs-site/`、`dev/*.md`、`使用说明书.md`、`ARCHITECTURE_FOR_AI.md`、硬件说明及其他非代码说明 | CC-BY-4.0，见 [CC-BY-4.0.txt](CC-BY-4.0.txt) |

文档中的命令与代码示例按 Apache-2.0 授权。以上项目许可只适用于项目贡献者有权授权的部分，不改变第三方的版权和许可。

## 第三方与例外

- **Web Flasher / wchisp**：`web/flash/isp.js` 与 `web-flasher/isp.js` 是 [ch32-rs/wchisp](https://github.com/ch32-rs/wchisp)（固定提交 `f51b1ce729d1b3e85e3756ce41c1fb29f1a39dd8`，GPL-2.0-only）的适配。`web/flash/` 和 `web-flasher/` 两个目录均按 GPL-2.0-only 分发，许可文本分别为 [web/flash/LICENSE](../web/flash/LICENSE) 与 [web-flasher/LICENSE](../web-flasher/LICENSE)，来源与改动见 [web/flash/SOURCES.md](../web/flash/SOURCES.md) 与 [web-flasher/SOURCES.md](../web-flasher/SOURCES.md)。
- **WCH SDK**：`firmware/revc4.6/vendor/wch/` 保持上游文件原样（98 个文件），上游提交和文件清单见 [SOURCE_MANIFEST.json](../firmware/revc4.6/vendor/wch/SOURCE_MANIFEST.json)，版权与用途声明见 [NOTICE.md](../firmware/revc4.6/vendor/wch/NOTICE.md)。该目录不适用本项目许可，仅用于匹配的沁恒微控制器。
- **KiCad 官方库**：`hardware/KiCad/models/kicad/` 下的 3D 模型以及任何源自 KiCad 官方库的封装、符号内容，按 CC-BY-SA 4.0 并适用 KiCad Libraries License 的例外，见 [KiCad-Libraries-License-and-Exception.md](KiCad-Libraries-License-and-Exception.md) 与 [CC-BY-SA-4.0.txt](CC-BY-SA-4.0.txt)。具体来源见 [hardware/3D/3d-model-bindings.json](../hardware/3D/3d-model-bindings.json) 和 [hardware/KiCad/models/README.md](../hardware/KiCad/models/README.md)。该例外不免除对 KiCad 库文件本身的署名与同等方式共享要求。
- **随包 Python wheel**：`dev/packages/` 中的 pySerial 3.5、Facedancer 和 pyUSB 保留各自原许可。pySerial 的 BSD-3-Clause 文本在 [pyserial-BSD-3-Clause.txt](pyserial-BSD-3-Clause.txt)；Facedancer 与 pyUSB 的许可文本在各自 wheel 内。上游分别为 <https://github.com/pyserial/pyserial/tree/v3.5>、<https://github.com/greatscottgadgets/facedancer> 和 <https://github.com/pyusb/pyusb>。可选依赖按实际安装版本的许可证使用。
- **本目录的许可文本**：`licenses/` 下的许可证文本与第三方声明属于各自权利人，不按项目许可再授权。
- **未随包分发**：WCH 工具链、系统驱动、WCHISPTool 等工具不包含在本仓库中。

仅在有权操作的设备上进行开发和检查。售后资料发送前删除完整 UID、主机路径、密钥及业务数据。默认本地工具无需任何 API 密钥。
