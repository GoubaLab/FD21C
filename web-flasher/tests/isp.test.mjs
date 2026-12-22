import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {IspFlasher, WebUsbTransport, parseResponse, parseConfig, packet, prepareImage} from '../isp.js';

// Resolve the published image through its manifest so a firmware version bump
// does not require editing this test.
const installManifest = JSON.parse(await readFile(new URL('../install-manifest.json', import.meta.url), 'utf8'));
const installImageUrl = new URL(`../${installManifest.filename}`, import.meta.url);

const reply = (cmd, payload, status = 0) => Uint8Array.of(cmd, status, payload.length, 0, ...payload);
// Known valid UID: LE16 0x0201 + 0x0403 + 0x0605 = 0x0c09.
const CONFIG = Uint8Array.from([
  0x1f, 0, 0xa5, 0x5a, 0xff, 0, 0, 0xff, 0, 0xff, 0xff, 0xff, 0xff, 0xff,
  0, 2, 6, 0, 1, 2, 3, 4, 5, 6, 9, 12,
]);
const KEY = [42, 42, 42, 42, 42, 42, 42, 122];

class RomFixture {
  constructor() {
    this.requests = [];
    this.memory = new Uint8Array(128 * 1024).fill(0x72);
    this.config = CONFIG.slice();
    this.chip = [0x50, 0x17];
    this.hook = () => null;
    this.closed = false;
    this.erased = false;
    this.marker = false;
  }
  async open() { this.closed = false; }
  async close() { this.closed = true; }
  async exchange(request) {
    assert.equal(this.closed, false);
    this.requests.push(request.slice());
    const override = this.hook(request);
    if (override) return override;
    assert.equal(request[1] + request[2] * 256, request.length - 3);
    assert.ok(request.length <= 64);
    const cmd = request[0];
    if (cmd === 0xa1) {
      assert.equal(Buffer.from(request.slice(5)).toString(), 'MCU ISP & WCH.CN');
      return reply(cmd, this.chip);
    }
    if (cmd === 0xa7) return reply(cmd, this.config);
    if (cmd === 0xa3) {
      assert.deepEqual(request.slice(3), new Uint8Array(30));
      return reply(cmd, [160, 0]); // Sum(KEY) mod 256, two-byte ROM response.
    }
    if (cmd === 0xa4) {
      const sectors = new DataView(request.buffer, request.byteOffset).getUint32(3, true);
      assert.ok(sectors >= 8 && sectors <= 128);
      this.memory.fill(255, 0, sectors * 1024);
      this.erased = true;
      return reply(cmd, [0, 0]);
    }
    if (cmd === 0xa5 || cmd === 0xa6) {
      assert.ok(this.erased);
      const address = new DataView(request.buffer, request.byteOffset).getUint32(3, true);
      const data = request.slice(8).map((value, i) => value ^ KEY[i % 8]);
      assert.ok(address + data.length <= this.memory.length);
      if (cmd === 0xa5) {
        if (!data.length) this.marker = address;
        this.memory.set(data, address);
      } else {
        assert.ok(this.marker, 'program must be finalized before verify');
        if (!data.every((value, i) => this.memory[address + i] === value)) return reply(cmd, [0xfb, 0]);
      }
      return reply(cmd, [0, 0]);
    }
    assert.fail(`Unexpected / disallowed command ${cmd.toString(16)}`);
  }
}
const make = (rom = new RomFixture(), callbacks = {}) => ({rom,
  flasher: new IspFlasher(rom, {...callbacks, sleep: async () => {}})});
const noErase = (rom) => assert.equal(rom.requests.some(request => request[0] === 0xa4), false);

test('wire request and response golden bytes; rejects truncated/misrouted/failed replies', () => {
  assert.deepEqual([...packet(0xa7, Uint8Array.of(0x1f, 0))], [0xa7, 2, 0, 0x1f, 0]);
  assert.deepEqual([...parseResponse(Uint8Array.of(0xa1, 0x82, 2, 0, 0x50, 0x17), 0xa1)], [0x50, 0x17]);
  for (const bytes of [[0xa5, 0, 2], [0xa6, 0, 1, 0, 0], [0xa5, 0, 2, 0, 0], [0xa5, 0x82, 1, 0, 0], [0xa5, 0xfe, 1, 0, 0]]) {
    assert.throws(() => parseResponse(Uint8Array.from(bytes), 0xa5));
  }
});

test('UID checksum, exact XOR key and bootloader display', () => {
  const info = parseConfig(CONFIG);
  assert.deepEqual([...info.key], KEY);
  assert.equal(info.bootloaderVersion, '02.60');
  for (const offset of [0, 1, 2, 3, 10, 11, 12, 13, 18, 25]) {
    const altered = CONFIG.slice(); altered[offset] ^= 1;
    assert.throws(() => parseConfig(altered), `config offset ${offset}`);
  }
  assert.throws(() => parseConfig(CONFIG.slice(0, 25)));
});

