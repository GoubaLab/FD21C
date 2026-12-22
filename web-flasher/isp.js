// SPDX-License-Identifier: GPL-2.0-only
// WCH ISP protocol adapted from ch32-rs/wchisp, revision recorded in SOURCES.md.
// Restricted to FD21C's CH32V305RBT6. No option-byte writes or auto-unlock.
export const CHIP_ID = 0x50;
export const CHIP_FAMILY = 0x17;
export const FLASH_BYTES = 128 * 1024;
const CHUNK = 56;
const delay = (ms) => new Promise(resolve => setTimeout(resolve, ms));
const hex = (n) => n.toString(16).padStart(2, '0');

export function packet(command, payload = new Uint8Array()) {
  if (payload.length > 61) throw new Error('ISP 请求超过 USB 包长度。');
  return Uint8Array.of(command, payload.length, 0, ...payload);
}

export function parseResponse(raw, command) {
  if (!(raw instanceof Uint8Array) || raw.length < 4 || raw.length > 64) {
    throw new Error('ISP 响应长度无效。');
  }
  if (raw[0] !== command) throw new Error('ISP 响应命令不匹配。');
  if (raw.length !== 4 + raw[2] + 256 * raw[3]) throw new Error('ISP 响应不完整。');
  // 0x82 is observed on successful reads; mutations require status 0x00.
  if (raw[1] !== 0 && !([0xa1, 0xa7].includes(command) && raw[1] === 0x82)) {
    throw new Error(`ISP 0x${hex(command)} 返回错误 0x${hex(raw[1])}。`);
  }
  return raw.slice(4);
}

export function prepareImage(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.length < 8 || bytes.length > FLASH_BYTES) {
    throw new Error('固件必须为 8 字节至 128 KiB 的 BIN。');
  }
  // Match wchisp sector padding. Copy now so UI/caller cannot change it mid-write.
  const image = new Uint8Array(Math.ceil(bytes.length / 1024) * 1024);
  image.set(bytes);
  return image;
}

export function parseConfig(payload) {
  if (payload.length < 26 || payload[0] !== 0x1f || payload[1] !== 0) {
    throw new Error('芯片配置信息不完整或掩码不匹配。');
  }
  if (payload[2] !== 0xa5 || payload[3] !== 0x5a) {
    throw new Error('芯片已启用读保护或配置异常，请用厂家工具处理后重试。');
  }
  if (payload.slice(10, 14).some(value => value !== 0xff)) {
    throw new Error('芯片已启用写保护，请用厂家工具处理后重试。');
  }
  const uid = payload.slice(18, 26);
  const word = (i) => uid[i] + 256 * uid[i + 1];
  if (uid.every(value => value === 0) || ((word(0) + word(2) + word(4)) & 0xffff) !== word(6)) {
    throw new Error('芯片 UID 校验失败。');
  }
  const version = payload.slice(14, 18);
  if (version.every(value => value === 0) || version.every(value => value === 255)) {
    throw new Error('引导程序版本无效。');
  }
  const sum = uid.reduce((acc, value) => (acc + value) & 255, 0);
  const key = new Uint8Array(8).fill(sum);
  key[7] = (sum + CHIP_ID) & 255;
  const digits = Array.from(version, value => value.toString(16));
  return {uid, key, bootloaderVersion: `${digits[0]}${digits[1]}.${digits[2]}${digits[3]}`};
}

export class WebUsbTransport {
  static requestDevice() {
    if (!globalThis.isSecureContext || !globalThis.navigator?.usb) {
      throw new Error('请使用支持 WebUSB 的浏览器，通过 HTTPS 或 localhost 访问。');
    }
    return navigator.usb.requestDevice({filters: [
      {vendorId: 0x4348, productId: 0x55e0},
      {vendorId: 0x1a86, productId: 0x55e0},
    ]});
  }

  constructor(device, {timeoutMs = 5000} = {}) {
    this.device = device;
    this.timeoutMs = timeoutMs;
    this.ready = false;
    this.pending = false;
    this.claimed = false;
    this.closing = null;
  }

