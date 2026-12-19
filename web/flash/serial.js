// FD21C CONTROL updater protocol v1. See ../../dev/control-update-protocol.md.
import { crc16, buildFrame } from './protocol-frame.js';

export { crc16 };
export const APP_ADDRESS = 0x08004000;
export const APP_CAPACITY = 0x1b000;
const BOARD_ID = 0xc4063050;
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const words = (...values) => { const bytes = new Uint8Array(values.length * 4); const view = new DataView(bytes.buffer); values.forEach((v, i) => view.setUint32(i * 4, v, true)); return bytes; };
const word = (bytes, offset = 0) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(offset, true);
export function crc32(bytes) { let crc = 0xffffffff; for (const b of bytes) { crc ^= b; for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0); } return (crc ^ 0xffffffff) >>> 0; }
export function encodeFrame(sequence, command, payload = new Uint8Array(), kind = 0, status = 0) {
  if (payload.length > 256) throw new Error('串口请求过长。');
  return buildFrame({ sequence, command, payload, kind, status });
}

function validateHello(info, expectedNonce) {
  const fail = (detail) => { throw new Error(`CONTROL 引导程序身份或存储布局不匹配（${detail}），已阻止升级。`); };
  if (info.length !== 32) fail(`HELLO 长度 ${info.length} B，应为 32 B`);
  const magic = String.fromCharCode(...info.slice(0, 4));
  if (magic !== 'FDBL') fail(`魔数 ${magic}`);
  if (word(info, 4) !== 1) fail(`协议版本 v${word(info, 4)}`);
  if (word(info, 8) !== BOARD_ID) fail(`板型 ID 0x${word(info, 8).toString(16)}`);
  if (word(info, 12) !== APP_ADDRESS || word(info, 16) !== APP_CAPACITY) {
    fail(`应用区 0x${word(info, 12).toString(16)} / ${word(info, 16)} B`);
  }
  if (word(info, 20) !== 248) fail(`分块上限 ${word(info, 20)} B`);
  if (word(info, 24) > 1) fail(`应用状态标志 ${word(info, 24)}`);
  if (word(info, 28) !== expectedNonce) fail('会话 nonce 不匹配');
}

