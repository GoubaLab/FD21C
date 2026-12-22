import {crc32} from './serial.js';
// Firmware assets stay on the site's own origin. SHA-256 checks file integrity;
// it is not a signature or a substitute for trusting the site that serves it.
export const BOARD = 'FD21C RevC4.6';
export const FLASH_CAPACITY = 128 * 1024;

export function validateManifest(manifest, mode = 'update') {
  if (!['update', 'install'].includes(mode)) throw new Error('未知固件模式。');
  const capacity = mode === 'install' ? FLASH_CAPACITY : 0x1b000;
  const address = mode === 'install' ? 0 : 0x08004000;
  if (!manifest || Array.isArray(manifest) || typeof manifest !== 'object') {
    throw new Error('固件清单格式错误。');
  }
  if (manifest.schemaVersion !== 2 || manifest.role !== mode || manifest.minBootloaderProtocol !== 1 || manifest.board !== BOARD ||
      manifest.chip !== 'CH32V305RBT6' || manifest.flashAddress !== address ||
      manifest.flashCapacity !== capacity) {
    throw new Error('固件清单的板型、芯片或烧录地址不匹配。');
  }
  if (typeof manifest.version !== 'string' ||
      !/^\d+\.\d+\.\d+$/.test(manifest.version) ||
      manifest.filename !== `firmware/fd21c-revc4.6-v${manifest.version}-${mode === 'install' ? 'install' : 'app'}.bin`) {
    throw new Error('固件版本或文件路径无效。');
  }
  if (!Number.isSafeInteger(manifest.size) || manifest.size < 8 ||
      manifest.size > capacity) {
    throw new Error('固件大小超出所选烧录模式的限制。');
  }
  if (typeof manifest.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(manifest.sha256)) {
    throw new Error('固件清单缺少有效的 SHA-256。');
  }
  if (!Number.isInteger(manifest.crc32) || manifest.crc32 < 0 || manifest.crc32 > 0xffffffff) throw new Error('固件 CRC32 无效。');
  return manifest;
}

export async function loadRelease({
  mode = 'update',
  fetchImpl = globalThis.fetch,
  cryptoImpl = globalThis.crypto,
  baseUrl = new URL('./', import.meta.url),
  timeoutMs = 20000,
} = {}) {
  if (!['update', 'install'].includes(mode)) throw new Error('未知固件模式。');
  if (typeof fetchImpl !== 'function' || !cryptoImpl?.subtle) {
    throw new Error('请通过 HTTPS 或 localhost 在支持 Web Crypto 的浏览器中打开网页。');
  }
  const root = new URL(baseUrl);
  if (!['http:', 'https:'].includes(root.protocol)) {
    throw new Error('请启动本地网页服务后打开，不能直接双击 HTML 文件。');
  }
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0 || timeoutMs > 2147483647) {
    throw new Error('固件加载超时设置无效。');
  }
  const controller = new AbortController();
  let timer;
  // One deadline covers both downloads, their bodies, and integrity checking.
  // Race each await too, so an adapter ignoring abort cannot resume later work.
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => {
      reject(new Error('固件加载超时，请检查网络后重新加载固件。'));
      controller.abort();
    }, timeoutMs);
  });
  const withinDeadline = operation => Promise.race([operation, deadline]);
  const options = {cache: 'no-store', credentials: 'same-origin', redirect: 'error', signal: controller.signal};
  try {
    const manifestResponse = await withinDeadline(fetchImpl(new URL(`${mode}-manifest.json`, root), options));
    if (!manifestResponse.ok) {
      throw new Error(`无法加载固件清单（HTTP ${manifestResponse.status}）。`);
    }
    const manifest = validateManifest(await withinDeadline(manifestResponse.json()), mode);
    const firmwareUrl = new URL(manifest.filename, root);
    if (firmwareUrl.origin !== root.origin) throw new Error('固件必须来自当前网站。');
    const response = await withinDeadline(fetchImpl(firmwareUrl, options));
    if (!response.ok) throw new Error(`无法下载固件（HTTP ${response.status}）。`);
    const bytes = new Uint8Array(await withinDeadline(response.arrayBuffer()));
    if (bytes.length !== manifest.size) throw new Error('固件文件长度与清单不一致，请重新加载页面。');
    const digest = new Uint8Array(await withinDeadline(cryptoImpl.subtle.digest('SHA-256', bytes)));
    const actualHash = Array.from(digest, value => value.toString(16).padStart(2, '0')).join('');
    if (actualHash !== manifest.sha256) throw new Error('固件 SHA-256 校验失败，已阻止烧录。');
    if (crc32(bytes) !== manifest.crc32) throw new Error('固件 CRC32 校验失败。');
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
