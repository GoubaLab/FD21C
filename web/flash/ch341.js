// CH341A UART over WebUSB.
//
// Talks to the board's CONTROL bridge without installing the vendor serial
// driver. The register sequence is ported from Linux drivers/usb/serial/ch341.c:
// read chip version, SERIAL_INIT, write divisor/prescaler word, then LCR 8N1.
// CH341A buffers RX until a 32-byte packet unless bit 7 is set (version > 0x27).

import { t } from './i18n.js';

export const CH341_VENDOR_ID = 0x1a86;
export const CH341_PRODUCT_ID = 0x5523;

const REQUEST = {
  READ_VERSION: 0x5f,
  WRITE_REG: 0x9a,
  READ_REG: 0x95,
  SERIAL_INIT: 0xa1,
  MODEM_CTRL: 0xa4,
};

const REGISTER = {
  PRESCALER: 0x12,
  DIVISOR: 0x13,
  LCR: 0x18,
  LCR2: 0x25,
};

const LCR_8N1 = 0x80 | 0x40 | 0x03; // enable RX, enable TX, 8N1
const MODEM_INACTIVE = 0x00ff; // active-low DTR/RTS both deasserted
const CLKRATE = 48000000;

const ENDPOINT = { BULK_OUT: 2, BULK_IN: 2, INTERRUPT_IN: 1 };

/**
 * Port of ch341_get_divisor(): returns the 16-bit value written to the
 * prescaler/divisor register pair.
 *
 * baudrate = 48000000 / (2^(12 - 3*ps - fact) * div)
 */
export function ch341BaudValue(speed, version = 0x31) {
  if (!Number.isFinite(speed) || speed <= 0) throw new RangeError('invalid baud rate');

  const clockDiv = (ps, fact) => 1 << (12 - 3 * ps - fact);
  const minRate = (ps) => CLKRATE / (clockDiv(ps, 1) * 512);
  const minBps = Math.ceil(CLKRATE / (clockDiv(0, 0) * 256));
  const maxBps = Math.floor(CLKRATE / (clockDiv(3, 0) * 2));

  const clamped = Math.min(Math.max(Math.trunc(speed), minBps), maxBps);

  let fact = 1;
  let ps = 3;
  for (; ps >= 0; ps -= 1) {
    if (clamped > minRate(ps)) break;
  }
  if (ps < 0) throw new RangeError(`unsupported baud rate ${speed}`);

  let clkDiv = clockDiv(ps, fact);
  let div = Math.floor(CLKRATE / (clkDiv * clamped));

  if (div < 9 || div > 255) {
    div = Math.floor(div / 2);
    clkDiv *= 2;
    fact = 0;
  }
  if (div < 2) throw new RangeError(`unsupported baud rate ${speed}`);

  // Prefer the divisor that lands closer to the requested rate.
  if (16 * CLKRATE / (clkDiv * div) - 16 * clamped >= 16 * clamped - 16 * CLKRATE / (clkDiv * (div + 1))) {
    div += 1;
  }

  // Prefer the lower base clock when the divisor is even.
  if (fact === 1 && div % 2 === 0) {
    div /= 2;
    fact = 0;
  }

  let value = ((0x100 - div) << 8) | (fact << 2) | ps;
  if (version > 0x27) value |= 0x80;
  return value & 0xffff;
}

export class Ch341Uart {
  static supported() {
    return Boolean(globalThis.navigator?.usb);
  }

  static async request() {
    if (!Ch341Uart.supported()) {
      throw new Error(t('c.noWebUsb'));
    }
    if (!globalThis.isSecureContext) {
      throw new Error(t('c.needSecure'));
    }
    return navigator.usb.requestDevice({
      filters: [{ vendorId: CH341_VENDOR_ID, productId: CH341_PRODUCT_ID }],
    });
  }

  constructor(device, { readChunk = 64, ioTimeoutMs = 2000, onLog = () => {} } = {}) {
    this.device = device;
    this.readChunk = readChunk;
    this.ioTimeoutMs = ioTimeoutMs;
    this.onLog = onLog;
    this.version = 0;
    this.baud = null;
    this.deviceOpened = false;
    this.claimed = false;
    this.opened = false;
    this.closing = null;
    this.buffer = new Uint8Array(0);
    // Keep a single in-flight bulk IN transfer across timed polls so a timed-out
    // readAtLeast() does not stack duplicate transferIn() calls on the endpoint.
    this.pendingIn = null;
  }

