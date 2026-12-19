import test from 'node:test';
import assert from 'node:assert/strict';
import {SerialUpdater, crc16, crc32, encodeFrame, APP_ADDRESS, APP_CAPACITY} from '../../web/flash/serial.js';
const words = (...values) => { const a = new Uint8Array(values.length * 4); const v = new DataView(a.buffer); values.forEach((x, i) => v.setUint32(i * 4, x, true)); return a; };
const word = (b, i = 0) => new DataView(b.buffer, b.byteOffset, b.byteLength).getUint32(i, true);
class PortFixture {
  constructor() {
    this.requests = []; this.signals = []; this.closed = false; this.received = 0; this.committed = false; this.started = false;
    this.filter = null;
    this.readable = new ReadableStream({start: controller => { this.controller = controller; }});
    this.writable = new WritableStream({write: bytes => this.handle(bytes)});
  }
  async open(options) { this.options = options; }
  async close() { this.closed = true; }
  async setSignals(signals) { this.signals.push(signals); }
  respond(req, payload, status = 0) {
    const response = encodeFrame(req[4] + 256 * req[5], req[6], payload, 1, status);
    // Serial packets may arrive fragmented at arbitrary boundaries.
    this.controller.enqueue(response.slice(0, 7)); this.controller.enqueue(response.slice(7));
  }
  handle(req) {
    this.requests.push(req.slice());
    if (this.filter?.(req)) return;
    assert.equal(req[0], 0x46); assert.equal(req[1], 0x44); assert.equal(req[3], 0);
    assert.equal(req.at(-2) + 256 * req.at(-1), crc16(req.slice(2, -2)));
    const body = req.slice(10, -2), command = req[6];
    if (command === 0x70) {
      assert.equal(String.fromCharCode(...body.slice(0, 4)), 'FDUP'); this.nonce = word(body, 4);
      const info = new Uint8Array(32); info.set([70, 68, 66, 76]); info.set(words(1, 0xc4063050, APP_ADDRESS, APP_CAPACITY, 248, 1, this.nonce), 4);
      this.respond(req, info); return;
    }
    assert.equal(word(body), this.nonce);
    if (command === 0x71) {
      assert.equal(word(body, 4), 0xc4063050); this.expectedSize = word(body, 8); this.expectedCRC = word(body, 12);
      this.memory = new Uint8Array(this.expectedSize); this.received = 0; this.respond(req, words(0));
    } else if (command === 0x72) {
      assert.equal(word(body, 4), this.received); const data = body.slice(8); assert.ok(data.length <= 248 && data.length >= 1);
      this.memory.set(data, this.received); this.received += data.length; this.respond(req, words(this.received));
    } else if (command === 0x73) {
      assert.equal(this.received, this.expectedSize); assert.equal(crc32(this.memory), this.expectedCRC);
      this.committed = true; this.respond(req, words(this.expectedSize, this.expectedCRC));
    } else if (command === 0x74) {
      assert.ok(this.committed); this.started = true; this.respond(req, new Uint8Array());
    } else assert.fail('unexpected command');
  }
}
const updater = (port = new PortFixture(), extra = {}) => new SerialUpdater(port, {nonce: 0x12345678, sleep: async () => {}, timeoutMs: 100, handshakeMs: 150, ...extra});

test('CRC standards and frame golden header', () => {
  const input = new TextEncoder().encode('123456789');
  assert.equal(crc16(input), 0x29b1); assert.equal(crc32(input), 0xcbf43926);
  assert.deepEqual([...encodeFrame(0x1234, 0x70, new Uint8Array()).slice(0, 10)], [70, 68, 1, 0, 0x34, 0x12, 0x70, 0, 0, 0]);
});

test('connect configures CONTROL at 115200, pulses DTR, only probes', async () => {
  const port = new PortFixture(), client = updater(port); const info = await client.connect();
  assert.deepEqual(port.options, {baudRate: 115200, dataBits: 8, stopBits: 1, parity: 'none', flowControl: 'none', bufferSize: 4096});
  assert.deepEqual(port.signals.map(s => s.dataTerminalReady), [true, false]);
  assert.equal(info.appValid, true); assert.deepEqual(port.requests.map(r => r[6]), [0x70]);
  await client.close(); assert.equal(port.closed, true);
});

test('HELLO may retry after a lost response and ignores the older sequence arriving late', async () => {
  const port = new PortFixture(); let first;
  port.filter = req => {
    if (req[6] !== 0x70) return false;
    if (!first) { first = req; return true; }
    const oldInfo = Uint8Array.of(70, 68, 66, 76, ...words(1, 0xc4063050, APP_ADDRESS, APP_CAPACITY, 248, 1, 0x12345678));
    port.respond(first, oldInfo);
    return false;
  };
  const client = updater(port, {handshakeMs: 1000});
  await client.connect();
  assert.deepEqual(port.requests.map(r => r[6]), [0x70, 0x70]);
  const result = await client.flash(new Uint8Array(8));
  assert.equal(result.verified, true);
});

test('complete image, odd final chunk and 248-byte chunk boundary are committed before run', async () => {
  for (const size of [8, 247, 248, 249, 1025, APP_CAPACITY]) {
    const port = new PortFixture(), client = updater(port), image = Uint8Array.from({length: size}, (_, i) => (i * 13) & 255);
    await client.connect(); const result = await client.flash(image);
    assert.deepEqual(result, {verified: true, runAcknowledged: true}); assert.deepEqual(port.memory, image);
    assert.equal(port.committed, true); assert.equal(port.started, true); assert.equal(port.closed, true);
  }
});

