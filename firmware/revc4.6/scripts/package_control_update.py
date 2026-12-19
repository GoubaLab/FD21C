"""Developer build only. Never overwrite the customer firmware."""
import binascii
import hashlib
from pathlib import Path
import struct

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


def main():
    root = Path(__file__).resolve().parents[1]
    dest = root / 'build' / 'development'
    dest.mkdir(parents=True, exist_ok=True)
    boot_prefix = root / 'build/control-boot/fd21c-control-boot'
    app_prefix = root / 'build/iap-app/fd21c-revc4.6'
    def load(prefix, start, capacity):
        data = Path(str(prefix)+'.bin').read_bytes()
        check_elf_binary(Path(str(prefix)+'.elf'), data, start, capacity)
        return data
    boot=load(boot_prefix,0,BOOT_CAPACITY)
    app=load(app_prefix,APP_ADDRESS,APP_CAPACITY)
    install=combine(boot,app)
    for name, data in [('development-install.bin', install), ('development-app.bin', app)]:
        (dest / name).write_bytes(data)
        print(sha256(data),name)
    print('Developer build only. No hardware access.')

if __name__=='__main__':
    main()