  async timed(operation, timeoutMs = this.ioTimeoutMs, label = t('c.ioTimeout')) {
    let timer;
    try {
      return await Promise.race([
        operation,
        new Promise((_, reject) => {
          timer = setTimeout(() => {
            const error = new Error(label);
            error.name = 'TimeoutError';
            reject(error);
          }, timeoutMs);
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }

  async controlIn(request, value, index, length) {
    const result = await this.timed(
      this.device.controlTransferIn({
        requestType: 'vendor', recipient: 'device', request, value, index,
      }, length),
      this.ioTimeoutMs,
      t('c.ctrlReadTimeout', {req: request.toString(16)}),
    );
    if (result.status !== 'ok') throw new Error(t('c.ctrlReadFail', {req: request.toString(16)}));
    return new Uint8Array(result.data.buffer, result.data.byteOffset, result.data.byteLength);
  }

  async controlOut(request, value, index) {
    const result = await this.timed(
      this.device.controlTransferOut({
        requestType: 'vendor', recipient: 'device', request, value, index,
      }),
      this.ioTimeoutMs,
      t('c.ctrlWriteTimeout', {req: request.toString(16)}),
    );
    if (result.status !== 'ok') throw new Error(t('c.ctrlWriteFail', {req: request.toString(16)}));
    return result;
  }

  async open({ baud = 115200 } = {}) {
    try {
      await this.timed(this.device.open(), this.ioTimeoutMs, t('c.openTimeout'));
      this.deviceOpened = true;
      if (this.device.configuration === null) {
        await this.timed(this.device.selectConfiguration(1), this.ioTimeoutMs, t('c.selectCfgTimeout'));
      }
      await this.timed(this.device.claimInterface(0), this.ioTimeoutMs, t('c.claimTimeout'));
      this.claimed = true;

      const version = await this.controlIn(REQUEST.READ_VERSION, 0, 0, 2);
      this.version = version[0];

      await this.controlOut(REQUEST.SERIAL_INIT, 0, 0);
      await this.setBaudrate(baud);
      // Board uses TEN#/RDY# hardware flow control; keep DTR/RTS deasserted.
      await this.controlOut(REQUEST.MODEM_CTRL, MODEM_INACTIVE, 0);
      this.opened = true;
      return this;
    } catch (error) {
      await this.close();
      throw error;
    }
  }

  async setBaudrate(baud) {
    const value = ch341BaudValue(baud, this.version);
    await this.controlOut(REQUEST.WRITE_REG, (REGISTER.DIVISOR << 8) | REGISTER.PRESCALER, value);
    if (this.version >= 0x30) {
      await this.controlOut(REQUEST.WRITE_REG, (REGISTER.LCR2 << 8) | REGISTER.LCR, LCR_8N1);
    }
    this.baud = baud;
    this.buffer = new Uint8Array(0);
    return value;
  }

  async write(bytes) {
    const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    let sent = 0;
    while (sent < data.length) {
      const result = await this.timed(
        this.device.transferOut(ENDPOINT.BULK_OUT, data.subarray(sent)),
        this.ioTimeoutMs,
        t('c.writeTimeout'),
      );
      if (result.status !== 'ok') throw new Error(t('c.writeFail', {status: result.status}));
      sent += result.bytesWritten;
      if (result.bytesWritten === 0) throw new Error(t('c.writeNoProgress'));
    }
    return sent;
  }

  async readChunkOnce(timeoutMs) {
    if (!this.pendingIn) {
      // Standard WebUSB transferIn takes (endpointNumber, length) only — no timeout arg.
      this.pendingIn = this.device.transferIn(ENDPOINT.BULK_IN, this.readChunk);
    }
    let timer;
    try {
      const result = await Promise.race([
        this.pendingIn.then((value) => ({ kind: 'data', value })),
        new Promise((resolve) => { timer = setTimeout(() => resolve({ kind: 'timeout' }), Math.max(1, timeoutMs)); }),
      ]);
      if (result.kind === 'timeout') return new Uint8Array(0);
      this.pendingIn = null;
      const transfer = result.value;
      if (transfer.status === 'babble' || transfer.status === 'stall') {
        throw new Error(t('c.readFail', {status: transfer.status}));
      }
      if (transfer.status !== 'ok' || !transfer.data) {
        throw new Error(t('c.readStatusErr', {status: transfer.status}));
      }
      return new Uint8Array(transfer.data.buffer, transfer.data.byteOffset, transfer.data.byteLength);
    } catch (error) {
      this.pendingIn = null;
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }

  /**
   * Return at least `length` bytes, or whatever arrived before `timeoutMs`.
   * Uses a real Promise.race timer because WebUSB transferIn has no timeout.
   */
  async readAtLeast(length, timeoutMs = 1000) {
    const deadline = Date.now() + timeoutMs;
    while (this.buffer.length < length && Date.now() < deadline) {
      const remaining = Math.max(1, deadline - Date.now());
      const chunk = await this.readChunkOnce(remaining);
      if (chunk.length) {
        const merged = new Uint8Array(this.buffer.length + chunk.length);
        merged.set(this.buffer, 0);
        merged.set(chunk, this.buffer.length);
        this.buffer = merged;
      }
    }
    const take = Math.min(length, this.buffer.length);
    const out = this.buffer.subarray(0, take);
    this.buffer = this.buffer.subarray(take);
    return out;
  }

  async close() {
    if (this.closing) return this.closing;
    this.opened = false;
    this.pendingIn = null;
    this.closing = (async () => {
      if (this.claimed) {
        this.claimed = false;
        try {
          await this.timed(this.device.releaseInterface(0), 500, t('c.releaseTimeout'));
        } catch (error) {
          this.onLog(t('c.releaseErr', {error: error?.message || error}));
        }
      }
      if (this.deviceOpened) {
        this.deviceOpened = false;
        try {
          await this.timed(this.device.close(), 500, t('c.closeTimeout'));
        } catch (error) {
          this.onLog(t('c.closeErr', {error: error?.message || error}));
        }
      }
    })();
    return this.closing;
  }
}
