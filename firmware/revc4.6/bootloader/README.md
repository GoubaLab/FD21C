# CONTROL 常驻升级引导程序

配套 FD21C RevC4.6 / CH32V305RBT6。出货板已预装。仅在空板首次安装或明确需要完整救援时，按手册连接 CONTROL 供电，再用 TARGET ROM ISP 写入量产 factory-install 文件。日常使用和单线升级只需连接 CONTROL。网页使用115200 8N1和DTR复位，驱动不支持时手动按RESET，无须BOOT。协议见 [control-update-protocol.md](../../../dev/control-update-protocol.md)。

引导程序占前16KiB；应用在物理0x08004000，容量108KiB；最后4KiB保存提交元数据。只写应用和元数据区域，不改option bytes。BEGIN先使元数据失效，再擦应用；COMMIT从Flash核对完整CRC，并最后写提交标记。中断后仍可通过CONTROL重新下载，没有旧版回滚。boot本身需要升级或救援时，重新走TARGET完整安装。

从固件根目录构建和验证：

```sh
make MODE=unified LAYOUT=iap all
make -C bootloader all
python3 scripts/package_control_update.py
sh bootloader/tests/run.sh
sh bootloader/tests/run_integration.sh
```

`tests/run.sh`通过模拟Flash、逐半字编程和逐页擦除测试实际C状态机；`run_integration.sh`将实际网页SerialUpdater连到同一C解析器和状态机，使用客户包内锁定的量产 BIN。两者用系统 C 编译器及 ASan/UBSan，跨语言测试另需Node。模拟不包含USB串口驱动、真实Flash电压跌落或芯片中断上下文；实板步骤见 根目录图解手册。

在ACK无法发完时复位下载器，丢弃残留串口帧；网页不重发写入命令，需重新连接开始新会话。RUN回包完整排空后，使用原厂软件中断入口跳转到应用startup，由应用重建sp/gp/mtvec及板级状态。
