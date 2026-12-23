import {crc32} from './serial.js';
import { t } from './i18n.js';
// Firmware assets stay on the site's own origin. SHA-256 checks file integrity;
// it is not a signature or a substitute for trusting the site that serves it.
export const BOARD = 'FD21C RevC4.6';
export const FLASH_CAPACITY = 128 * 1024;

export function validateManifest(manifest, mode = 'update') {
  if (!['update', 'install'].includes(mode)) throw new Error(t('r.unknownMode'));
  const capacity = mode === 'install' ? FLASH_CAPACITY : 0x1b000;
  const address = mode === 'install' ? 0 : 0x08004000;
  if (!manifest || Array.isArray(manifest) || typeof manifest !== 'object') {
    throw new Error(t('r.manifestFormat'));
  }
  if (manifest.schemaVersion !== 2 || manifest.role !== mode || manifest.minBootloaderProtocol !== 1 || manifest.board !== BOARD ||
      manifest.chip !== 'CH32V305RBT6' || manifest.flashAddress !== address ||
      manifest.flashCapacity !== capacity) {
    throw new Error(t('r.manifestMismatch'));
  }
  if (typeof manifest.version !== 'string' ||
      !/^\d+\.\d+\.\d+$/.test(manifest.version) ||
      manifest.filename !== `firmware/fd21c-revc4.6-v${manifest.version}-${manifest.version === '0.8.0' ? 'factory-' : ''}${mode === 'install' ? 'install' : 'app'}.bin`) {
    throw new Error(t('r.versionPath'));
  }
  if (!Number.isSafeInteger(manifest.size) || manifest.size < 8 ||
      manifest.size > capacity) {
    throw new Error(t('r.sizeLimit'));
  }
  if (typeof manifest.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(manifest.sha256)) {
    throw new Error(t('r.noSha'));
  }
  if (!Number.isInteger(manifest.crc32) || manifest.crc32 < 0 || manifest.crc32 > 0xffffffff) throw new Error(t('r.crcInvalid'));
  return manifest;
}

export async function loadRelease({
  mode = 'update',
  fetchImpl = globalThis.fetch,
  cryptoImpl = globalThis.crypto,
  baseUrl = new URL('./', import.meta.url),
  timeoutMs = 20000,
} = {}) {
  if (!['update', 'install'].includes(mode)) throw new Error(t('r.unknownMode'));
  if (typeof fetchImpl !== 'function' || !cryptoImpl?.subtle) {
    throw new Error(t('r.needWebCrypto'));
  }
  const root = new URL(baseUrl);
  if (!['http:', 'https:'].includes(root.protocol)) {
    throw new Error(t('r.notFileUrl'));
  }
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0 || timeoutMs > 2147483647) {
    throw new Error(t('r.timeoutInvalid'));
  }
  const controller = new AbortController();
  let timer;
  // One deadline covers both downloads, their bodies, and integrity checking.
  // Race each await too, so an adapter ignoring abort cannot resume later work.
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => {
      reject(new Error(t('r.timeout')));
      controller.abort();
    }, timeoutMs);
  });
  const withinDeadline = operation => Promise.race([operation, deadline]);
  const options = {cache: 'no-store', credentials: 'same-origin', redirect: 'error', signal: controller.signal};
  try {
    const manifestResponse = await withinDeadline(fetchImpl(new URL(`${mode}-manifest.json`, root), options));
    if (!manifestResponse.ok) {
      throw new Error(t('r.manifestHttp', {status: manifestResponse.status}));
    }
    const manifest = validateManifest(await withinDeadline(manifestResponse.json()), mode);
    const firmwareUrl = new URL(manifest.filename, root);
    if (firmwareUrl.origin !== root.origin) throw new Error(t('r.sameOrigin'));
    const response = await withinDeadline(fetchImpl(firmwareUrl, options));
    if (!response.ok) throw new Error(t('r.downloadHttp', {status: response.status}));
    const bytes = new Uint8Array(await withinDeadline(response.arrayBuffer()));
    if (bytes.length !== manifest.size) throw new Error(t('r.lenMismatch'));
    const digest = new Uint8Array(await withinDeadline(cryptoImpl.subtle.digest('SHA-256', bytes)));
    const actualHash = Array.from(digest, value => value.toString(16).padStart(2, '0')).join('');
    if (actualHash !== manifest.sha256) throw new Error(t('r.shaFail'));
    if (crc32(bytes) !== manifest.crc32) throw new Error(t('r.crcFail'));
    return {
      bytes,
      role: manifest.role,
      flashAddress: manifest.flashAddress,
      crc32: manifest.crc32,
      version: manifest.version,
      board: manifest.board,
      sha256: actualHash,
      size: bytes.length,
      filename: manifest.filename,
    };
  } finally {
    clearTimeout(timer);
  }
}

// 2026-12-14: match the distributed factory pair even if a different manifest is copied here.
const FACTORY={
  "install": {
    "size": 127008,
    "sha256": "8f2aa03c1445b06d657afd69ba71c7905f4b0a8ea4bdbe4bfdd81b846a084c36",
    "filename": "firmware/fd21c-revc4.6-v0.8.0-factory-install.bin"
  },
  "update": {
    "size": 19476,
    "sha256": "0ec5c330953a09886338f121d0d8703cd1aef7edd437aadff801af5905251b41",
    "filename": "firmware/fd21c-revc4.6-v0.8.0-factory-app.bin"
  }
};
export async function loadFactory(options={}) {
  const expected=FACTORY[options.mode || 'update'];
  const item=await loadRelease(options);
  if (!expected || item.size!==expected.size || item.version!=='0.8.0' ||
      item.filename!==expected.filename || item.sha256!==expected.sha256) {
    throw new Error(t('r.factoryMismatch'));
  }
  return item;
}
