#!/usr/bin/env python3
"""Prepare CONTROL images, then optionally package reviewed v0.7.0 artifacts.

Default mode creates build/control-update and refreshes web assets only.
--deliver requires a completed review report and refuses existing release paths.
"""
import argparse
import binascii
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import zipfile

VERSION = '0.8.0'
APP_ADDRESS = 0x08004000
APP_OFFSET = 0x4000
APP_CAPACITY = 0x1b000
META_OFFSET = 0x1f000
META_SIZE = 32
CAPACITY = 128 * 1024
BOARD = 0xc4063050
BOOT_CAPACITY = 16 * 1024


def crc32(data):
    return binascii.crc32(data) & 0xffffffff


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def metadata(app):
    if not 8 <= len(app) <= APP_CAPACITY:
        raise ValueError('Application length is outside the 108KiB partition')
    prefix = struct.pack('<6I', 0x50414446, 1, len(app), crc32(app), BOARD, APP_ADDRESS)
    return prefix + struct.pack('<2I', crc32(prefix), 0x54494d43)


def validate_install(image, boot, app):
    if not 8 <= len(boot) <= BOOT_CAPACITY or not 8 <= len(app) <= APP_CAPACITY:
        raise ValueError('Boot/application length is invalid')
    if len(image) != META_OFFSET + META_SIZE:
        raise ValueError('Full installation image is truncated or oversized')
    if image[:len(boot)] != boot or image[APP_OFFSET:APP_OFFSET + len(app)] != app:
        raise ValueError('Boot/application data is at the wrong offset')
    if image[len(boot):APP_OFFSET] != b'\xff' * (APP_OFFSET - len(boot)):
        raise ValueError('Boot partition padding differs from 0xff')
    if image[APP_OFFSET + len(app):META_OFFSET] != b'\xff' * (META_OFFSET - APP_OFFSET - len(app)):
        raise ValueError('Application partition padding differs from 0xff')
    if image[META_OFFSET:] != metadata(app):
        raise ValueError('Metadata board/address/length/CRC/commit mismatch')


def combine(boot, app):
    meta = metadata(app)
    if not 8 <= len(boot) <= BOOT_CAPACITY:
        raise ValueError('Bootloader does not fit its 16KiB partition')
    image = bytearray(b'\xff' * (META_OFFSET + META_SIZE))
    image[:len(boot)] = boot
    image[APP_OFFSET:APP_OFFSET + len(app)] = app
    image[META_OFFSET:] = meta
    validate_install(image, boot, app)
    return bytes(image)


def check_elf_binary(elf_path, binary, start, capacity):
    """Verify ELF32/RISC-V entry and every loadable byte, including data LMA."""
    raw = elf_path.read_bytes()
    if len(raw) < 52 or raw[:7] != b'\x7fELF\x01\x01\x01':
        raise ValueError(f'Not ELF32 little-endian: {elf_path}')
    header = struct.unpack_from('<16sHHIIIIIHHHHHH', raw)
    if header[1] != 2 or header[2] != 243 or header[4] != start or header[9] < 32:
        raise ValueError(f'Wrong ELF machine/type/entry: {elf_path}')
    segments = []
    for index in range(header[10]):
        location = header[5] + header[9] * index
        if location + 32 > len(raw):
            raise ValueError('Truncated ELF program headers')
        kind, offset, _vma, physical, filesz, _memsz, _flags, _align = struct.unpack_from('<8I', raw, location)
        if kind != 1 or not filesz:
            continue
        if physical < start or physical + filesz > start + capacity or offset + filesz > len(raw):
            raise ValueError('ELF loadable bytes lie outside their Flash partition')
        segments.append((physical - start, raw[offset:offset + filesz]))
    if not segments or min(position for position, _ in segments) != 0:
        raise ValueError('ELF is missing the entry segment')
    extent = max(position + len(data) for position, data in segments)
    if extent != len(binary):
        raise ValueError('ELF and BIN lengths differ')
    # objcopy binary gaps default to zero. All shipped byte ranges are checked.
    expected = bytearray(extent)
    occupied = bytearray(extent)
    for position, data in segments:
        if any(occupied[position:position + len(data)]):
            raise ValueError('Overlapping ELF load segments')
        expected[position:position + len(data)] = data
        occupied[position:position + len(data)] = b'\x01' * len(data)
    if bytes(expected) != binary:
        raise ValueError('BIN is stale or differs from its ELF')