  async timed(operation, timeoutMs = this.timeoutMs) {
    let timer;
    try {
      return await Promise.race([operation, new Promise((_, reject) => {
        timer = setTimeout(() => {
          this.ready = false;
          // WebUSB has no per-transfer abort. Poison the session and close it;
          // no retransmission may consume a delayed reply from this request.
          void this.close();
          reject(new Error('USB 通信超时，请重新进入 ISP 后连接。'));
        }, timeoutMs);
      })]);
    } finally { clearTimeout(timer); }
  }

  async open() {
    const device = this.device;
    if (![0x4348, 0x1a86].includes(device.vendorId) || device.productId !== 0x55e0) {
      throw new Error('请选择 TARGET 端的 WCH ISP 设备。');
    }
    try {
      await this.timed(device.open());
      if (device.configuration?.configurationValue !== 1) await this.timed(device.selectConfiguration(1));
      const intf = device.configuration?.interfaces.find(value => value.interfaceNumber === 0);
      const alt = intf?.alternates.find(value => ['in', 'out'].every(direction =>
        value.endpoints.some(ep => ep.endpointNumber === 2 && ep.direction === direction && ep.type === 'bulk' && ep.packetSize === 64)));
      if (!alt) throw new Error('设备缺少 ISP 所需的 USB bulk 端点。');
      await this.timed(device.claimInterface(0));
      this.claimed = true;
      if (intf.alternate.alternateSetting !== alt.alternateSetting) {
        await this.timed(device.selectAlternateInterface(0, alt.alternateSetting));
      }
      this.ready = true;
    } catch (error) { await this.close(); throw error; }
  }

  async exchange(request, timeoutMs = this.timeoutMs) {
    if (!this.ready || this.pending) throw new Error('USB 会话不可用，请重新连接。');
    this.pending = true;
    try {
      const sent = await this.timed(this.device.transferOut(2, request), timeoutMs);
      if (sent.status !== 'ok' || sent.bytesWritten !== request.length) throw new Error('USB 请求未完整发送。');
      // Upstream inserts a tiny gap between OUT and IN for Linux hosts.
      await delay(1);
      const received = await this.timed(this.device.transferIn(2, 64), timeoutMs);
      if (received.status !== 'ok' || !received.data) throw new Error('USB 响应读取失败。');
      return new Uint8Array(received.data.buffer, received.data.byteOffset, received.data.byteLength).slice();
    } catch (error) { this.ready = false; await this.close(); throw error; }
    finally { this.pending = false; }
  }

  async close() {
    this.ready = false;
    if (this.closing) return this.closing;
    // Bound cleanup too: a disconnected driver must not leave UI stuck busy.
    this.closing = (async () => {
      let timer;
      try {
        await Promise.race([(async () => {
          if (this.claimed && !this.pending) {
            try { await this.device.releaseInterface(0); } catch { /* disconnected */ }
          }
          try { await this.device.close(); } catch { /* already closed */ }
        })(), new Promise(resolve => { timer = setTimeout(resolve, 1000); })]);
      } finally { clearTimeout(timer); this.claimed = false; }
    })();
    return this.closing;
  }
}

export class IspFlasher {
  constructor(transport, {onProgress = () => {}, onLog = () => {}, sleep = delay} = {}) {
    this.transport = transport;
    this.onProgress = onProgress;
    this.onLog = onLog;
    this.sleep = sleep;
    this.state = 'new';
    this.info = null;
  }

  async command(command, payload, timeoutMs) {
    return parseResponse(await this.transport.exchange(packet(command, payload), timeoutMs), command);
  }

  async probe() {
    // Upstream performs two identify requests before reading all configuration.
    for (let i = 0; i < 2; i++) {
      const payload = Uint8Array.of(0, 0, ...new TextEncoder().encode('MCU ISP & WCH.CN'));
      const identity = await this.command(0xa1, payload);
      if (identity.length !== 2 || identity[0] !== CHIP_ID || identity[1] !== CHIP_FAMILY) {
        throw new Error('芯片型号不匹配；仅支持 CH32V305RBT6（0x5017）。');
      }
    }
    return parseConfig(await this.command(0xa7, Uint8Array.of(0x1f, 0)));
  }