test('mismatched bootloader identity or nonce never reaches erase', async () => {
  for (const offset of [0, 4, 8, 12, 16, 20, 24, 28]) {
    const port = new PortFixture();
    port.filter = req => {
      if (req[6] !== 0x70) return false;
      const b = Uint8Array.of(70, 68, 66, 76, ...words(1, 0xc4063050, APP_ADDRESS, APP_CAPACITY, 248, 1, 0x12345678));
      b[offset] ^= 2; port.respond(req, b); return true;
    };
    await assert.rejects(updater(port).connect(), /身份或存储布局/); assert.equal(port.requests.length, 1); assert.ok(port.closed);
  }
});

test('DTR unavailable permits manual RESET recovery but DTR timeout aborts', async () => {
  const manual = new PortFixture(); manual.setSignals = async () => { throw new Error('not supported'); };
  const logs = [], client = updater(manual, {onLog: text => logs.push(text)});
  await client.connect(); assert.ok(logs.some(s => s.includes('按一下 RESET'))); await client.close();
  const hung = new PortFixture(); hung.setSignals = async () => new Promise(() => {});
  await assert.rejects(updater(hung, {timeoutMs: 10}).connect(), /超时/); assert.equal(hung.requests.length, 0); assert.ok(hung.closed);
});

for (const failed of [0x71, 0x72, 0x73]) test(`device error at ${failed.toString(16)} stops and never sends RUN`, async () => {
  const port = new PortFixture(), client = updater(port); await client.connect();
  port.filter = req => { if (req[6] !== failed) return false; port.respond(req, new Uint8Array(), 4); return true; };
  await assert.rejects(client.flash(new Uint8Array(300)), /被拒绝/);
  assert.equal(port.requests.at(-1)[6], failed); assert.equal(port.started, false); assert.ok(port.closed);
  await assert.rejects(client.flash(new Uint8Array(8)), /先连接/);
});

test('wrong write offset/commit checksum aborts and cannot report success', async () => {
  for (const failed of [0x72, 0x73]) {
    const port = new PortFixture(), client = updater(port); await client.connect();
    port.filter = req => { if (req[6] !== failed) return false; port.respond(req, failed === 0x72 ? words(999) : words(8, 0)); return true; };
    await assert.rejects(client.flash(new Uint8Array(8)), /异常|不匹配/); assert.equal(port.started, false);
  }
});

test('lost RUN acknowledgement preserves verified result but does not claim startup', async () => {
  const port = new PortFixture(), client = updater(port); await client.connect();
  port.filter = req => req[6] === 0x74;
  const result = await client.flash(new Uint8Array(8));
  assert.deepEqual(result, {verified: true, runAcknowledged: false}); assert.ok(port.committed);
});

test('rejected or malformed RUN acknowledgement cannot erase COMMIT success', async () => {
  for (const status of [0, 4]) {
    const port = new PortFixture(), client = updater(port); await client.connect();
    port.filter = req => { if (req[6] !== 0x74) return false; port.respond(req, words(0), status); return true; };
    const result = await client.flash(new Uint8Array(8));
    assert.deepEqual(result, {verified: true, runAcknowledged: false}); assert.ok(port.committed); assert.ok(port.closed);
  }
});

test('lost WRITE acknowledgement stops without retry or commit', async () => {
  const port = new PortFixture(), client = updater(port); await client.connect();
  port.filter = req => req[6] === 0x72;
  await assert.rejects(client.flash(new Uint8Array(1000)), /响应超时/);
  assert.deepEqual(port.requests.map(r => r[6]), [0x70, 0x71, 0x72]);
  assert.equal(port.committed, false); assert.ok(port.closed);
});

test('corrupt response CRC and serial disconnect stop after first affected write', async () => {
  for (const action of ['crc', 'disconnect']) {
    const port = new PortFixture(), client = updater(port); await client.connect();
    port.filter = req => {
      if (req[6] !== 0x72) return false;
      if (action === 'disconnect') port.controller.error(new Error('unplugged'));
      else { const b = encodeFrame(req[4] + 256 * req[5], 0x72, words(248), 1); b[b.length - 1] ^= 1; port.controller.enqueue(b); }
      return true;
    };
    await assert.rejects(client.flash(new Uint8Array(1000))); assert.equal(port.requests.filter(r => r[6] === 0x72).length, 1); assert.equal(port.started, false);
  }
});

test('hanging write poisons handshake session and is never retried', async () => {
  const port = new PortFixture(); let writes = 0;
  port.writable = new WritableStream({write: () => { writes++; return new Promise(() => {}); }});
  await assert.rejects(updater(port, {timeoutMs: 10}).connect(), /超时/);
  assert.equal(writes, 1);
  assert.ok(port.closed, 'port close is attempted even if stream abort remains pending');
});

test('a hanging reader cancellation still releases locks and attempts port close', async () => {
  const port = new PortFixture();
  port.readable = new ReadableStream({start: controller => { port.controller = controller; }, cancel: () => new Promise(() => {})});
  const client = updater(port); await client.connect(); await client.close();
  assert.ok(port.closed); assert.equal(port.readable.locked, false); assert.equal(port.writable.locked, false);
});

test('oversized application rejected before BEGIN', async () => {
  const port = new PortFixture(), client = updater(port); await client.connect();
  await assert.rejects(client.flash(new Uint8Array(APP_CAPACITY + 1)), /108 KiB/);
  assert.deepEqual(port.requests.map(r => r[6]), [0x70]); await client.close();
});
