#!/usr/bin/env python3
"""Package a reviewed static web flasher without overwriting older deliveries."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zipfile


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_site(site):
    manifest = json.loads((site / 'manifest.json').read_text())
    expected = {
        'schemaVersion': 1, 'board': 'FD21C RevC4.6',
        'chip': 'CH32V305RBT6', 'flashAddress': 0, 'flashCapacity': 131072,
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise ValueError(f'Invalid manifest field {key}: {manifest.get(key)!r}')
    version = manifest.get('version', '')
    if len(version.split('.')) != 3 or not all(part.isdigit() for part in version.split('.')):
        raise ValueError('Invalid firmware version')
    filename = f'firmware/fd21c-revc4.6-v{version}.bin'
    if manifest.get('filename') != filename:
        raise ValueError('Invalid firmware path')
    binary = site / filename
    size = binary.stat().st_size
    if not 8 <= size <= 131072 or size != manifest.get('size'):
        raise ValueError('BIN size does not match manifest / flash limit')
    if sha256(binary) != manifest.get('sha256'):
        raise ValueError('BIN SHA-256 does not match manifest')
    return manifest


def main():
    firmware_root = Path(__file__).resolve().parents[1]
    workspace = firmware_root.parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=firmware_root / 'web-flasher')
    parser.add_argument('--output', type=Path,
                        default=workspace / 'deliverables/FD21C-RevC4.6-WebFlasher-v0.1.1')
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    archive = Path(str(output) + '.zip')
    archive_hash = Path(str(archive) + '.sha256')
    if any(path.exists() for path in (output, archive, archive_hash)):
        parser.error('Delivery already exists; choose a new --output path')
    if output == source or source in output.parents:
        parser.error('--output must be outside the source directory')
    for name in ('index.html', 'style.css', 'app.js', 'isp.js', 'release.js',
                 'manifest.json', 'package.json', 'README.md', 'Validation/report.md'):
        if not (source / name).is_file():
            parser.error(f'Missing reviewed input: {source / name}')
    manifest = validate_site(source)
    shutil.copytree(source, output, ignore=shutil.ignore_patterns(
        '.git', 'node_modules', '__pycache__', '*.pyc', '.DS_Store', 'MANIFEST-SHA256.txt'))
    validate_site(output)
    paths = sorted(path for path in output.rglob('*') if path.is_file())
    hashes = {path.relative_to(output).as_posix(): sha256(path) for path in paths}
    (output / 'MANIFEST-SHA256.txt').write_text(''.join(
        f'{digest}  {name}\n' for name, digest in hashes.items()))
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for path in sorted(output.rglob('*')):
            if path.is_file():
                target.write(path, f'{output.name}/{path.relative_to(output).as_posix()}')
    with zipfile.ZipFile(archive) as target:
        if target.testzip() is not None:
            raise RuntimeError('ZIP CRC verification failed')
        for name, digest in hashes.items():
            if hashlib.sha256(target.read(f'{output.name}/{name}')).hexdigest() != digest:
                raise RuntimeError(f'ZIP content differs from delivered file: {name}')
        archived_manifest = target.read(f'{output.name}/MANIFEST-SHA256.txt')
        if archived_manifest != (output / 'MANIFEST-SHA256.txt').read_bytes():
            raise RuntimeError('ZIP manifest differs from delivered manifest')
    digest = sha256(archive)
    archive_hash.write_text(f'{digest}  {archive.name}\n')
    print(json.dumps({
        'directory': str(output), 'zip': str(archive), 'sha256': digest,
        'files': len(hashes) + 1, 'firmwareVersion': manifest['version'],
        'firmwareSHA256': manifest['sha256'], 'hardwareValidated': False,
    }, indent=2))


if __name__ == '__main__':
    main()
