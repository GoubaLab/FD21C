// FD21C native protocol v1 over any byte transport.
//
// Wire format (little endian):
//   sync "FD" | version u8 | kind u8 | sequence u16 | command u8 | status u8 |
//   length u16 | payload[length] | crc16 u16
// The CRC (CCITT-FALSE, init 0xffff) covers version..payload end, i.e. every
// byte after the sync marker. See firmware/revc4.6/src/protocol.c.
//
// The link starts at 115200 in AUTO mode, where the firmware periodically
// emits legacy GoodFET announcements until a valid native frame arrives. The
// parser therefore scans for the sync marker instead of assuming alignment.

import { SYNC, PROTOCOL_VERSION, MAX_PAYLOAD, crc16, buildFrame } from './protocol-frame.js';
import { t } from './i18n.js';

export { SYNC, PROTOCOL_VERSION, MAX_PAYLOAD, crc16 };
export const encodeFrame = buildFrame;

export const UNIFIED_LINK_FEATURE = 0x80;
export const SESSION_BAUDS = Object.freeze([115200, 921600, 1500000, 2000000]);
export const LINK_SETTLE_MS = 50;

export const Command = Object.freeze({
  INFO: 0x01,
  PING: 0x02,
  STATE: 0x03,
  CONNECT: 0x10,
  DISCONNECT: 0x11,
  SET_ADDRESS: 0x12,
  CONFIGURE: 0x13,
  EP_WRITE: 0x14,
  STALL: 0x15,
  CLEAR_HALT: 0x16,
  RESET_STATE: 0x17,
  UID: 0x18,
  GET_EVENT: 0x20,
  LEDS: 0x30,
  LINK_OPEN: 0x31,
  LINK_CONFIRM: 0x32,
  LINK_RELEASE: 0x33,
});

export const Status = Object.freeze({
  OK: 0,
  INVALID: 1,
  BUSY: 2,
  UNSUPPORTED: 3,
  STATE: 4,
  OVERFLOW: 5,
  CLOCK: 6,
});

export const StateFlag = Object.freeze({
  TARGET_PRESENT: 1 << 0,
  USB_ATTACHED: 1 << 1,
  CONTROL_CONFIGURED: 1 << 2,
  CONTROL_SLEEP: 1 << 3,
  USB_SUSPEND: 1 << 4,
  CLOCK_OK: 1 << 5,
  DESIRED_ATTACH: 1 << 6,
  FAULT: 1 << 7,
});

export class FrameParser {
  constructor() {
    this.buffer = new Uint8Array(0);
    this.discarded = 0;
  }

  feed(chunk) {
    if (chunk?.length) {
      const merged = new Uint8Array(this.buffer.length + chunk.length);
      merged.set(this.buffer, 0);
      merged.set(chunk, this.buffer.length);
      this.buffer = merged;
    }

    const frames = [];
    for (;;) {
      if (this.buffer.length < 2) break;
      if (this.buffer[0] !== SYNC[0] || this.buffer[1] !== SYNC[1]) {
        this.buffer = this.buffer.subarray(1);
        this.discarded += 1;
        continue;
      }
      if (this.buffer.length < 10) break;

      const length = this.buffer[8] | (this.buffer[9] << 8);
      const total = 10 + length + 2;
      if (length > MAX_PAYLOAD) {
        this.buffer = this.buffer.subarray(1);
        this.discarded += 1;
        continue;
      }
      if (this.buffer.length < total) break;

      const candidate = this.buffer.subarray(0, total);
      const expected = candidate[total - 2] | (candidate[total - 1] << 8);
      if (crc16(candidate.subarray(2, total - 2)) !== expected) {
        this.buffer = this.buffer.subarray(1);
        this.discarded += 1;
        continue;
      }

      frames.push({
        version: candidate[2],
        kind: candidate[3],
        sequence: candidate[4] | (candidate[5] << 8),
        command: candidate[6],
        status: candidate[7],
        payload: candidate.slice(10, 10 + length),
      });
      this.buffer = this.buffer.subarray(total);
    }
    return frames;
  }
}

export class RemoteError extends Error {
  constructor(command, status) {
    super(t('f2.deviceError', {cmd: command.toString(16), status}));
    this.command = command;
    this.status = status;
  }
}