  async connect() {
    if (this.state !== 'new') throw new Error('请创建新的下载会话。');
    this.state = 'connecting';
    try {
      await this.transport.open();
      this.info = await this.probe();
      this.state = 'ready';
      this.onLog(`已核对 CH32V305RBT6 / 128 KiB，UID ${Array.from(this.info.uid, hex).join('')}；配置为未保护。`);
      return {chipName: 'CH32V305RBT6', uid: this.info.uid.slice(), bootloaderVersion: this.info.bootloaderVersion};
    } catch (error) { this.state = 'failed'; await this.transport.close(); throw error; }
  }

  async checkKey(key) {
    const checksum = key.reduce((acc, value) => (acc + value) & 255, 0);
    const response = await this.command(0xa3, new Uint8Array(30));
    if (![1, 2].includes(response.length) || response[0] !== checksum || (response.length === 2 && response[1] !== 0)) {
      throw new Error('ISP 密钥握手校验失败。');
    }
  }

  async checkedCommand(command, payload, timeoutMs) {
    const response = await this.command(command, payload, timeoutMs);
    if (!response.length || response[0] !== 0 || response.slice(1).some(value => value !== 0)) {
      throw new Error(`ISP 0x${hex(command)} 操作失败（${Array.from(response, hex).join(' ') || '缺少状态'}）。`);
    }
  }

  async dataCommand(command, address, bytes, key) {
    const payload = new Uint8Array(5 + bytes.length);
    new DataView(payload.buffer).setUint32(0, address, true);
    // Protocol padding is arbitrary, not a checksum. Use zero deterministically.
    bytes.forEach((value, i) => { payload[i + 5] = value ^ key[i % 8]; });
    await this.checkedCommand(command, payload);
  }

  async flash(bytes) {
    if (this.state !== 'ready') throw new Error('请先重新连接并识别设备。');
    const image = prepareImage(bytes);
    this.state = 'flashing';
    try {
      this.onProgress({phase: 'prepare', completed: 0, total: 1});
      const current = await this.probe();
      if (current.uid.some((value, i) => value !== this.info.uid[i]) || current.bootloaderVersion !== this.info.bootloaderVersion) {
        throw new Error('设备身份已变化，已阻止擦写。');
      }
      const key = current.key;
      // Validate key before the destructive command as well as after erase.
      await this.checkKey(key);
      // wchisp pads to 1KiB and requests one additional sector. Cap at capacity.
      const sectors = Math.min(128, Math.max(8, image.length / 1024 + 1));
      this.onLog(`开始擦除 ${sectors} KiB 用户程序区；写入 ${bytes.length} 字节，补齐至 ${image.length} 字节。`);
      this.onProgress({phase: 'erase', completed: 0, total: 1});
      await this.checkedCommand(0xa4, Uint8Array.of(sectors, 0, 0, 0), 10000);
      await this.sleep(1000);
      this.onProgress({phase: 'erase', completed: 1, total: 1});
      await this.checkKey(key);
      for (let address = 0; address < image.length; address += CHUNK) {
        await this.dataCommand(0xa5, address, image.slice(address, address + CHUNK), key);
        this.onProgress({phase: 'write', completed: Math.min(address + CHUNK, image.length), total: image.length});
      }
      // Required end-of-program marker; no bytes are written at this address.
      await this.dataCommand(0xa5, image.length, new Uint8Array(), key);
      this.onLog('固件写入完成，开始逐块校验。');
      await this.sleep(500);
      await this.checkKey(key);
      for (let address = 0; address < image.length; address += CHUNK) {
        await this.dataCommand(0xa6, address, image.slice(address, address + CHUNK), key);
        this.onProgress({phase: 'verify', completed: Math.min(address + CHUNK, image.length), total: image.length});
      }
      this.state = 'verified';
      this.onLog(`全部 ${image.length} 字节（含补齐区域）通过芯片端校验。`);
      return {verified: true};
    } catch (error) { this.state = 'failed'; throw error; }
    finally { await this.transport.close(); }
  }

  async close() { this.state = 'closed'; await this.transport.close(); }
}
