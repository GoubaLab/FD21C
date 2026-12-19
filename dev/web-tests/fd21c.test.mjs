import test from 'node:test';
import assert from 'node:assert/strict';

import {
  Command, DeviceState, Fd21cLink, FrameParser, Info, StateFlag, Status, crc16, encodeFrame, serialFromUid,
} from '../../web/flash/fd21c.js';
import { ch341BaudValue } from '../../web/flash/ch341.js';

const hex = (text) => Uint8Array.from(text.match(/../g) ?? [], (pair) => parseInt(pair, 16));
const toHex = (bytes) => Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');

// Captured from the assembled board (firmware 0.7.x) during bring-up.
const INFO_PAYLOAD = hex('464432310100070000449508006cdc028000200007400001ff01000052657643342e3600');
const INFO_FRAME = hex('46440101341201002400464432310100070000449508006cdc028000200007400001ff01000052657643342e3600fd80');
// Synthetic test vector; not read from a real board.
const UID_BYTES = hex('00112233445566778899AABB');

test('INFO request encodes exactly like the reference implementation', () => {
  const frame = encodeFrame({ sequence: 0x1234, command: Command.INFO });
  // fd21c.protocol.Frame(0, 0x1234, 0x01).encode()
  assert.equal(toHex(frame), '46440100341201000000ad69');
});

test('CRC16 matches CCITT-FALSE used by the firmware', () => {
  // Cross-checked against binascii.crc_hqx(data, 0xffff), the host-side reference.
  assert.equal(crc16(hex('0100')), 0x2e3e);
  assert.equal(crc16(new Uint8Array(0)), 0xffff);
});

test('parser accepts a real INFO response frame', () => {
  const parser = new FrameParser();
  const frames = parser.feed(INFO_FRAME);
  assert.equal(frames.length, 1);
  assert.equal(frames[0].kind, 1);
  assert.equal(frames[0].sequence, 0x1234);
  assert.equal(frames[0].command, Command.INFO);
  assert.equal(toHex(frames[0].payload), toHex(INFO_PAYLOAD));
});

test('parser skips GoodFET announcements before the sync marker', () => {
  const parser = new FrameParser();
  const announce = Uint8Array.from([0x00, 0x7f, 0x16, 0x00, ...Buffer.from('http://goodfet.sf.net/'), 0x00]);
  const frames = parser.feed(new Uint8Array([...announce, ...INFO_FRAME]));
  assert.equal(frames.length, 1);
  assert.equal(frames[0].command, Command.INFO);
  assert.ok(parser.discarded > 0);
});

test('parser rejects a corrupted CRC and recovers on the next frame', () => {
  const broken = INFO_FRAME.slice();
  broken[broken.length - 1] ^= 0xff;
  const parser = new FrameParser();
  assert.equal(parser.feed(broken).length, 0);
  const frames = parser.feed(INFO_FRAME);
  assert.equal(frames.length, 1);
  assert.equal(frames[0].command, Command.INFO);
});

test('parser waits for a split frame', () => {
  const parser = new FrameParser();
  assert.equal(parser.feed(INFO_FRAME.subarray(0, 7)).length, 0);
  assert.equal(parser.feed(INFO_FRAME.subarray(7, 20)).length, 0);
  assert.equal(parser.feed(INFO_FRAME.subarray(20)).length, 1);
});

test('INFO payload decodes to the expected fields', () => {
  const info = new Info(INFO_PAYLOAD);
  assert.equal(info.magic, 'FD21');
  assert.equal(info.protocol, 1);
  assert.equal(info.firmware, '0.7.0');
  assert.equal(info.sysclk, 144000000);
  assert.equal(info.usbclk, 48000000);
  assert.equal(info.flashKib, 128);
  assert.equal(info.ramKib, 32);
  assert.equal(info.maxEndpoint, 7);
  assert.equal(info.maxPacket, 64);
  assert.equal(info.maxPayload, 256);
  assert.equal(info.features, 0x1ff);
  assert.equal(info.pcb, 'RevC4.6');
  assert.equal(info.unifiedLink, true);
  assert.equal(info.clocksOk, true);
});

test('serial derives from the factory UID', () => {
  assert.equal(serialFromUid(UID_BYTES), 'FD21C-00112233445566778899AABB');
});

test('CH341 divisor words match the Linux driver maths', () => {
  // 115200: prescaler 3, fact 0, div 52 -> (0x100-52)<<8 | 3 | BIT(7)
  assert.equal(ch341BaudValue(115200, 0x31), 0xcc83);
  // 921600: prescaler 3, fact 1, div 13 -> (0x100-13)<<8 | 1<<2 | 3 | BIT(7)
  assert.equal(ch341BaudValue(921600, 0x31), 0xf387);
  // Older chips (<= 0x27) must not set the buffering bit.
  assert.equal(ch341BaudValue(115200, 0x27), 0xcc03);
  assert.throws(() => ch341BaudValue(0), RangeError);
});