export class Info {
  constructor(payload) {
    const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
    const text = (offset, length) => String.fromCharCode(...payload.subarray(offset, offset + length)).replace(/\0+$/, '');
    this.magic = text(0, 4);
    this.protocol = payload[4];
    this.firmware = `${payload[5]}.${payload[6]}.${payload[7]}`;
    this.sysclk = view.getUint32(8, true);
    this.usbclk = view.getUint32(12, true);
    this.flashKib = view.getUint16(16, true);
    this.ramKib = view.getUint16(18, true);
    this.maxEndpoint = payload[20];
    this.maxPacket = payload[21];
    this.maxPayload = view.getUint16(22, true);
    this.features = view.getUint32(24, true);
    this.pcb = text(28, 8);
  }

  get unifiedLink() {
    return Boolean(this.features & UNIFIED_LINK_FEATURE);
  }

  get clocksOk() {
    return this.sysclk === 144000000 && this.usbclk === 48000000;
  }
}

export class DeviceState {
  constructor(payload) {
    if (payload.length !== 24) throw new Error(t('f2.stateLen'));
    const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
    this.flags = view.getUint32(0, true);
    this.uptimeMs = view.getUint32(4, true);
    this.rxErrors = view.getUint32(8, true);
    this.eventOverflows = view.getUint32(12, true);
    this.txBusyMask = view.getUint16(16, true);
    this.outReadyMask = view.getUint16(18, true);
    this.configuration = payload[20];
    this.address = payload[21];
    this.eventCount = payload[22];
    this.reserved = payload[23];
  }

  get targetPresent() { return Boolean(this.flags & StateFlag.TARGET_PRESENT); }
  get usbAttached() { return Boolean(this.flags & StateFlag.USB_ATTACHED); }
  get controlConfigured() { return Boolean(this.flags & StateFlag.CONTROL_CONFIGURED); }
  get clockOk() { return Boolean(this.flags & StateFlag.CLOCK_OK); }
  get fault() { return Boolean(this.flags & StateFlag.FAULT); }
}

/** Derive the device serial from the chip's factory 96-bit UID. */
export function serialFromUid(uid) {
  return 'FD21C-' + Array.from(uid, (byte) => byte.toString(16).padStart(2, '0').toUpperCase()).join('');
}

export class Fd21cLink {
  /**
   * @param transport {{ write: Function, readAtLeast: Function, setBaudrate: Function }}
   * @param options {{ baud?: number, timeoutMs?: number, onLog?: Function }}
   */
  constructor(transport, { baud = 921600, timeoutMs = 1000, onLog = () => {} } = {}) {
    if (!SESSION_BAUDS.includes(baud)) throw new RangeError(`unsupported session baud ${baud}`);
    this.transport = transport;
    this.preferredBaud = baud;
    this.timeoutMs = timeoutMs;
    this.onLog = onLog;
    this.sequence = 0;
    this.parser = new FrameParser();
    this.pending = [];
    this.nonce = null;
    this.info = null;
    this.sessionBaud = 115200;
  }