test('connect only probes; wrong chip, malformed UID and protected devices never erase', async () => {
  const good = make();
  const info = await good.flasher.connect();
  assert.equal(info.chipName, 'CH32V305RBT6');
  assert.deepEqual(good.rom.requests.map(value => value[0]), [0xa1, 0xa1, 0xa7]);
  for (const change of [rom => {rom.chip[0] = 0x70;}, rom => {rom.chip[1] = 0x19;},
    rom => {rom.config[2] = 0;}, rom => {rom.config[10] = 0;}, rom => {rom.config[24] = 0;}]) {
    const {rom, flasher} = make(); change(rom);
    await assert.rejects(flasher.connect()); noErase(rom); assert.ok(rom.closed);
  }
});

test('released v0.6.0 image programs, finalizes and verifies all padded bytes', async () => {
  const progress = [];
  const {rom, flasher} = make(undefined, {onProgress: p => progress.push(p)});
  const image = new Uint8Array(await readFile(new URL('../firmware/fd21c-revc4.6-v0.6.0.bin', import.meta.url)));
  await flasher.connect();
  assert.deepEqual(await flasher.flash(image), {verified: true});
  assert.deepEqual(rom.memory.slice(0, image.length), image);
  assert.ok(rom.memory.slice(image.length, 19456).every(v => v === 0));
  assert.equal(rom.marker, 19456);
  assert.ok(rom.closed);
  assert.equal(progress.at(-1).phase, 'verify');
  assert.equal(progress.at(-1).completed, 19456);
  assert.ok(rom.requests.every(r => [0xa1, 0xa7, 0xa3, 0xa4, 0xa5, 0xa6].includes(r[0])));
});

test(`released v${installManifest.version} install image programs and verifies across 64 KiB through the metadata tail`, async () => {
  const progress = [], {rom, flasher} = make(undefined, {onProgress: p => progress.push(p)});
  const image = new Uint8Array(await readFile(installImageUrl));
  assert.equal(image.length, 127008);
  await flasher.connect();
  assert.deepEqual(await flasher.flash(image), {verified: true});
  assert.deepEqual(rom.memory.slice(0, image.length), image);
  assert.ok(rom.memory.slice(image.length, 128000).every(v => v === 0));
  assert.ok(rom.memory.slice(128000, 129024).every(v => v === 0xff), 'the documented additional erase sector stays erased');
  assert.ok(rom.memory.slice(129024).every(v => v === 0x72), 'erase stops at sector 126');
  assert.equal(rom.marker, 128000); assert.ok(rom.closed);
  const address = req => new DataView(req.buffer, req.byteOffset).getUint32(3, true);
  for (const command of [0xa5, 0xa6]) {
    const packets = rom.requests.filter(req => req[0] === command && req.length > 8);
    let next = 0;
    for (const req of packets) { assert.equal(address(req), next); next += req.length - 8; }
    assert.equal(next, 128000, 'all padded bytes are covered exactly once');
    assert.ok(packets.some(req => address(req) < 0x10000 && address(req) + req.length - 8 > 0x10000), 'packet crosses the 64 KiB address boundary');
    assert.ok(packets.some(req => address(req) <= 0x1f01f && address(req) + req.length - 8 > 0x1f01f), 'metadata commit tail is included');
  }
  assert.equal(progress.at(-1).phase, 'verify'); assert.equal(progress.at(-1).completed, 128000);
});

test(`v${installManifest.version} install readback detects corruption above 64 KiB and at the commit marker tail`, async () => {
  const image = new Uint8Array(await readFile(installImageUrl));
  for (const offset of [0x10000, 0x1f01f]) {
    const {rom, flasher} = make(); await flasher.connect(); let corrupted = false;
    rom.hook = req => { if (req[0] === 0xa6 && !corrupted) { rom.memory[offset] ^= 1; corrupted = true; } return null; };
    await assert.rejects(flasher.flash(image), /操作失败/);
    assert.equal(corrupted, true); assert.ok(rom.closed);
    const failed = rom.requests.at(-1), start = new DataView(failed.buffer, failed.byteOffset).getUint32(3, true);
    assert.equal(failed[0], 0xa6); assert.ok(start <= offset && start + failed.length - 8 > offset);
  }
});

test('partial/sector/full-capacity images respect byte and erase boundaries', async () => {
  for (const size of [8, 55, 56, 57, 1024, 1025, 131071, 131072]) {
    const image = Uint8Array.from({length: size}, (_, i) => (i * 17) & 255);
    const {rom, flasher} = make(); await flasher.connect(); await flasher.flash(image);
    assert.deepEqual(rom.memory.slice(0, size), image);
    assert.equal(rom.marker, Math.ceil(size / 1024) * 1024);
  }
  for (const image of [new Uint8Array(), new Uint8Array(7), new Uint8Array(131073), [1, 2, 3]]) {
    assert.throws(() => prepareImage(image));
  }
});

test('identity change between connect and flash aborts before key/erase', async () => {
  const {rom, flasher} = make(); await flasher.connect();
  rom.config[18] += 1; rom.config[24] += 1; // Different but valid UID.
  await assert.rejects(flasher.flash(new Uint8Array(8)), /身份/); noErase(rom);
});