export class SerialUpdater {
  static requestPort() {
    if (!globalThis.isSecureContext || !globalThis.navigator?.serial) throw new Error('请通过 HTTPS 或 localhost 使用支持 Web Serial 的桌面 Chrome / Edge。');
    return navigator.serial.requestPort({filters: [{usbVendorId: 0x1a86, usbProductId: 0x7523}, {usbVendorId: 0x1a86, usbProductId: 0x5523}]});
  }
  constructor(port, {onProgress = () => {}, onLog = () => {}, sleep = pause, timeoutMs = 5000, handshakeMs = 4000, nonce} = {}) {
    this.port = port; this.onProgress = onProgress; this.onLog = onLog; this.sleep = sleep;
    this.timeoutMs = timeoutMs; this.handshakeMs = handshakeMs; this.sequence = 0;
    this.nonce = nonce ?? globalThis.crypto.getRandomValues(new Uint32Array(1))[0];
    if (!this.nonce) this.nonce = 1;
    this.state = 'new'; this.pending = null; this.buffer = new Uint8Array(); this.closing = null; this.running = false;
  }
  async bounded(operation, timeout = this.timeoutMs) {
    let timer;
    try { return await Promise.race([operation, new Promise((_, reject) => { timer = setTimeout(() => { const error = new Error('CONTROL 通信超时，请按 RESET 后重新连接。'); error.name = 'TimeoutError'; reject(error); }, timeout); })]); }
    finally { clearTimeout(timer); }
  }
  rejectPending(error) { if (this.pending) { const p = this.pending; this.pending = null; clearTimeout(p.timer); p.reject(error); } }
  async pump() {
    try {
      while (this.running) {
        const {value, done} = await this.reader.read();
        if (done) throw new Error('CONTROL 串口已断开。');
        if (!this.running) return;
        if (value?.length) this.receive(value);
      }
    } catch (error) { if (this.running) { this.state = 'failed'; this.rejectPending(error); void this.close(); } }
  }
  receive(bytes) {
    const joined = new Uint8Array(this.buffer.length + bytes.length); joined.set(this.buffer); joined.set(bytes, this.buffer.length); this.buffer = joined;
    while (this.buffer.length >= 2) {
      const b = this.buffer;
      if (b[0] !== 0x46 || b[1] !== 0x44) { this.buffer = b.slice(1); continue; }
      if (b.length < 10) return;
      const size = b[8] + 256 * b[9];
      if (b[2] !== 1 || b[3] !== 1 || size > 256) { this.buffer = b.slice(1); continue; }
      if (b.length < size + 12) return;
      const frame = b.slice(0, size + 12); this.buffer = b.slice(size + 12);
      const gotCRC = frame.at(-2) + 256 * frame.at(-1);
      if (gotCRC !== crc16(frame.slice(2, -2))) { this.rejectPending(new Error('CONTROL 响应 CRC 校验失败。')); continue; }
      const sequence = frame[4] + 256 * frame[5], p = this.pending;
      if (!p) continue;
      // Only HELLO is retried; delayed responses from earlier probes are harmless.
      if (sequence !== p.sequence && this.state === 'connecting' && frame[6] === 0x70) continue;
      if (sequence !== p.sequence || frame[6] !== p.command) { this.rejectPending(new Error('CONTROL 响应序号或命令不匹配。')); continue; }
      this.pending = null; clearTimeout(p.timer);
      if (frame[7]) p.reject(new Error(`CONTROL 命令 0x${frame[6].toString(16)} 被拒绝（状态 ${frame[7]}）。`));
      else p.resolve(frame.slice(10, -2));
    }
    if (this.buffer.length > 268) this.buffer = this.buffer.slice(-268);
  }
  async request(command, payload, {timeout = this.timeoutMs, probe = false} = {}) {
    if (!this.running || this.pending) throw new Error('CONTROL 会话不可用，请重新连接。');
    const sequence = ++this.sequence & 0xffff;
    let resolveResponse, rejectResponse;
    const response = new Promise((resolve, reject) => { resolveResponse = resolve; rejectResponse = reject; });
    response.catch(() => {});
    const timer = setTimeout(() => this.rejectPending(new Error('CONTROL 响应超时。')), timeout);
    this.pending = {sequence, command, resolve: resolveResponse, reject: rejectResponse, timer};
    try {
      try { await this.bounded(this.writer.write(encodeFrame(sequence, command, payload)), this.timeoutMs); }
      catch (error) { this.state = 'failed'; await this.close(); throw error; }
      return await response;
    } catch (error) {
      this.rejectPending(error);
      if (!probe) { this.state = 'failed'; await this.close(); }
      throw error;
    }
  }
  async connect() {
    if (this.state !== 'new') throw new Error('请创建新的 CONTROL 下载会话。');
    this.state = 'connecting';
    try {
      const opening = this.port.open({baudRate: 115200, dataBits: 8, stopBits: 1, parity: 'none', flowControl: 'none', bufferSize: 4096});
      opening.then(() => {
        if (this.state === 'closed' || this.state === 'failed') {
          void this.port.close().catch((err) => this.onLog(`延迟打开后的串口关闭异常：${err?.message || err}`));
        }
      }, () => {});
      await this.bounded(opening);
      this.reader = this.port.readable.getReader(); this.writer = this.port.writable.getWriter();
      this.running = true; this.pumpTask = this.pump();
      try {
        await this.bounded(this.port.setSignals({dataTerminalReady: true, requestToSend: false}));
        await this.sleep(100);
        await this.bounded(this.port.setSignals({dataTerminalReady: false, requestToSend: false}));
      } catch (error) {
        if (error.name === 'TimeoutError') throw error;
        this.onLog('驱动未完成 DTR 复位，请现在按一下 RESET（不要按 BOOT）。');
      }
      const hello = Uint8Array.of(0x46, 0x44, 0x55, 0x50, ...words(this.nonce));
      const end = Date.now() + this.handshakeMs;
      let info;
      do {
        const attemptStart = Date.now();
        try { info = await this.request(0x70, hello, {timeout: 150, probe: true}); break; }
        catch (error) { if (!this.running) throw error; await this.sleep(Math.max(0, 150 - (Date.now() - attemptStart))); }
      } while (Date.now() < end);
      if (!info) throw new Error('未找到 CONTROL 引导程序。若尚未安装，请切换“首次安装 / 救援”；已安装设备请按 RESET 后重新连接（不要按 BOOT）。');
      validateHello(info, this.nonce);
      this.state = 'ready'; this.onLog('已连接 CONTROL 引导程序 v1，应用区 108 KiB；尚未擦写。');
      return {chipName: 'CH32V305RBT6', bootloaderVersion: 'CONTROL v1', boardId: 'FD21C RevC4.6', appValid: Boolean(word(info, 24))};
    } catch (error) { this.state = 'failed'; await this.close(); throw error; }
  }
  async flash(bytes) {
    if (this.state !== 'ready') throw new Error('请先连接 CONTROL 引导程序。');
    if (!(bytes instanceof Uint8Array) || bytes.length < 8 || bytes.length > APP_CAPACITY) throw new Error('CONTROL 应用固件必须为 8 字节至 108 KiB。');
    const image = bytes.slice(), checksum = crc32(image);
    this.state = 'flashing';
    try {
      this.onProgress({phase: 'erase', completed: 0, total: 1});
      const begun = await this.request(0x71, words(this.nonce, BOARD_ID, image.length, checksum), {timeout: 30000});
      if (begun.length !== 4 || word(begun) !== 0) throw new Error('CONTROL 擦除确认异常。');
      this.onProgress({phase: 'erase', completed: 1, total: 1});
      for (let offset = 0; offset < image.length; offset += 248) {
        const chunk = image.slice(offset, offset + 248), payload = new Uint8Array(chunk.length + 8);
        payload.set(words(this.nonce, offset)); payload.set(chunk, 8);
        const ack = await this.request(0x72, payload);
        if (ack.length !== 4 || word(ack) !== offset + chunk.length) throw new Error('CONTROL 写入位置确认异常。');
        this.onProgress({phase: 'write', completed: offset + chunk.length, total: image.length});
      }
      this.onProgress({phase: 'verify', completed: 0, total: 1});
      const committed = await this.request(0x73, words(this.nonce), {timeout: 15000});
      if (committed.length !== 8 || word(committed) !== image.length || word(committed, 4) !== checksum) throw new Error('CONTROL 提交校验不匹配，禁止启动。');
      this.state = 'verified'; this.onProgress({phase: 'verify', completed: 1, total: 1});
      this.onLog('设备端 Flash CRC 校验通过，完整应用已提交。');
      let runAcknowledged = false;
      try { const ack = await this.request(0x74, words(this.nonce)); runAcknowledged = ack.length === 0; }
      catch { this.onLog('应用已校验，但启动指令未确认；请按一下 RESET 运行。'); }
      return {verified: true, runAcknowledged};
    } catch (error) { this.state = 'failed'; throw error; }
    finally { await this.close(); }
  }
  async close() {
    if (this.closing) return this.closing;
    this.running = false; this.state = 'closed'; this.rejectPending(new Error('CONTROL 会话已关闭。'));
    this.closing = (async () => {
      await Promise.allSettled([
        this.reader ? this.bounded(Promise.resolve().then(() => this.reader.cancel()), 500) : undefined,
        this.writer ? this.bounded(Promise.resolve().then(() => this.writer.abort()), 500) : undefined,
      ]);
      try { this.reader?.releaseLock(); } catch (err) { this.onLog(`释放串口读锁异常：${err?.message || err}`); }
      try { this.writer?.releaseLock(); } catch (err) { this.onLog(`释放串口写锁异常：${err?.message || err}`); }
      try { await this.bounded(this.port.close(), 500); } catch (err) { this.onLog(`关闭 CONTROL 串口异常：${err?.message || err}`); }
    })();
    return this.closing;
  }
}
