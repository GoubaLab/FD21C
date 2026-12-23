import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import { t } from '../../web/flash/i18n.js';

// Exercise the real UI controller in an isolated context. Only imports and browser
// boundaries are replaced; no controller state or private functions are exported.
const appSource = (await readFile(new URL('../../web/flash/app.js', import.meta.url), 'utf8'))
  .replace(/^import\s.*?;\r?\n/gm, '');
const html = await readFile(new URL('../../web/flash/index.html', import.meta.url), 'utf8');

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

async function flush() {
  // A turn of the host event loop drains the VM's resolved-promise continuations.
  await new Promise((resolve) => setImmediate(resolve));
}

function makeHarness(options = {}) {
  let inGesture = false;
  class EventTarget {
    constructor() { this.listeners = new Map(); }
    addEventListener(type, callback) {
      if (!this.listeners.has(type)) this.listeners.set(type, []);
      this.listeners.get(type).push(callback);
    }
    fire(type, event = {}, gesture = false) {
      const results = [];
      inGesture = gesture;
      try {
        for (const listener of this.listeners.get(type) || []) results.push(listener(event));
      } finally { inGesture = false; }
      return Promise.all(results);
    }
  }
  class Element extends EventTarget {
    constructor(id, attributes = '') {
      super();
      this.id = id;
      this.textContent = '';
      this.hidden = /\bhidden\b/.test(attributes);
      this.disabled = /\bdisabled\b/.test(attributes);
      this.checked = false;
      this.value = 0;
      this.scrollTop = 0;
      this.scrollHeight = 0;
      const classes = new Set();
      this.classList = {
        toggle(name, force) {
          const add = force === undefined ? !classes.has(name) : Boolean(force);
          if (add) classes.add(name); else classes.delete(name);
          return add;
        },
        contains(name) { return classes.has(name); },
      };
    }
    setAttribute(key, value) { this[key] = value; }
    click() {
      if (this.disabled) return Promise.resolve([]);
      return this.fire('click', { target: this }, true);
    }
  }
  const nodes = new Map();
  for (const match of html.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    nodes.set(match[1], new Element(match[1], match[0]));
  }
  const get = (id) => {
    assert.ok(nodes.has(id), `Missing DOM control: ${id}`);
    return nodes.get(id);
  };
  const device = { vendorId: 0x4348, productId: 0x55e0 };
  const release = {
    bytes: new Uint8Array([1, 2, 3, 4]), role: 'update', version: '0.7.1', board: 'FD21C RevC4.6',
    sha256: 'b'.repeat(64), size: 4, filename: 'fd21c-revc4.6.bin',
  };
  const calls = { request: 0, gestures: [], connect: 0, flash: [], close: 0, load: 0 };
  const flashers = [];
  const usb = new EventTarget();
  const serial = new EventTarget();
  const window = new EventTarget();
  window.isSecureContext = options.secure !== false;
  class WebUsbTransport {
    constructor(selected) { this.device = selected; }
    static requestDevice() {
      calls.request += 1;
      calls.gestures.push(inGesture);
      return options.request ? options.request() : Promise.resolve(device);
    }
  }
  class IspFlasher {
    constructor(transport, callbacks) {
      this.transport = transport;
      this.callbacks = callbacks;
      flashers.push(this);
    }
    async connect() {
      calls.connect += 1;
      return options.connect ? options.connect(this) : {
        chipName: 'CH32V305RBT6', bootloaderVersion: '2.80', uid: new Uint8Array([1, 2, 3, 4]),
      };
    }
    async flash(bytes) {
      calls.flash.push({ instance: this, bytes });
      return options.flash ? options.flash(this) : { verified: true };
    }
    async close() { calls.close += 1; if (options.close) await options.close(this); }
  }
  class SerialUpdater extends IspFlasher {
    constructor(port, callbacks) { super(new WebUsbTransport(port), callbacks); }
    static requestPort() { return WebUsbTransport.requestDevice(); }
  }
  const context = vm.createContext({
    window, navigator: options.usb === false ? {} : { usb, serial },
    document: { getElementById: get, createElement: () => new Element('download') },
    WebUsbTransport, IspFlasher, SerialUpdater,
    // The identity panel mounts its own WebUSB handler; these tests cover the
    // flasher controller only, so the mount point is stubbed like other imports.
    mountDeviceIdentity() {},
    loadRelease: async ({mode}) => {
      calls.load += 1;
      return options.load ? options.load({...release, role: mode}, calls.load) : {...release, role: mode};
    },
    Blob, URL: { createObjectURL: () => 'blob:mock-log', revokeObjectURL() {} },
    setTimeout, clearTimeout, console,
    // i18n：注入真实 t（默认中文）保持断言不变；其余为无副作用桩。
    t, applyStatic() {}, wireToggles() {}, onChange() {},
  });
  vm.runInContext(appSource, context, { filename: 'app.js' });
  const confirm = async (checked = true) => {
    get('board-confirmation').checked = checked;
    await get('board-confirmation').fire('change');
  };
  const ready = async () => {
    await flush();
    await get('connect-button').click();
    await confirm();
    assert.equal(get('flash-button').disabled, false);
  };
  return { get, calls, device, release, flashers, usb, serial, window, ready, confirm };
}

