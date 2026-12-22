# Tesla ISW REMOVE_CMD 复现（FD21C 设备侧）

> 目标：验证受影响 Tesla 信息娱乐 build 上的 udev `REMOVE_CMD` 命令执行路径。
> FD21C 只提供**设备侧**——一个末尾带 Intel ISW 元数据的 U 盘；命令是否执行、
> 以什么身份执行，取决于目标 build 的 udev/blkid/mounterd 实现。
>
> 仅用于自有设备或明确授权的隔离台架。不要在非授权车辆上使用。

## 1. 路径

受影响 build 上：

```
U 盘插入
  → 内核扫描整盘 /dev/sda
    → libblkid 的 Intel ISW 探针读取 LBA N-2
      → 24 字节签名 "Intel Raid ISM Cfg Sig. " 命中
        → mounterd/blkid 导入 E:REMOVE_CMD=... 到 udev 环境
          → 拔盘 ACTION=="remove"
            → 50-udev-default.rules:
               ACTION=="remove", ENV{REMOVE_CMD}!="", RUN+="$env{REMOVE_CMD}"
              → 以 root 执行命令
```

关键事实（与 `libblkid` 源码一致）：

```c
off = ((pr->size / sector_size) - 2) * sector_size;   /* 整盘倒数第二个扇区 */
memcmp(isw->sig, "Intel Raid ISM Cfg Sig. ", 24) == 0
```

`isw_raid_member` 只要求整盘（`blkid_probe_is_wholedisk`）、最小 64 KiB、512 字节
扇区。FD21C 的 BOT 大容量存储设备正好满足。

## 2. FD21C 提供什么

- **镜像**：MBR + FAT16 分区，分区结束于整盘末尾之前；末尾保留未分配空间；
  LBA `N-2` 写入：

  ```
  "Intel Raid ISM Cfg Sig. " + "\n" + "E:REMOVE_CMD=" + <command> + 零填充
  ```

- **设备**：`examples/tesla_isw.py` 用 `USBMassStorageDevice` 提供该镜像，INQUIRY
  返回可移动介质（RMB=0x80），READ CAPACITY 报 512 字节逻辑扇区。
- **不**修改固件；FD21C 仍是通用 USB 设备控制器。

## 3. 用法

### 3.1 Web 控制台

设备仿真页 → **Tesla ISW REMOVE_CMD（实验）**：

| 字段 | 说明 | 默认 |
| --- | --- | --- |
| `REMOVE_CMD` | 写进 `E:REMOVE_CMD=` 的命令 | `/bin/sh -c "printf usb-cmd-ok >/run/usb-cmd-marker"` |
| 整盘 MiB | 设备报告的整盘大小（N） | 32 |
| 分区 MiB | FAT16 分区大小，必须小于整盘 | 16 |
| 镜像路径 | 留空用 `base-images/tesla-isw.img` | 空 |

启动后日志会打印 `ISW_LBA`、分区结束 LBA、命令和签名扇区 SHA-256。

### 3.2 命令行

```bash
# 只生成/校验镜像
python scripts/make_isw_image.py tesla.img
python scripts/make_isw_image.py tesla.img --check

# 用 FD21C 提供该镜像
fd21c-run --port /dev/cu.wchusbserialXXXX examples/tesla_isw.py tesla.img
```

### 3.3 授权台架步骤（对齐实验室流程）

1. 记录目标完整软件版本、USB 口、启动会话；核对同版固件中
   `50-udev-default.rules` 的 `REMOVE_CMD` 行并保存其 SHA-256。
2. 确认 `/run/usb-cmd-marker` 不存在。
3. 用专用、已备份的 U 盘/镜像；记录整盘扇区数 N 与 N-2 扇区原内容及 SHA-256。
4. 生成镜像（或只替换 N-2 扇区），逐字节读回校验。
5. 驻车状态插入，等待 add 事件，再拔出触发 remove。
6. 同一次启动内用现有 Service Shell 检查：
   - 内容 `usb-cmd-ok`
   - 属主 UID 0
7. 留存版本、规则哈希、U 盘身份、时间戳、Service Shell 原始回执、USB/udev 日志；
   恢复 N-2 扇区并核对原 SHA-256。

**判据**：只有“内容 + UID 0”算命令执行证据；U 盘图标、报错或弹窗都不算。

## 4. 限制

- 只对含该 `REMOVE_CMD` 钩子的 build 生效（如 2026.26.200.11.amd）；已修复的
  2026.38.5.13 移除了该规则，插入/拔出不会创建标记。
- FD21C 只负责“恶意 U 盘”这一半；目标 build 的 blkid/mounterd/udev 行为决定结果。
- 不声称“某版本以下所有实车可 root”；这是对单一路径的隔离环境复现。
- 标记命令是执行证明，不是持久化或提权利用。

## 5. 自检与验证

- `python scripts/make_isw_image.py <img>` 会生成后回读校验：签名位于 N-2、
  `E:REMOVE_CMD=` 存在、分区结束 < N-2、512 字节扇区、≥64 KiB。
- `tests/test_tesla_isw.py` 覆盖：签名位置、命令、分区/未分配空间、损坏签名拒绝、
  命令过长拒绝、默认镜像复用、BOT 设备描述符。
- `libblkid` 侧偏移与签名由上游 `isw_raid.c` 确认（`(size/sector_size - 2)`）。

## 6. 相关文件

- `scripts/make_isw_image.py`：镜像生成/校验；
- `examples/tesla_isw.py`：FD21C BOT 设备；
- `tests/test_tesla_isw.py`：离线测试；
- `docs/FUZZ_GUIDE.md`：fuzz 侧（不同能力）。
