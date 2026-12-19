import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {webcrypto} from 'node:crypto';
import test from 'node:test';
import {loadRelease, validateManifest} from '../../web/flash/release.js';
import {crc32} from '../../web/flash/serial.js';
import {createHash} from 'node:crypto';

const binary = Uint8Array.from({length: 1025}, (_, i) => i & 255);
const manifest = {schemaVersion: 2, role: 'update', minBootloaderProtocol: 1, board: 'FD21C RevC4.6', chip: 'CH32V305RBT6', version: '0.7.0', filename: 'firmware/fd21c-revc4.6-v0.7.0-app.bin', size: binary.length, sha256: createHash('sha256').update(binary).digest('hex'), crc32: crc32(binary), flashAddress: 0x08004000, flashCapacity: 110592};
const baseUrl = 'http://localhost:8765/flasher/';

function fetchAssets({metadata = manifest, bytes = binary, manifestStatus = 200, binaryStatus = 200} = {}) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({url: String(url), options});
    return String(url).endsWith('-manifest.json')
      ? new Response(JSON.stringify(metadata), {status: manifestStatus})
      : new Response(bytes, {status: binaryStatus});
  };
  return {calls, fetchImpl, cryptoImpl: webcrypto, baseUrl};
}

test('validated BIN has the declared length and SHA-256; requests are local and uncached', async () => {
  const fixture = fetchAssets();
  const result = await loadRelease(fixture);
  assert.equal(result.version, '0.7.0');
  assert.equal(result.size, binary.length);
  assert.equal(result.sha256, manifest.sha256);
  assert.deepEqual(result.bytes, binary);
  assert.deepEqual(fixture.calls.map(call => call.url), [
    `${baseUrl}update-manifest.json`, `${baseUrl}${manifest.filename}`,
  ]);
  assert.ok(fixture.calls.every(call => call.options.cache === 'no-store' && call.options.redirect === 'error'));
});

for (const [label, change] of [
  ['wrong schema', {schemaVersion: 1}],
  ['wrong role', {role: 'install'}],
  ['wrong bootloader protocol', {minBootloaderProtocol: 2}],
  ['missing crc32', {crc32: undefined}],
  ['wrong PCB', {board: 'FD21C RevC4.5'}],
  ['wrong chip', {chip: 'CH32V307'}],
  ['nonzero flash offset', {flashAddress: 4096}],
  ['incorrect capacity', {flashCapacity: 288 * 1024}],
  ['empty BIN', {size: 0}],
  ['oversized BIN', {size: 131073}],
  ['non-integer size', {size: 12.5}],
  ['string size', {size: '19372'}],
  ['missing hash', {sha256: undefined}],
  ['bad hash syntax', {sha256: 'not-a-hash'}],
  ['remote URL', {filename: 'https://other.invalid/image.bin'}],
  ['directory escape', {filename: '../image.bin'}],
  ['unexpected file version', {filename: 'firmware/fd21c-revc4.6-v0.5.0.bin'}],
  ['invalid version', {version: '../0.6.0'}],
]) {
  test(`rejects ${label} before fetching firmware`, async () => {
    const fixture = fetchAssets({metadata: {...manifest, ...change}});
    await assert.rejects(loadRelease(fixture));
    assert.equal(fixture.calls.length, 1);
  });
}

test('rejects wrong manifest root types', () => {
  for (const input of [null, [], 'firmware', 42]) assert.throws(() => validateManifest(input));
});

test('rejects a truncated image', async () => {
  await assert.rejects(loadRelease(fetchAssets({bytes: binary.slice(0, -1)})), /长度/);
});

test('rejects modified bytes even if the length matches', async () => {
  const corrupted = binary.slice();
  corrupted[1024] ^= 1;
  await assert.rejects(loadRelease(fetchAssets({bytes: corrupted})), /SHA-256/);
});

test('rejects HTTP errors for both resources', async () => {
  await assert.rejects(loadRelease(fetchAssets({manifestStatus: 404})), /HTTP 404/);
  await assert.rejects(loadRelease(fetchAssets({binaryStatus: 503})), /HTTP 503/);
});

test('rejects file URLs and missing Web Crypto before fetching', async () => {
  const fixture = fetchAssets();
  await assert.rejects(loadRelease({...fixture, baseUrl: 'file:///tmp/site/'}), /双击/);
  await assert.rejects(loadRelease({...fixture, cryptoImpl: {}}), /Web Crypto/);
  assert.equal(fixture.calls.length, 0);
});

test('times out and aborts a hanging fetch even if it ignores the signal', {timeout: 1000}, async () => {
  let signal;
  let calls = 0;
  let finishLate;
  const fetchImpl = (_url, options) => {
    calls += 1;
    signal = options.signal;
    return new Promise(resolve => { finishLate = resolve; });
  };
  await assert.rejects(loadRelease({fetchImpl, cryptoImpl: webcrypto, baseUrl, timeoutMs: 10}), /加载超时/);
  assert.equal(signal.aborted, true);
  finishLate(new Response(JSON.stringify(manifest)));
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(calls, 1, 'late response must not start the firmware download');
});