test('device permission is requested only from the connect click, synchronously within its gesture', async () => {
  const h = makeHarness();
  await flush();
  assert.equal(h.calls.request, 0, 'page initialization must not prompt for USB');
  await h.confirm();
  assert.equal(h.calls.request, 0, 'confirmation does not request USB');
  assert.equal(h.get('flash-button').disabled, true);
  await h.get('connect-button').click();
  assert.equal(h.calls.request, 1);
  assert.deepEqual(h.calls.gestures, [true]);
  assert.equal(h.calls.connect, 1);
  assert.equal(h.calls.flash.length, 0, 'connecting must not erase/write');
  assert.equal(h.get('connection-state').textContent, '已连接');
});

test('a connected board cannot flash until explicit board confirmation', async () => {
  const h = makeHarness();
  await flush();
  await h.get('connect-button').click();
  assert.equal(h.get('flash-button').disabled, true);
  await h.get('flash-button').click();
  // Invoke the registered handler even though the browser would suppress click.
  await h.get('flash-button').fire('click');
  assert.equal(h.calls.flash.length, 0);
  await h.confirm();
  assert.equal(h.get('flash-button').disabled, false);
  await h.confirm(false);
  assert.equal(h.get('flash-button').disabled, true);
});

for (const settings of [{ secure: false }, { usb: false }]) {
  test(`unsupported browser context blocks USB and flash (${JSON.stringify(settings)})`, async () => {
    const h = makeHarness(settings);
    await flush();
    assert.equal(h.get('environment-notice').hidden, false);
    assert.equal(h.get('connect-button').disabled, true);
    await h.get('connect-button').fire('click');
    await h.confirm();
    assert.equal(h.calls.request, 0);
    assert.equal(h.get('flash-button').disabled, true);
  });
}

test('firmware load/hash failure cannot enable flashing, and explicit reload can recover', async () => {
  const h = makeHarness({ load(release, count) {
    if (count === 1) throw new Error('SHA-256 mismatch');
    return release;
  } });
  await flush();
  await h.get('connect-button').click();
  await h.confirm();
  assert.equal(h.get('firmware-version').textContent, '加载失败');
  assert.match(h.get('firmware-summary').textContent, /SHA-256 mismatch/);
  assert.equal(h.get('reload-button').hidden, false);
  assert.equal(h.get('flash-button').disabled, true);
  await h.get('flash-button').fire('click');
  assert.equal(h.calls.flash.length, 0);
  await h.get('reload-button').click();
  assert.equal(h.calls.load, 2);
  assert.equal(h.get('flash-button').disabled, false);
});

test('only verified:true produces success, progress completion, and reset instructions', async () => {
  const h = makeHarness();
  await h.ready();
  await h.get('flash-button').click();
  assert.equal(h.calls.flash.length, 1);
  assert.equal(h.calls.flash[0].bytes, h.release.bytes);
  assert.equal(h.calls.close, 1);
  assert.equal(h.get('operation-title').textContent, '烧录与校验完成');
  assert.equal(h.get('operation-status').classList.contains('error'), false);
  assert.match(h.get('operation-message').textContent, /RESET/);
  assert.equal(h.get('flash-progress').value, 100);
  assert.equal(h.get('connection-state').textContent, '未连接');
  assert.equal(h.get('board-confirmation').checked, false);
  assert.equal(h.get('flash-button').disabled, true);
});