  async request(command, payload = new Uint8Array(), { timeoutMs = this.timeoutMs } = {}) {
    this.sequence = (this.sequence + 1) & 0xffff;
    const sequence = this.sequence;
    await this.transport.write(encodeFrame({ sequence, command, payload }));

    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      for (let index = 0; index < this.pending.length; index += 1) {
        const frame = this.pending[index];
        if (frame.kind !== 1 || frame.sequence !== sequence || frame.command !== command) continue;
        this.pending.splice(index, 1);
        if (frame.status !== Status.OK) throw new RemoteError(command, frame.status);
        return frame.payload;
      }
      if (this.pending.length > 32) {
        const dropped = this.pending.length - 32;
        this.pending.splice(0, dropped);
        this.onLog(t('f2.backlogLog', {dropped}));
      }

      const chunk = await this.transport.readAtLeast(1, Math.max(1, deadline - Date.now()));
      if (chunk.length) this.pending.push(...this.parser.feed(chunk));
      else await new Promise((resolve) => setTimeout(resolve, 2));
    }
    throw new Error(t('f2.cmdTimeout', {cmd: command.toString(16)}));
  }

  async readInfo() {
    const payload = await this.request(Command.INFO);
    if (payload.length !== 36) throw new Error(t('f2.infoLen'));
    const info = new Info(payload);
    if (info.magic !== 'FD21' || info.protocol !== 1) throw new Error(t('f2.notFd21c'));
    if (info.pcb !== 'RevC4.6') throw new Error(t('f2.pcbMismatch', {pcb: info.pcb}));
    return info;
  }

  async uid() {
    const payload = await this.request(Command.UID);
    if (payload.length !== 12) throw new Error(t('f2.uidLen'));
    const blank = payload.every((byte) => byte === 0x00) || payload.every((byte) => byte === 0xff);
    if (blank) throw new Error(t('f2.uidBlank'));
    return payload;
  }

  async ping(payload = Uint8Array.of(0x46, 0x44, 0x32, 0x31, 0x43, 0x2d, 0x4f, 0x4b)) {
    const sent = payload instanceof Uint8Array ? payload : Uint8Array.from(payload);
    const start = Date.now();
    const echo = await this.request(Command.PING, sent);
    const rttMs = Math.max(0, Date.now() - start);
    if (echo.length !== sent.length || echo.some((byte, index) => byte !== sent[index])) {
      throw new Error(t('f2.pingMismatch'));
    }
    return { rttMs, bytes: sent.length };
  }

  async readState() {
    const payload = await this.request(Command.STATE);
    return new DeviceState(payload);
  }

  async setLeds({ pwr = true, act = false } = {}) {
    const mask = (pwr ? 0x01 : 0x00) | (act ? 0x02 : 0x00);
    await this.request(Command.LEDS, Uint8Array.of(mask));
    return mask;
  }

  async locateBoard({ flashes = 3, intervalMs = 180, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
    for (let i = 0; i < flashes; i += 1) {
      await this.setLeds({ pwr: true, act: true });
      await sleep(intervalMs);
      await this.setLeds({ pwr: true, act: false });
      if (i + 1 < flashes) await sleep(intervalMs);
    }
  }

  async selftest() {
    const info = this.info ?? await this.readInfo();
    const ping = await this.ping();
    const state = await this.readState();
    const uid = await this.uid();
    const serial = serialFromUid(uid);
    const passed = info.clocksOk && state.clockOk && !state.fault && state.rxErrors === 0 && state.eventOverflows === 0;
    return { passed, info, ping, state, uid, serial };
  }

  /** INFO → LINK_OPEN → switch baud → LINK_CONFIRM. */
  async open() {
    this.info = await this.readInfo();
    if (!this.info.clocksOk) throw new Error(t('f2.clockNotReady', {sys: this.info.sysclk, usb: this.info.usbclk}));
    if (!this.info.unifiedLink) throw new Error(t('f2.noUnified'));

    let nonce;
    if (globalThis.crypto?.getRandomValues) {
      nonce = globalThis.crypto.getRandomValues(new Uint32Array(1))[0];
    } else {
      const { webcrypto } = await import('node:crypto');
      nonce = webcrypto.getRandomValues(new Uint32Array(1))[0];
    }
    if (!nonce) nonce = 1; // protocol requires nonzero u32 nonce
    const payload = new Uint8Array(8);
    new DataView(payload.buffer).setUint32(0, nonce, true);
    new DataView(payload.buffer).setUint32(4, this.preferredBaud, true);

    const ack = await this.request(Command.LINK_OPEN, payload);
    if (ack.length !== 8) throw new Error(t('f2.linkOpenLen'));
    const view = new DataView(ack.buffer, ack.byteOffset, ack.byteLength);
    if (view.getUint32(0, true) !== nonce) throw new Error(t('f2.linkOpenNonce'));

    await new Promise((resolve) => setTimeout(resolve, LINK_SETTLE_MS));
    await this.transport.setBaudrate(this.preferredBaud);
    this.sessionBaud = this.preferredBaud;
    this.parser = new FrameParser();
    this.pending = [];

    const confirm = new Uint8Array(4);
    new DataView(confirm.buffer).setUint32(0, nonce, true);
    const echo = await this.request(Command.LINK_CONFIRM, confirm);
    const echoView = new DataView(echo.buffer, echo.byteOffset, echo.byteLength);
    if (echo.length !== 4 || echoView.getUint32(0, true) !== nonce) throw new Error(t('f2.linkConfirmMismatch'));

    this.nonce = nonce;
    return this;
  }

  async close() {
    if (this.nonce === null) return;
    const payload = new Uint8Array(4);
    new DataView(payload.buffer).setUint32(0, this.nonce, true);
    try {
      await this.request(Command.LINK_RELEASE, payload, { timeoutMs: 500 });
    } catch (error) {
      this.onLog(t('f2.linkReleaseLog', {error: error?.message || error}));
    }
    this.nonce = null;
    await new Promise((resolve) => setTimeout(resolve, LINK_SETTLE_MS));
    await this.transport.setBaudrate(115200);
    this.sessionBaud = 115200;
  }
}