function mockTransport({ infoPayload = INFO_PAYLOAD, uid = UID_BYTES } = {}) {
  const queue = [];
  const state = { baud: 115200, switchCount: 0, written: [] };

  const respond = (frame) => {
    let payload = new Uint8Array();
    switch (frame.command) {
      case Command.INFO: payload = infoPayload; break;
      case Command.UID: payload = uid; break;
      case Command.LINK_OPEN: payload = frame.payload.slice(); break;
      case Command.LINK_CONFIRM: payload = frame.payload.slice(); break;
      case Command.LINK_RELEASE: payload = frame.payload.slice(); break;
      case Command.PING: payload = frame.payload.slice(); break;
      default: break;
    }
    queue.push(...encodeFrame({ kind: 1, sequence: frame.sequence, command: frame.command, payload }));
  };

  return {
    state,
    async write(bytes) {
      const [frame] = new FrameParser().feed(bytes);
      if (!frame) throw new Error('mock transport received an unparsable frame');
      state.written.push(frame.command);
      respond(frame);
      return bytes.length;
    },
    async readAtLeast(length) {
      if (queue.length === 0) return new Uint8Array(0);
      return new Uint8Array(queue.splice(0, length));
    },
    async setBaudrate(baud) {
      state.baud = baud;
      state.switchCount += 1;
    },
  };
}

test('link performs INFO → LINK_OPEN → baud switch → LINK_CONFIRM', async () => {
  const transport = mockTransport();
  const link = new Fd21cLink(transport, { baud: 921600, timeoutMs: 200 });
  await link.open();

  assert.equal(link.info.firmware, '0.7.0');
  assert.equal(link.sessionBaud, 921600);
  assert.equal(transport.state.switchCount, 1);
  assert.deepEqual(transport.state.written.slice(0, 4),
    [Command.INFO, Command.LINK_OPEN, Command.LINK_CONFIRM]);

  assert.equal(serialFromUid(await link.uid()), 'FD21C-00112233445566778899AABB');
  await link.close();
  assert.equal(transport.state.baud, 115200);
});

test('link rejects a device that is not RevC4.6', async () => {
  const wrongPayload = INFO_PAYLOAD.slice();
  wrongPayload.set(Buffer.from('RevC9.9'), 28);
  const transport = mockTransport({ infoPayload: wrongPayload });
  const link = new Fd21cLink(transport, { timeoutMs: 200 });
  await assert.rejects(() => link.open(), /PCB 版本不匹配/);
});

test('link reports firmware status codes as errors', async () => {
  const transport = mockTransport();
  transport.write = async (bytes) => {
    const [frame] = new FrameParser().feed(bytes);
    const reply = encodeFrame({ kind: 1, sequence: frame.sequence, command: frame.command, status: Status.STATE });
    // Re-use the queue through readAtLeast by stashing the reply.
    transport.pendingReply = reply;
    return bytes.length;
  };
  transport.readAtLeast = async () => {
    const reply = transport.pendingReply;
    transport.pendingReply = undefined;
    return reply ? reply : new Uint8Array(0);
  };
  const link = new Fd21cLink(transport, { timeoutMs: 200 });
  await assert.rejects(() => link.readInfo(), /status=4/);
});

function makeStatePayload({ flags = StateFlag.CLOCK_OK | StateFlag.TARGET_PRESENT, uptimeMs = 12345, rxErrors = 0, eventOverflows = 0 } = {}) {
  const bytes = new Uint8Array(24);
  const view = new DataView(bytes.buffer);
  view.setUint32(0, flags, true);
  view.setUint32(4, uptimeMs, true);
  view.setUint32(8, rxErrors, true);
  view.setUint32(12, eventOverflows, true);
  bytes[20] = 1;
  bytes[21] = 7;
  return bytes;
}

test('DeviceState decodes 24-byte STATE payload flags and counters', () => {
  const state = new DeviceState(makeStatePayload({ flags: StateFlag.CLOCK_OK | StateFlag.TARGET_PRESENT | StateFlag.FAULT, rxErrors: 2, eventOverflows: 1 }));
  assert.equal(state.clockOk, true);
  assert.equal(state.targetPresent, true);
  assert.equal(state.fault, true);
  assert.equal(state.rxErrors, 2);
  assert.equal(state.eventOverflows, 1);
  assert.equal(state.configuration, 1);
  assert.equal(state.address, 7);
});

test('link selftest runs PING, STATE, UID and locateBoard blinks ACT LED', async () => {
  const statePayload = makeStatePayload();
  const ledMasks = [];
  const queue = [];
  const transport = {
    async write(bytes) {
      const [frame] = new FrameParser().feed(bytes);
      let payload = new Uint8Array();
      if (frame.command === Command.INFO) payload = INFO_PAYLOAD;
      else if (frame.command === Command.UID) payload = UID_BYTES;
      else if (frame.command === Command.STATE) payload = statePayload;
      else if (frame.command === Command.LEDS) { ledMasks.push(frame.payload[0]); }
      else if (frame.command === Command.PING || frame.command === Command.LINK_OPEN || frame.command === Command.LINK_CONFIRM || frame.command === Command.LINK_RELEASE) {
        payload = frame.payload.slice();
      }
      queue.push(...encodeFrame({ kind: 1, sequence: frame.sequence, command: frame.command, payload }));
      return bytes.length;
    },
    async readAtLeast(length) {
      return queue.length ? new Uint8Array(queue.splice(0, length)) : new Uint8Array(0);
    },
    async setBaudrate() {},
  };

  const link = new Fd21cLink(transport, { baud: 921600, timeoutMs: 200 });
  await link.open();
  const result = await link.selftest();
  assert.equal(result.passed, true);
  assert.equal(result.ping.bytes, 8);
  assert.equal(result.state.targetPresent, true);
  assert.equal(result.serial, 'FD21C-00112233445566778899AABB');

  await link.locateBoard({ flashes: 2, intervalMs: 1, sleep: async () => {} });
  assert.deepEqual(ledMasks, [0x03, 0x01, 0x03, 0x01]);
  await link.close();
});