for (const result of [{ verified: false }, undefined, { verified: 'true' }]) {
  test(`unverified result is a failure and releases the session (${JSON.stringify(result)})`, async () => {
    const h = makeHarness({ flash: () => result });
    await h.ready();
    await h.get('flash-button').click();
    assert.equal(h.get('operation-title').textContent, '烧录未完成');
    assert.equal(h.get('operation-status').classList.contains('error'), true);
    assert.match(h.get('operation-message').textContent, /未收到完整校验通过结果/);
    assert.match(h.get('operation-message').textContent, /RESET.*BOOT/);
    assert.equal(h.calls.close, 1);
    assert.equal(h.get('flash-button').disabled, true);
    await h.get('flash-button').fire('click');
    assert.equal(h.calls.flash.length, 1, 'failed session must not be reused');
  });
}

test('flash exception is shown as failure, with no automatic retry', async () => {
  const h = makeHarness({ flash() { throw new Error('verification byte mismatch'); } });
  await h.ready();
  await h.get('flash-button').click();
  assert.equal(h.get('operation-title').textContent, '烧录未完成');
  assert.match(h.get('operation-message').textContent, /verification byte mismatch/);
  assert.equal(h.calls.flash.length, 1);
  assert.equal(h.calls.close, 1);
  assert.equal(h.get('flash-button').disabled, true);
  assert.equal(h.get('board-confirmation').checked, false);
});

test('device disconnect invalidates the old connection and requires another permission/confirmation cycle', async () => {
  const h = makeHarness();
  await h.ready();
  const old = h.flashers[0];
  await h.usb.fire('disconnect', { device: {} });
  assert.equal(h.get('connection-state').textContent, '已连接', 'unrelated USB disconnect is ignored');
  await h.usb.fire('disconnect', { device: h.device });
  assert.equal(h.get('connection-state').textContent, '未连接');
  assert.equal(h.get('board-confirmation').checked, false);
  assert.equal(h.get('flash-button').disabled, true);
  await h.confirm();
  await h.get('flash-button').fire('click');
  assert.equal(h.calls.flash.length, 0);
  await h.get('connect-button').click();
  assert.equal(h.calls.request, 2);
  assert.notEqual(h.flashers[1], old);
  await h.confirm();
  await h.get('flash-button').click();
  assert.equal(h.calls.flash.length, 1);
  assert.equal(h.calls.flash[0].instance, h.flashers[1]);
});

test('disconnect while connect is pending rejects stale identification', async () => {
  const handshake = deferred();
  const h = makeHarness({ connect: () => handshake.promise });
  await flush();
  const pending = h.get('connect-button').click();
  await flush();
  assert.equal(h.get('connect-button').disabled, true);
  await h.usb.fire('disconnect', { device: h.device });
  handshake.resolve({ chipName: 'CH32V305RBT6', bootloaderVersion: '2.80', uid: [1] });
  await pending;
  assert.equal(h.get('connection-state').textContent, '未连接');
  assert.equal(h.get('operation-title').textContent, '连接未完成');
  assert.equal(h.calls.close, 1);
  assert.equal(h.get('flash-button').disabled, true);
});

