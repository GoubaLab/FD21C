#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# 教学示例 01：最小 Bulk 回显设备（逐段注释，边读边学）
# Tutorial example 01: a minimal bulk echo device, commented section by section.
#
# 运行 / Run:
#   python3 -m fd21c.runner --port <CONTROL> examples/tutorial/01_bulk_echo.py
#   Windows:  python -m fd21c.runner --port COM4 examples/tutorial/01_bulk_echo.py
#
# 作用 / What it does:
#   主机把一包数据写到 EP1 OUT，设备原样回显到 EP1 IN（OUT -> IN echo）。
#   The host writes a packet to EP1 OUT; the device echoes it back on EP1 IN.
#   这是最安全的实验设备：不冒充键盘、U 盘或任何真实外设。
#   This is the safest lab device: it impersonates no keyboard, disk, or real peripheral.

import os

# 从 facedancer 导入声明式积木：设备 / 配置 / 接口 / 端点，以及方向与传输类型等枚举。
# Import the declarative building blocks from facedancer: device / config / interface /
# endpoint, plus the direction and transfer-type enums.
from facedancer import (
    USBDevice, USBConfiguration, USBInterface, USBEndpoint,
    USBDirection, USBTransferType, DeviceSpeed,
    use_inner_classes_automatically, vendor_request_handler, to_device, main,
)


# @use_inner_classes_automatically 让下面用缩进写的内部类自动组装成描述符树，
# 不必手动把 Configuration / Interface / Endpoint 一个个 append 起来。
# @use_inner_classes_automatically wires the nested classes below into the descriptor
# tree automatically, so you don't append Configuration / Interface / Endpoint by hand.
@use_inner_classes_automatically
class BulkEcho(USBDevice):
    # 设备描述符：主机枚举时读到的身份。
    # Device descriptor: the identity the host reads during enumeration.
    vendor_id = 0x1209           # 0x1209 是 pid.codes 测试区段，不是量产分配的 VID。
    product_id = 0x0010          # 0x1209 is the pid.codes test range, not a production VID.
    manufacturer_string = "FD21C Lab"
    product_string = "FD21C Tutorial Bulk Echo"
    serial_number_string = "FD21C-TUT-ECHO-01"
    device_speed = DeviceSpeed.FULL   # RevC4.6 只支持全速 12 Mbps / RevC4.6 is full-speed 12 Mbps only.

    # 一个配置：整板由 CONTROL 口外部供电，TARGET 口只检测 VBUS，不输出 5V。
    # One configuration: the board is powered externally via CONTROL; TARGET only senses VBUS.
    class Configuration(USBConfiguration):
        number = 1
        self_powered = True              # 自供电 / self-powered
        supports_remote_wakeup = False   # 本板无远程唤醒硬件 / no remote-wakeup hardware here
        max_power = 2                    # 声明 2 mA 预算，实测仍待板上确认。
                                         # declares a 2 mA budget; still awaits board measurement.

        # 一个接口：class_number=0xFF 表示厂商自定义（非 HID/CDC/MSC 标准类）。
        # One interface: class_number=0xFF means vendor-specific (not a standard HID/CDC/MSC class).
        class Interface(USBInterface):
            number = 0
            class_number = 0xFF

            # EP1 IN：设备 -> 主机方向，Bulk 传输，全速下每包最多 64 字节。
            # EP1 IN: device -> host direction, bulk transfer, max 64 bytes/packet at full speed.
            class EpIn(USBEndpoint):
                number = 1
                direction = USBDirection.IN
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

            # EP1 OUT：主机 -> 设备方向。收到数据时触发 handle_data_received。
            # EP1 OUT: host -> device direction. Incoming data fires handle_data_received.
            class EpOut(USBEndpoint):
                number = 1
                direction = USBDirection.OUT
                transfer_type = USBTransferType.BULK
                max_packet_size = 64

                # 回调：把收到的每一包原样 send() 回 EP1 IN（端点号 1）。
                # Callback: send() each received packet straight back out on EP1 IN (endpoint 1).
                def handle_data_received(self, data):
                    self.get_device().send(1, bytes(data))

    # 一个厂商控制请求（bRequest=0x40，IN 方向）：主机可以借它查询设备身份字符串。
    # A vendor control request (bRequest=0x40, IN direction): the host can query an identity string.
    # @to_device 表示这个请求发给设备本身，而不是某个接口。
    # @to_device means the request is addressed to the device itself, not to an interface.
    @vendor_request_handler(number=0x40, direction=USBDirection.IN)
    @to_device
    def identify(self, request):
        # 参数化约定：统一用 FD21C_* 环境变量读取参数，日后零改动接入 Web 控制台。
        # Parameterization convention: read params from FD21C_* env vars so the Web Console can
        # drive the same script with zero code changes.
        text = os.environ.get("FD21C_REPLY", "FD21C-ECHO-OK").encode("ascii")
        # request.length 是主机请求的字节数（wLength）；回复不能超过它。
        # request.length is how many bytes the host asked for (wLength); never reply with more.
        request.reply(text[:request.length])


# runner 以 __main__ 执行本文件；main() 启动枚举并进入事件循环，Ctrl+C 结束。
# The runner executes this file as __main__; main() starts enumeration and the event loop,
# and Ctrl+C stops it.
if __name__ == "__main__":
    # 只做被动响应（回显 + 控制请求），所以把设备类直接交给 main() 即可。
    # Purely reactive (echo + control request), so just hand the device class to main().
    main(BulkEcho)