test('times out and aborts a hanging firmware arrayBuffer body', {timeout: 1000}, async () => {
  const signals = [];
  const fetchImpl = async (url, options) => {
    signals.push(options.signal);
    return String(url).endsWith('-manifest.json')
      ? new Response(JSON.stringify(manifest))
      : {ok: true, arrayBuffer: () => new Promise(() => {})};
  };
  await assert.rejects(loadRelease({fetchImpl, cryptoImpl: webcrypto, baseUrl, timeoutMs: 10}), /加载超时/);
  assert.equal(signals.length, 2);
  assert.equal(signals[0], signals[1], 'both requests use one total deadline');
  assert.equal(signals[1].aborted, true);
});

test('times out and aborts a hanging manifest JSON body', {timeout: 1000}, async () => {
  let signal;
  const fetchImpl = async (_url, options) => {
    signal = options.signal;
    return {ok: true, json: () => new Promise(() => {})};
  };
  await assert.rejects(loadRelease({fetchImpl, cryptoImpl: webcrypto, baseUrl, timeoutMs: 10}), /加载超时/);
  assert.equal(signal.aborted, true);
});

test('clears the deadline after success and ordinary failure', {timeout: 1000}, async () => {
  const success = fetchAssets();
  const failure = fetchAssets({manifestStatus: 404});
  await loadRelease({...success, timeoutMs: 30});
  await assert.rejects(loadRelease({...failure, timeoutMs: 30}), /HTTP 404/);
  await new Promise(resolve => setTimeout(resolve, 50));
  for (const fixture of [success, failure]) {
    assert.ok(fixture.calls.every(call => !call.options.signal.aborted));
  }
});


test('install role permits only zero-address complete image and has independent manifest', async () => {
  const metadata = {...manifest, role: 'install', flashAddress: 0, flashCapacity: 131072, filename: 'firmware/fd21c-revc4.6-v0.7.0-install.bin'};
  const fixture = fetchAssets({metadata});
  const result = await loadRelease({...fixture, mode: 'install'});
  assert.equal(result.role, 'install');
  assert.equal(result.flashAddress, 0);
  assert.equal(fixture.calls[0].url, `${baseUrl}install-manifest.json`);
  await assert.rejects(loadRelease({...fetchAssets({metadata}), mode: 'update'}));
});

test('CRC32 mismatch rejects bytes even when SHA-256 is valid', async () => {
  await assert.rejects(loadRelease(fetchAssets({metadata: {...manifest, crc32: manifest.crc32 ^ 1}})), /CRC32/);
});

for (const mode of ['update', 'install']) test(`published ${mode} manifest and BIN pass the real release loader`, async () => {
  const metadata = JSON.parse(await readFile(new URL(`../../web/flash/${mode}-manifest.json`, import.meta.url), 'utf8'));
  validateManifest(metadata, mode);
  const bytes = new Uint8Array(await readFile(new URL(`../../web/flash/${metadata.filename}`, import.meta.url)));
  const result = await loadRelease({...fetchAssets({metadata, bytes}), mode});
  assert.equal(result.role, mode); assert.equal(result.version, metadata.version);
  assert.equal(result.size, bytes.length); assert.deepEqual(result.bytes, bytes);
  if (mode === 'install') {
    const appMetadata = JSON.parse(await readFile(new URL('../../web/flash/update-manifest.json', import.meta.url), 'utf8'));
    const app = new Uint8Array(await readFile(new URL(`../../web/flash/${appMetadata.filename}`, import.meta.url)));
    assert.deepEqual(bytes.slice(0x4000, 0x4000 + app.length), app, 'install image must contain the same linked application');
    const header = bytes.slice(0x1f000, 0x1f020), view = new DataView(header.buffer);
    assert.equal(header.length, 32); assert.equal(view.getUint32(0, true), 0x50414446);
    assert.equal(view.getUint32(4, true), 1); assert.equal(view.getUint32(8, true), app.length);
    assert.equal(view.getUint32(12, true), crc32(app)); assert.equal(view.getUint32(16, true), 0xc4063050);
    assert.equal(view.getUint32(20, true), 0x08004000); assert.equal(view.getUint32(24, true), crc32(header.slice(0, 24)));
    assert.equal(view.getUint32(28, true), 0x54494d43);
  }
});


import {loadFactory} from '../../web/flash/release.js';
test('customer UI shows the unmarked map and no custom import', async ()=>{
 const html=await readFile(new URL('../../web/flash/index.html',import.meta.url),'utf8');
 assert.ok(html.includes('../assets/map.svg') && !html.includes('local-firmware-input'));
});
for (const mode of ['install','update']) test('factory pair only '+mode,async()=>{
 const metadata=JSON.parse(await readFile(new URL('../../web/flash/'+mode+'-manifest.json',import.meta.url),'utf8'));
 const bytes=new Uint8Array(await readFile(new URL('../../web/flash/'+metadata.filename,import.meta.url)));
 assert.equal((await loadFactory({...fetchAssets({metadata,bytes}),mode})).sha256,metadata.sha256);
 bytes[12]^=1;
 const forged={...metadata,sha256:createHash('sha256').update(bytes).digest('hex'),crc32:crc32(bytes)};
 await assert.rejects(loadFactory({...fetchAssets({metadata:forged,bytes}),mode}),/量产/);
});