test('busy ISP operation locks controls and disconnect prevents a late verified result from becoming success', async () => {
  const flashing = deferred();
  const h = makeHarness({ flash: () => flashing.promise });
  await h.get('mode-install').click();
  await h.ready();
  const pending = h.get('flash-button').click();
  assert.equal(h.get('connect-button').disabled, true);
  assert.equal(h.get('flash-button').disabled, true);
  assert.equal(h.get('board-confirmation').disabled, true);
  await h.get('flash-button').fire('click');
  await h.get('connect-button').fire('click');
  assert.equal(h.calls.flash.length, 1);
  assert.equal(h.calls.request, 1);
  let prevented = false;
  const unload = { preventDefault() { prevented = true; } };
  await h.window.fire('beforeunload', unload);
  assert.equal(prevented, true);
  assert.equal(unload.returnValue, '');
  await h.usb.fire('disconnect', { device: h.device });
  assert.equal(h.get('operation-title').textContent, '设备已断开');
  flashing.resolve({ verified: true });
  await pending;
  assert.equal(h.get('operation-title').textContent, '烧录未完成');
  assert.match(h.get('operation-message').textContent, /连接已断开/);
  assert.equal(h.get('flash-button').disabled, true);
  assert.equal(h.get('board-confirmation').checked, false);
  prevented = false;
  await h.window.fire('beforeunload', { preventDefault() { prevented = true; } });
  assert.equal(prevented, false);
});

test('CONTROL disconnect after COMMIT preserves verified status and gives reconnect instructions', async () => {
  const flashing = deferred();
  const h = makeHarness({flash: () => flashing.promise});
  await h.ready();
  const pending = h.get('flash-button').click();
  await h.serial.fire('disconnect', {target: h.device});
  flashing.resolve({verified: true, runAcknowledged: false});
  await pending;
  assert.equal(h.get('operation-title').textContent, '烧录与校验完成');
  assert.match(h.get('operation-message').textContent, /已校验提交.*重新连接 CONTROL.*RESET/);
  assert.equal(h.get('flash-button').disabled, true);
  assert.equal(h.get('connection-state').textContent, '未连接');
});


test('mode change rejects stale release and loads the correct role', async () => {
  const stale = deferred();
  const h = makeHarness({load: (release, count) => count === 1 ? stale.promise : release});
  await flush();
  await h.get('mode-install').click();
  assert.match(h.get('step-one-copy').textContent, /无需额外电源/);
  assert.match(h.get('firmware-summary').textContent, /完整首次安装/);
  stale.resolve({...h.release, role: 'update', version: '99.0.0'});
  await flush();
  assert.equal(h.get('firmware-version').textContent, 'v0.7.1');
  await h.get('connect-button').click(); await h.confirm();
  await h.get('flash-button').click();
  assert.match(h.get('operation-message').textContent, /以后升级只需连接 CONTROL/);
});

test('CONTROL disconnect event invalidates selected port', async () => {
  const h = makeHarness(); await h.ready();
  await h.serial.fire('disconnect', {target: h.device});
  assert.equal(h.get('flash-button').disabled, true);
  assert.equal(h.get('connection-state').textContent, '未连接');
});

test('wrong release role cannot enable flashing', async () => {
  const h = makeHarness({load: release => ({...release, role: 'install'})});
  await flush(); await h.get('connect-button').click(); await h.confirm();
  assert.equal(h.get('flash-button').disabled, true);
  assert.equal(h.get('firmware-version').textContent, '加载失败');
});

test('primary tabs switch panels, header tag and hero version stay in sync, and post-flash verify jumps to health', async () => {
  const h = makeHarness();
  await flush();
  assert.equal(h.get('hero-firmware-version').textContent, 'v0.7.1');
  assert.equal(h.get('header-mode-tag').textContent, 'CONTROL 单线升级');
  assert.equal(h.get('panel-flash').hidden, false);
  assert.equal(h.get('panel-health').hidden, true);
  assert.equal(h.get('panel-tools').hidden, true);

  await h.get('tab-tools').click();
  assert.equal(h.get('panel-flash').hidden, true);
  assert.equal(h.get('panel-tools').hidden, false);
  assert.equal(h.get('env-secure').textContent, '已就绪');

  await h.get('tab-flash').click();
  await h.get('mode-install').click();
  assert.equal(h.get('header-mode-tag').textContent, 'TARGET 首次安装 / 救援');
  assert.equal(h.get('reset-callout').hidden, true);

  await h.ready();
  await h.get('flash-button').click();
  assert.equal(h.get('post-flash-actions').hidden, false);
  await h.get('post-flash-verify').click();
  assert.equal(h.get('panel-health').hidden, false);
  assert.equal(h.get('panel-flash').hidden, true);
});