def manifest(role, image):
    update = role == 'update'
    return {
        'schemaVersion': 2, 'board': 'FD21C RevC4.6', 'chip': 'CH32V305RBT6',
        'version': VERSION, 'role': role,
        'filename': f'firmware/fd21c-revc4.6-v{VERSION}-{"app" if update else "install"}.bin',
        'flashAddress': APP_ADDRESS if update else 0,
        'flashCapacity': APP_CAPACITY if update else CAPACITY,
        'size': len(image), 'sha256': sha256(image), 'crc32': crc32(image),
        'minBootloaderProtocol': 1, 'hardwareValidated': False,
        'sourceRelease': f'FD21C-RevC4.6-Firmware-v{VERSION}',
    }


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def archive_directory(directory):
    files = sorted(path for path in directory.rglob('*') if path.is_file())
    hashes = {path.relative_to(directory).as_posix(): sha256(path.read_bytes()) for path in files}
    listing = ''.join(f'{digest}  {name}\n' for name, digest in hashes.items())
    (directory / 'MANIFEST-SHA256.txt').write_text(listing)
    archive = Path(str(directory) + '.zip')
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for path in sorted(directory.rglob('*')):
            if path.is_file(): target.write(path, f'{directory.name}/{path.relative_to(directory).as_posix()}')
    with zipfile.ZipFile(archive) as target:
        if target.testzip() is not None:
            raise ValueError('ZIP integrity check failed')
        for name, digest in hashes.items():
            if sha256(target.read(f'{directory.name}/{name}')) != digest:
                raise ValueError(f'ZIP contents differ: {name}')
        if target.read(f'{directory.name}/MANIFEST-SHA256.txt').decode() != listing:
            raise ValueError('ZIP manifest differs')
    digest = sha256(archive.read_bytes())
    Path(str(archive) + '.sha256').write_text(f'{digest}  {archive.name}\n')
    return {'directory': str(directory), 'zip': str(archive), 'sha256': digest}


