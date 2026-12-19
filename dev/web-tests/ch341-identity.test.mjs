import test from 'node:test';
import assert from 'node:assert/strict';

import { Ch341Uart } from '../../web/flash/ch341.js';
import { Command, Fd21cLink, FrameParser, encodeFrame } from '../../web/flash/fd21c.js';
import { mountDeviceIdentity } from '../../web/flash/device-identity.js';

function makeMockUsbDevice({ failClaim = false, hangTransferIn = false, failClose = false } = {}) {
  const calls = { open: 0, selectConfig: 0, claim: 0, release: 0, close: 0, transferIn: 0, controlOut: [] };
  const device = {
    configuration: null,
    async open() { calls.open += 1; },
    async selectConfiguration() { calls.selectConfig += 1; this.configuration = { configurationValue: 1 }; },
    async claimInterface() {
      calls.claim += 1;
      if (failClaim) throw new Error('Access denied (busy)');
    },
    async releaseInterface() { calls.release += 1; },
    async close() {
      calls.close += 1;
      if (failClose) throw new Error('close failed');
    },
    async controlTransferIn() {
      return { status: 'ok', data: new DataView(Uint8Array.of(0x31, 0x00).buffer) };
    },
    async controlTransferOut(setup) {
      calls.controlOut.push(setup);
      return { status: 'ok' };
    },
    async transferOut(_ep, data) {
      return { status: 'ok', bytesWritten: data.byteLength };
    },
    transferIn() {
      calls.transferIn += 1;
      if (hangTransferIn) return new Promise(() => {}); // never resolves
      return Promise.resolve({ status: 'ok', data: new DataView(Uint8Array.of(0x46, 0x44).buffer) });
    },
  };
  return { device, calls };
}

test('Ch341Uart.readAtLeast enforces real timeout when transferIn hangs and avoids stacking calls', async () => {
  const { device, calls } = makeMockUsbDevice({ hangTransferIn: true });
  const uart = new Ch341Uart(device, { ioTimeoutMs: 200 });
  await uart.open({ baud: 115200 });

  const start = Date.now();
  const out = await uart.readAtLeast(4, 60);
  const elapsed = Date.now() - start;

  assert.equal(out.length, 0);
  assert.ok(elapsed >= 45 && elapsed < 500, `expected bounded timeout, got ${elapsed}ms`);
  assert.equal(calls.transferIn, 1, 'must reuse single pending transferIn instead of stacking calls');

  // Verify MODEM_CTRL uses explicit 0x00ff (inactive DTR/RTS).
  const modemCall = calls.controlOut.find((c) => c.request === 0xa4);
  assert.equal(modemCall?.value, 0x00ff);
  await uart.close();
});

test('Ch341Uart.open closes device handle if claimInterface fails (no handle leak)', async () => {
  const { device, calls } = makeMockUsbDevice({ failClaim: true });
  const uart = new Ch341Uart(device, { ioTimeoutMs: 200 });
  await assert.rejects(() => uart.open(), /Access denied/);
  assert.equal(calls.open, 1);
  assert.equal(calls.claim, 1);
  assert.equal(calls.release, 0, 'unclaimed interface should not be released');
  assert.equal(calls.close, 1, 'opened USB device must still be closed on partial open failure');
});

test('Ch341Uart.close logs cleanup errors instead of silently swallowing them', async () => {
  const { device } = makeMockUsbDevice({ failClose: true });
  const logs = [];
  const uart = new Ch341Uart(device, { onLog: (msg) => logs.push(msg) });
  await uart.open();
  await uart.close();
  assert.ok(logs.some((line) => line.includes('close failed')));
});

test('Fd21cLink.close logs warning when LINK_RELEASE times out instead of silent swallow', async () => {
  const INFO_PAYLOAD = Uint8Array.from(
    '464432310100070000449508006cdc028000200007400001ff01000052657643342e3600'.match(/../g).map((h) => parseInt(h, 16)),
  );
  const queue = [];
  const logs = [];
  const transport = {
    async write(bytes) {
      const [frame] = new FrameParser().feed(bytes);
      if (frame.command === Command.LINK_RELEASE) return bytes.length; // drop reply
      const payload = frame.command === Command.INFO ? INFO_PAYLOAD : frame.payload.slice();
      queue.push(...encodeFrame({ kind: 1, sequence: frame.sequence, command: frame.command, payload }));
      return bytes.length;
    },
    async readAtLeast(n) {
      return queue.length ? new Uint8Array(queue.splice(0, n)) : new Uint8Array(0);
    },
    async setBaudrate() {},
  };
  const link = new Fd21cLink(transport, { baud: 921600, timeoutMs: 120, onLog: (m) => logs.push(m) });
  await link.open();
  await link.close();
  assert.ok(logs.some((line) => line.includes('LINK_RELEASE')));
});

test('mountDeviceIdentity blocks WebUSB access when flasher is busy and logs the reason', async () => {
  const elements = new Map();
  const makeEl = (id) => {
    const listeners = new Map();
    const el = {
      id, textContent: '', hidden: false, disabled: false, dataset: {},
      addEventListener(type, fn) { listeners.set(type, fn); },
      async click() { const fn = listeners.get('click'); if (fn) await fn(); },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'identity-connect', 'identity-locate', 'identity-state', 'identity-hint',
    'identity-facts', 'identity-firmware', 'identity-board', 'identity-uid',
    'identity-serial', 'identity-empty', 'copy-uid', 'copy-serial',
  ]) makeEl(id);

  const prevDoc = globalThis.document;
  globalThis.document = { getElementById: (id) => elements.get(id) ?? null };
  const logs = [];
  try {
    mountDeviceIdentity({
      isFlashBusy: () => true,
      onLog: (msg) => logs.push(msg),
    });
    await elements.get('identity-connect').click();
    assert.equal(elements.get('identity-state').dataset.state, 'failed');
    assert.match(elements.get('identity-hint').textContent, /烧录区正在连接或擦写/);
    assert.ok(logs.some((l) => l.includes('跳过身份与自检')));
  } finally {
    globalThis.document = prevDoc;
  }
});