test('bad key acknowledgement aborts before erase', async () => {
  for (const response of [[], [161, 0], [160, 1], [160, 0, 0]]) {
    const {rom, flasher} = make(); await flasher.connect();
    rom.hook = req => req[0] === 0xa3 ? reply(0xa3, response) : null;
    await assert.rejects(flasher.flash(new Uint8Array(8)), /握手/); noErase(rom);
  }
});

test('one-byte key acknowledgement is supported', async () => {
  const {rom, flasher} = make(); await flasher.connect();
  rom.hook = req => req[0] === 0xa3 ? reply(0xa3, [160]) : null;
  assert.deepEqual(await flasher.flash(new Uint8Array(8)), {verified: true});
});

for (const cmd of [0xa4, 0xa5, 0xa6]) {
  test(`ROM rejection in command 0x${cmd.toString(16)} stops immediately and invalidates session`, async () => {
    const {rom, flasher} = make(); await flasher.connect();
    rom.hook = req => req[0] === cmd ? reply(cmd, [0xfb, 0]) : null;
    await assert.rejects(flasher.flash(new Uint8Array(8)), /操作失败/);
    assert.equal(rom.requests.at(-1)[0], cmd);
    assert.ok(rom.closed);
    await assert.rejects(flasher.flash(new Uint8Array(8)), /重新连接/);
  });
}

test('verify detects corrupted device memory', async () => {
  const {rom, flasher} = make(); await flasher.connect();
  rom.hook = req => {
    if (req[0] === 0xa6) rom.memory[0] ^= 1;
    return null;
  };
  await assert.rejects(flasher.flash(new Uint8Array(8)), /操作失败/);
});

test('flash snapshots caller bytes before starting async operations', async () => {
  const input = new Uint8Array(8).fill(0x12);
  const {rom, flasher} = make(undefined, {onProgress: () => input.fill(0x34)});
  await flasher.connect();
  await flasher.flash(input);
  assert.deepEqual([...rom.memory.slice(0, 8)], new Array(8).fill(0x12));
});

class UsbFixture {
  constructor() {
    this.vendorId = 0x1a86; this.productId = 0x55e0; this.opened = false;
    const alt = {alternateSetting: 0, endpoints: ['in', 'out'].map(direction => ({endpointNumber: 2, direction, type: 'bulk', packetSize: 64}))};
    this.configuration = {configurationValue: 1, interfaces: [{interfaceNumber: 0, alternates: [alt], alternate: alt}]};
  }
  async open() { this.opened = true; }
  async close() { this.opened = false; }
  async claimInterface(i) { assert.equal(i, 0); }
  async releaseInterface(i) { assert.equal(i, 0); }
  async transferOut(ep, req) { assert.equal(ep, 2); this.req = req; return {status: 'ok', bytesWritten: req.length}; }
  async transferIn(ep, size) {
    assert.equal(ep, 2); assert.equal(size, 64);
    // Non-zero DataView offset checks that adjacent buffer bytes never leak in.
    const buf = Uint8Array.of(99, 0xa1, 0, 2, 0, 0x50, 0x17, 88);
    return {status: 'ok', data: new DataView(buf.buffer, 1, 6)};
  }
}

test('WebUSB adapter opens exact interface, checks transfers and respects DataView offsets', async () => {
  const device = new UsbFixture(); const transport = new WebUsbTransport(device);
  await transport.open();
  assert.deepEqual([...await transport.exchange(Uint8Array.of(0xa1, 0, 0))], [0xa1, 0, 2, 0, 0x50, 0x17]);
  await transport.close(); assert.equal(device.opened, false);
});

test('wrong USB device or endpoint is refused', async () => {
  for (const mutate of [d => {d.productId = 0x7523;}, d => {d.configuration.interfaces[0].alternates[0].endpoints[0].endpointNumber = 1;}]) {
    const device = new UsbFixture(); mutate(device);
    await assert.rejects(new WebUsbTransport(device).open());
  }
});

test('short writes, stalls and timeout invalidate transport without retry', async () => {
  for (const mutate of [
    d => {d.transferOut = async () => ({status: 'ok', bytesWritten: 1});},
    d => {d.transferIn = async () => ({status: 'stall'});},
    d => {d.transferIn = async () => new Promise(() => {});},
  ]) {
    const device = new UsbFixture(); mutate(device);
    const transport = new WebUsbTransport(device, {timeoutMs: 20}); await transport.open();
    await assert.rejects(transport.exchange(Uint8Array.of(0xa1, 0, 0)));
    assert.equal(transport.ready, false);
    await assert.rejects(transport.exchange(Uint8Array.of(0xa1, 0, 0)), /会话不可用/);
  }
});

test('concurrent transfer is rejected', async () => {
  const device = new UsbFixture(); let finish;
  device.transferOut = () => new Promise(resolve => {finish = resolve;});
  const transport = new WebUsbTransport(device); await transport.open();
  const first = transport.exchange(Uint8Array.of(0xa1, 0, 0));
  await assert.rejects(transport.exchange(Uint8Array.of(0xa1, 0, 0)), /会话不可用/);
  finish({status: 'ok', bytesWritten: 3}); await first; await transport.close();
});