def main():
    root = Path(__file__).resolve().parents[1]
    workspace = root.parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--boot-prefix', type=Path, default=root / 'build/control-boot/fd21c-control-boot')
    parser.add_argument('--app-prefix', type=Path, default=root / 'build/iap-app/fd21c-revc4.6')
    parser.add_argument('--deliver', action='store_true')
    parser.add_argument('--validation', type=Path, default=root / 'build/control-update/Validation')
    parser.add_argument('--firmware-output', type=Path, default=workspace / f'deliverables/FD21C-RevC4.6-Firmware-v{VERSION}')
    parser.add_argument('--web-output', type=Path, default=workspace / 'deliverables/FD21C-RevC4.6-WebFlasher-v0.2.1')
    args = parser.parse_args()
    destination = root / 'build/control-update'
    destination.mkdir(parents=True, exist_ok=True)
    if args.deliver:
        for path in (args.firmware_output, args.web_output):
            if any(p.exists() for p in (path, Path(str(path) + '.zip'), Path(str(path) + '.zip.sha256'))):
                parser.error(f'Refusing to overwrite release: {path}')
        for report in (args.validation / 'report.md', root / 'web-flasher/Validation/report.md'):
            if not report.is_file(): parser.error(f'Missing final validation report: {report}')
    if args.build:
        for label, command in (
            ('app', ['make', '-C', str(root), 'LAYOUT=iap', '-j4', 'all']),
            ('boot', ['make', '-C', str(root / 'bootloader'), '-j4', 'all']),
        ):
            run = subprocess.run(command, capture_output=True, text=True,
                                 encoding='utf-8', errors='replace')
            (destination / f'{label}-build.log').write_text(run.stdout + run.stderr, encoding='utf-8')
            if run.returncode: raise RuntimeError(f'{label} build failed; see {destination}')
    file_for = lambda prefix, suffix: Path(str(prefix) + '.' + suffix)
    boot = file_for(args.boot_prefix, 'bin').read_bytes()
    app = file_for(args.app_prefix, 'bin').read_bytes()
    check_elf_binary(file_for(args.boot_prefix, 'elf'), boot, 0, BOOT_CAPACITY)
    check_elf_binary(file_for(args.app_prefix, 'elf'), app, APP_ADDRESS, APP_CAPACITY)
    image = combine(boot, app)
    site = root / 'web-flasher'
    manifests = {}
    for role, data in (('install', image), ('update', app)):
        record = manifest(role, data)
        manifests[role] = record
        (site / record['filename']).write_bytes(data)
        write_json(site / f'{role}-manifest.json', record)
        (destination / Path(record['filename']).name).write_bytes(data)
    (destination / f'fd21c-revc4.6-v{VERSION}-boot.bin').write_bytes(boot)
    receipt = {
        'version': VERSION, 'bootBytes': len(boot), 'appBytes': len(app),
        'installationBytes': len(image), 'bootSHA256': sha256(boot),
        'metadataHex': image[META_OFFSET:].hex(), 'elfChecked': True,
        'layout': {'bootOffset': 0, 'appOffset': APP_OFFSET, 'appAddress': APP_ADDRESS,
                   'appCapacity': APP_CAPACITY, 'metadataOffset': META_OFFSET},
        'install': manifests['install'], 'update': manifests['update'],
        'hardwareValidated': False,
    }
    write_json(destination / 'image-layout.json', receipt)
    if args.deliver:
        out = args.firmware_output
        # Complete editable project, including tests and pinned WCH SDK.
        shutil.copytree(root, out / 'firmware/revc4.6', ignore=shutil.ignore_patterns(
            'build', '.venv', '.git', 'node_modules', '__pycache__', '*.pyc',
            '*.egg-info', '.pytest_cache', '.DS_Store'))
        shutil.copytree(args.validation, out / 'Validation')
        references = workspace / 'research/control-updater'
        if references.is_dir():
            shutil.copytree(references, out / 'research/control-updater')
        binary_dir = out / 'Binaries'
        binary_dir.mkdir()
        for p in destination.glob('*.bin'): shutil.copy2(p, binary_dir / p.name)
        for prefix, label in ((args.boot_prefix, 'boot'), (args.app_prefix, 'app')):
            for suffix in ('elf', 'hex', 'map', 'size.txt', 'disasm.txt'):
                p = file_for(prefix, suffix)
                if p.is_file(): shutil.copy2(p, binary_dir / f'fd21c-revc4.6-v{VERSION}-{label}.{suffix}')
        shutil.copy2(destination / 'image-layout.json', out / 'Validation/image-layout.json')
        for p in destination.glob('*-build.log'): shutil.copy2(p, out / 'Validation' / p.name)
        (out / 'README.md').write_text(f'''# FD21C RevC4.6 CONTROL 单线升级固件 v{VERSION}

首次安装：CONTROL接电脑供电，TARGET接电脑，按BOOT/RESET进入厂家ISP，只烧录 `Binaries/fd21c-revc4.6-v{VERSION}-install.bin`，起点为用户Flash零偏移。

后续升级：仅接CONTROL到电脑，在网页选择CONTROL单线升级，由DTR或手动RESET进入已安装的下载器；升级文件是 `Binaries/fd21c-revc4.6-v{VERSION}-app.bin`。不要把app文件通过ROM ISP从零地址烧录。

boot文件只用于检查与复现；完整install文件已包含boot/app/提交元数据。首次刷入与后续升级路径不同。失效应用可通过CONTROL重进下载模式恢复，但没有旧版自动回滚。

保留原有GoodFET和现代FD21C/USBProxy业务协议及主机工具。具体步骤和验证限制见源码下 `docs/control-update-protocol.md` 与 `web-flasher/README.md`。首板已实测 ROM ISP 烧录、CONTROL 握手与 TARGET 枚举；DTR 单线升级、断电恢复与浏览器流程仍未验收，边界见 Validation/report.md。

源码、固定SDK、测试、WebUSB/Web Serial静态页面、BIN/ELF/HEX/map和验证记录都在本包。`MANIFEST-SHA256.txt`绑定实际交付文件。
''', encoding='utf-8')
        shutil.copytree(site, args.web_output, ignore=shutil.ignore_patterns(
            '.git', 'node_modules', '__pycache__', '.DS_Store', 'MANIFEST-SHA256.txt'))
        receipt['deliveries'] = [archive_directory(out), archive_directory(args.web_output)]
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
