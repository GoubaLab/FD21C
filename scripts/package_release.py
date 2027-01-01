#!/usr/bin/env python3
"""Package the already tested firmware; refuse to overwrite an existing release."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import zipfile


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(stream.read()).hexdigest()


def main():
    source = Path(__file__).resolve().parents[1]
    workspace = source.parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=workspace / 'deliverables/FD21C-RevC4.6-Firmware-v0.6.0')
    parser.add_argument('--validation', type=Path, default=workspace / 'build/firmware-c46/release-validation-v0.6.0')
    parser.add_argument('--verify-build', action='store_true', help='Rebuild packaged sources and compare BIN')
    args = parser.parse_args()
    out = args.output.resolve()
    # A versioned directory contains dots; append, never truncate a version suffix.
    archive = Path(str(out) + '.zip')
    if out.exists() or archive.exists():
        parser.error('Release already exists; use a new --output path')
    targets = (('unified', 'fw', 'fd21c-revc4.6'),)
    for mode, directory, name in targets:
        for suffix in ('bin', 'hex', 'elf', 'map', 'size.txt'):
            path = source / 'build' / directory / (name + '.' + suffix)
            if not path.is_file():
                parser.error(f'Missing build product: {path}')
    if not (args.validation / 'report.md').is_file():
        parser.error('Missing reviewed validation report')
    target_source = out / 'firmware/revc4.6'
    shutil.copytree(source, target_source, ignore=shutil.ignore_patterns(
        'build', '.venv', '.git', '__pycache__', '*.pyc', '*.egg-info', '.pytest_cache', '.DS_Store'))
    shutil.copytree(args.validation, out / 'Validation')
    (out / 'Binaries').mkdir()
    for mode, directory, name in targets:
        for suffix in ('bin', 'hex', 'elf', 'map', 'size.txt'):
            path = source / 'build' / directory / (name + '.' + suffix)
            shutil.copy2(path, out / 'Binaries' / path.name)
    (out / 'README.md').write_text('''# FD21C RevC4.6 固件 v0.6.0

- `Binaries/`：同一统一固件的BIN/HEX、调试ELF、链接map及内存用量。只需烧录一次，运行时识别新旧接口。
- `firmware/revc4.6/`：完整源码、固定WCH SDK、Facedancer后端/USBProxy/CLI/GUI、示例、测试与工具链下载校验说明。
- `Validation/`：本次最终构建和数字验证结果；尚未执行实板验收。
- `MANIFEST-SHA256.txt`：包内文件校验值。

先阅读 `firmware/revc4.6/README.md` 和 `firmware/revc4.6/docs/bring-up.md`。从本目录运行 `cd firmware/revc4.6` 后按说明安装虚拟环境与运行 `fd21c-run`。预编译固件对应冻结RevC4.6，不修改PCB、Gerber或外壳；不适用于旧版引脚。

统一固件：烧录 `fd21c-revc4.6.bin`。默认115200，旧工具按原来的BACKEND=goodfet及GOODFET串口设置；现代v0.6上位机自动识别并协商921600，正常退出回默认。旧脚本使用独立的固定2.9环境，详见docs/legacy-compatibility.md。切换原版脚本和USBProxy不需要重新烧录。

异常强退/握手失败后，先保持串口无数据至少5秒再重试，必要时RESET；正常现代工具close自动release。只运行一个占用CONTROL的工具。精确协议与限制见docs/unified-protocol.md。

v0.6新增通用请求JSONL日志、未处理请求提示、CLI/GUI显式恢复及固件TX背压过渡超时修复；保留v0.5性能工具和复合设备示例。日志与恢复步骤见docs/platform-debugging.md。默认速率仍921600，高速档须实测。

USBProxy接线：真实设备接控制电脑，CONTROL接同一控制电脑，TARGET接目标主机。先用fd21c-proxy --dry-run检查指定设备，详见docs/usbproxy.md。

CONTROL供电及串口控制；TARGET用于USB设备仿真和厂家ROM USB ISP。按住BOOT、复位后进入厂家下载器。无实物枚举、功耗、时钟测量记录，不把软件测试当作样机已通过。
''', encoding='utf-8')
    if args.verify_build:
        compiler = workspace / 'tools/riscv-c46/riscv-wch-gcc/bin/riscv32-wch-elf-'
        records = []
        for mode, directory, name in targets:
            check_build = workspace / 'build/firmware-c46/packaged-build-v0.6.0' / mode
            command = ['make', '-C', str(target_source), f'CROSS_COMPILE={compiler}',
                       f'MODE={mode}', f'BUILD={check_build}', '-j4', 'all']
            run = subprocess.run(command, capture_output=True, text=True,
                                 encoding='utf-8', errors='replace', timeout=120)
            (out / f'Validation/packaged-build-{mode}.log').write_text(run.stdout + run.stderr, encoding='utf-8')
            if run.returncode:
                raise RuntimeError(f'Packaged {mode} source build failed; see packaged-build-{mode}.log')
            built = check_build / (name + '.bin')
            supplied = out / 'Binaries' / (name + '.bin')
            if sha256(built) != sha256(supplied):
                raise RuntimeError(f'Packaged {mode} source BIN differs from supplied BIN')
            records.append({'mode': mode, 'sha256': sha256(built), 'identical': True})
        (out / 'Validation/packaged-build.json').write_text(json.dumps({
            'passed': True, 'scope': 'Fresh compile of copied release sources; BIN byte-for-byte equality',
            'images': records}, indent=2) + '\n')
    files = sorted(p for p in out.rglob('*') if p.is_file())
    manifest = '\n'.join(f'{sha256(p)}  {p.relative_to(out).as_posix()}' for p in files) + '\n'
    (out / 'MANIFEST-SHA256.txt').write_text(manifest)
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(out.rglob('*')):
            if p.is_file(): z.write(p, f'{out.name}/{p.relative_to(out).as_posix()}')
    with zipfile.ZipFile(archive) as z:
        bad = z.testzip()
        if bad: raise RuntimeError(f'ZIP CRC failed: {bad}')
    (Path(str(archive) + '.sha256')).write_text(f'{sha256(archive)}  {archive.name}\n')
    print(json.dumps({'directory': str(out), 'zip': str(archive), 'bytes': archive.stat().st_size,
                      'sha256': sha256(archive), 'files': len(files)+1}, indent=2))


if __name__ == '__main__':
    main()
