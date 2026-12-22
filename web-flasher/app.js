import { WebUsbTransport, IspFlasher } from './isp.js';
import { SerialUpdater } from './serial.js';
import { loadRelease } from './release.js';
import { mountDeviceIdentity } from './device-identity.js';

const byId = id => document.getElementById(id);
const elements = Object.fromEntries([
  'connect-button', 'flash-button', 'flash-button-label', 'board-confirmation',
  'connection-badge', 'connection-state', 'device-summary', 'device-details',
  'chip-name', 'boot-version', 'device-uid', 'device-id-label', 'firmware-version', 'firmware-summary',
  'firmware-check', 'firmware-filename', 'firmware-board', 'firmware-sha',
  'reload-button', 'action-hint', 'operation-status', 'operation-title',
  'operation-message', 'progress-area', 'progress-phase', 'progress-value',
  'flash-progress', 'log-output', 'export-log-button', 'copy-log-button', 'environment-notice',
  'mode-update', 'mode-install', 'setup-title', 'step-one-title', 'step-one-copy',
  'step-two-title', 'step-two-copy', 'step-three-title', 'step-three-copy',
  'connection-note-copy', 'download-interface', 'confirmation-note',
  'header-mode-tag', 'hero-firmware-version', 'reset-callout',
  'tab-flash', 'tab-health', 'tab-tools', 'panel-flash', 'panel-health', 'panel-tools',
  'local-firmware-input', 'local-firmware-button', 'restore-bundled-button',
  'post-flash-actions', 'post-flash-verify', 'env-secure', 'env-serial', 'env-usb',
].map(id => [id, byId(id)]));
const state = {
  mode: 'update', tab: 'flash', release: null, customFirmware: false,
  device: null, flasher: null, info: null,
  connecting: false, flashing: false, loading: false, identityBusy: false,
  session: 0, loadGeneration: 0, logs: [],
};
const supported = () => window.isSecureContext && Boolean(state.mode === 'update' ? navigator.serial : navigator.usb);
const recovery = () => state.mode === 'update' ? '保持 CONTROL 连接，按一下 RESET（不要按 BOOT），再重新连接升级。' : '保持两根 USB 线连接，重新按 BOOT 和 RESET 进入 ISP，再连接并烧录。';

function log(message) {
  state.logs.push(`[${new Date().toLocaleTimeString('zh-CN', {hour12: false})}] ${String(message)}`);
  if (state.logs.length > 5000) state.logs.shift();
  elements['log-output'].textContent = state.logs.join('\n');
  elements['log-output'].scrollTop = elements['log-output'].scrollHeight;
  elements['export-log-button'].disabled = false;
  elements['copy-log-button'].disabled = false;
}

function renderEnvCheck() {
  const checks = [
    ['env-secure', Boolean(window.isSecureContext), '已就绪', '需 HTTPS / localhost'],
    ['env-serial', Boolean(navigator?.serial), '已支持', '当前浏览器不支持'],
    ['env-usb', Boolean(navigator?.usb), '已支持', '当前浏览器不支持'],
  ];
  for (const [id, ok, okText, badText] of checks) {
    const el = elements[id];
    el.textContent = ok ? okText : badText;
    el.classList.toggle('env-ok', ok);
    el.classList.toggle('env-bad', !ok);
  }
}

function switchTab(name) {
  if (!['flash', 'health', 'tools'].includes(name)) return;
  state.tab = name;
  for (const key of ['flash', 'health', 'tools']) {
    const active = key === name;
    elements[`tab-${key}`].classList.toggle('is-active', active);
    elements[`tab-${key}`].setAttribute('aria-selected', String(active));
    elements[`panel-${key}`].hidden = !active;
  }
}

function renderMode() {
  const update = state.mode === 'update';
  elements['header-mode-tag'].textContent = update ? 'CONTROL 单线升级' : 'TARGET 首次安装 / 救援';
  elements['setup-title'].textContent = update ? '只接 CONTROL 到电脑' : '首次安装：连接两个接口';
  elements['step-one-title'].textContent = update ? '连接一根 USB 线' : '两根线接同一台电脑';
  elements['step-one-copy'].textContent = update ? 'CONTROL 直接接电脑，同时供电和传输升级数据。TARGET 无需连接。' : 'CONTROL 直接接电脑供电；TARGET 用数据线接同一台电脑传输安装镜像。无需额外电源。';
  elements['step-two-title'].textContent = update ? '选择 CONTROL 串口' : '按键进入厂家 ISP';
  elements['step-two-copy'].textContent = update ? '点击“连接设备”，选择 CH341 串口。连接时会发 DTR 脉冲自动复位进引导程序；未连接时按一下 RESET，不要按 BOOT。' : '按住 BOOT，按下并松开 RESET，再松开 BOOT。';
  elements['step-three-title'].textContent = update ? '校验后升级' : '选择下载设备';
  elements['step-three-copy'].textContent = update ? '核对板卡，点击“烧录并校验”。完整应用校验通过后才会提交并发送启动指令。' : '点击“连接设备”，选择 TARGET 的 WCH USB ISP。将安装引导程序及配套应用，今后可用 CONTROL 单线升级。';
  elements['connection-note-copy'].textContent = update ? '首次需安装 CONTROL 引导程序。旧版固件或空白芯片请切换“首次安装 / 救援”。连接前退出其他串口工具。' : 'TARGET 无法单独供整板电。请保留 CONTROL 连接；首次安装会覆盖现有程序及引导区。';
  elements['download-interface'].textContent = update ? 'CONTROL / Web Serial' : 'TARGET / USB ISP';
  elements['device-id-label'].textContent = update ? '板卡标识' : '芯片 UID';
  elements['confirmation-note'].textContent = update ? '仅升级应用区，保留 CONTROL 引导程序。' : '厂家 ISP 无法确认 PCB 型号；完整安装镜像会覆盖引导区。';
  elements['reset-callout'].hidden = !update;
  for (const mode of ['update', 'install']) {
    const button = elements[`mode-${mode}`];
    button.setAttribute('aria-pressed', String(state.mode === mode));
    button.classList.toggle('button-primary', state.mode === mode);
    button.classList.toggle('button-secondary', state.mode !== mode);
  }
  elements['environment-notice'].hidden = supported();
  elements['environment-notice'].textContent = !window.isSecureContext ? '请通过 HTTPS 或 localhost 打开网页。' : `当前浏览器未提供 ${update ? 'Web Serial' : 'WebUSB'}。请使用支持此功能的桌面 Chrome / Edge。`;
}

function renderControls() {
  const busy = state.connecting || state.flashing || state.identityBusy;
  elements['connect-button'].disabled = !supported() || busy;
  elements['connect-button'].textContent = state.connecting ? '正在连接…' : state.flasher ? '断开设备' : '连接设备 ↗';
  elements['board-confirmation'].disabled = busy;
  elements['reload-button'].disabled = busy || state.loading;
  elements['local-firmware-button'].disabled = busy || state.loading;
  elements['restore-bundled-button'].hidden = !state.customFirmware;
  elements['restore-bundled-button'].disabled = busy || state.loading;
  for (const mode of ['update', 'install']) elements[`mode-${mode}`].disabled = busy;
  elements['flash-button'].disabled = busy || !supported() || !state.flasher || !state.release || state.release.role !== state.mode || !elements['board-confirmation'].checked;
  elements['flash-button-label'].textContent = state.flashing ? '正在烧录，请保持连接…' : '烧录并校验';
  elements['connection-state'].textContent = state.connecting ? '连接中' : state.flasher ? '已连接' : '未连接';
  elements['connection-badge'].classList.toggle('connected', Boolean(state.flasher));
  elements['device-details'].hidden = !state.info;
  elements['action-hint'].textContent = state.identityBusy ? '设备体检正在使用 CONTROL 接口，请等待完成。'
    : state.flashing ? (state.mode === 'update' ? '保持 CONTROL 连接，等待写入和校验完成。' : '保持两根 USB 线连接，等待写入和校验完成。')
    : !supported() ? '请使用受支持的浏览器。' : !state.release ? (state.loading ? '正在校验配套固件…' : '固件未就绪，请重新加载固件。')
    : !state.flasher ? '连接设备并确认板卡后，即可开始烧录。' : !elements['board-confirmation'].checked ? '请确认板卡型号和覆盖现有程序，再开始烧录。' : '设备和固件已就绪，点击后开始擦除并写入。';
}

function showStatus(title, message, error = false, { showVerify = false } = {}) {
  elements['operation-status'].hidden = false;
  elements['operation-status'].classList.toggle('error', error);
  elements['operation-title'].textContent = title;
  elements['operation-message'].textContent = message;
  elements['post-flash-actions'].hidden = !showVerify;
}

function errorText(error) {
  if (error?.name === 'NotFoundError') return '未选择设备，请重试。';
  if (error?.name === 'SecurityError') return '浏览器未授权访问，请检查网站权限。';
  return error?.message || String(error);
}

function displayValue(value) {
  if (ArrayBuffer.isView(value) || Array.isArray(value)) return Array.from(value, byte => Number(byte).toString(16).padStart(2, '0')).join(' ').toUpperCase();
  return value == null ? '未知' : String(value);
}

async function closeQuietly(flasher) {
  if (flasher) try { await flasher.close(); } catch (error) { log(`释放连接：${errorText(error)}`); }
}

async function disconnect() {
  const flasher = state.flasher; state.session++; state.device = null; state.flasher = null; state.info = null;
  elements['board-confirmation'].checked = false;
  elements['device-summary'].textContent = state.mode === 'update' ? '选择 CONTROL 串口；连接时将自动复位进入升级模式。' : '进入 ISP 模式后，授权浏览器访问设备。';
  renderControls(); await closeQuietly(flasher);
}

function onProgress({phase, completed = 0, total = 0}) {
  const names = {prepare: '准备烧录', erase: '擦除用户程序', write: '写入固件', verify: '校验固件', done: '校验完成'};
  const amount = total > 0 ? Math.min(100, Math.max(0, Math.round(completed / total * 100))) : 0;
  elements['progress-area'].hidden = false;
  elements['progress-phase'].textContent = names[phase] || phase;
  elements['progress-value'].textContent = `${amount}%`;
  elements['flash-progress'].value = amount;
  elements['flash-progress'].textContent = `${amount}%`;
}

async function sha256Hex(bytes) {
  if (!globalThis.crypto?.subtle) return '不可用（需安全上下文）';
  const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
}

elements['connect-button'].addEventListener('click', async () => {
  if (!supported() || state.connecting || state.flashing || state.identityBusy) return;
  if (state.flasher) {
    state.connecting = true;
    try { await disconnect(); log('已断开连接。'); } finally { state.connecting = false; renderControls(); }
    return;
  }
  state.connecting = true; const session = ++state.session; let flasher; let slowHintTimer;
  elements['operation-status'].hidden = true; elements['post-flash-actions'].hidden = true;
  elements['progress-area'].hidden = true; renderControls();
  try {
    // Permission request stays directly inside the click gesture.
    const device = await (state.mode === 'update' ? SerialUpdater.requestPort() : WebUsbTransport.requestDevice());
    state.device = device;
    if (state.mode === 'update') {
      elements['device-summary'].textContent = '正在发送 DTR 复位脉冲并握手引导程序…';
      slowHintTimer = setTimeout(() => {
        if (state.connecting && session === state.session) {
          elements['device-summary'].textContent = '未检测到自动复位，请现在轻按一次板上的 RESET（不要按 BOOT）…';
        }
      }, 2000);
    }
    flasher = state.mode === 'update' ? new SerialUpdater(device, {onProgress, onLog: log}) : new IspFlasher(new WebUsbTransport(device), {onProgress, onLog: log});
    const info = await flasher.connect();
    if (session !== state.session) throw new Error('连接期间设备已断开，请重新连接。');
    state.flasher = flasher; state.info = info;
    elements['chip-name'].textContent = displayValue(info.chipName);
    elements['boot-version'].textContent = displayValue(info.bootloaderVersion);
    elements['device-uid'].textContent = displayValue(state.mode === 'update' ? info.boardId : info.uid);
    elements['device-summary'].textContent = state.mode === 'update' ? (info.appValid === false ? '引导程序已连接，当前应用无效；可重新升级恢复。' : 'CONTROL 引导程序已连接。') : '厂家 ISP 已连接。';
    log(`连接成功：${displayValue(info.chipName)}，${displayValue(info.bootloaderVersion)}。尚未擦写。`);
  } catch (error) {
    state.device = null; state.flasher = null; state.info = null;
    log(`连接未完成：${errorText(error)}`);
    showStatus('连接未完成', `${errorText(error)} ${recovery()}`, true);
    await closeQuietly(flasher);
  } finally {
    if (slowHintTimer) clearTimeout(slowHintTimer);
    state.connecting = false; renderControls();
  }
});

elements['flash-button'].addEventListener('click', async () => {
  if (state.flashing || state.connecting || state.identityBusy || !state.flasher || !state.release || state.release.role !== state.mode || !elements['board-confirmation'].checked) return;
  state.flashing = true; const flasher = state.flasher, session = state.session;
  elements['operation-status'].hidden = true; elements['post-flash-actions'].hidden = true;
  onProgress({phase: 'prepare', completed: 0, total: 1}); renderControls();
  log(`开始 ${state.mode}：${state.release.filename}（${state.release.size} bytes）。`);
  try {
    const result = await flasher.flash(state.release.bytes);
    const connectionLost = session !== state.session;
    // CONTROL returns verified only after COMMIT's size/CRC acknowledgement.
    // A later RUN disconnect cannot undo that durable result.
    if (connectionLost && !(state.mode === 'update' && result?.verified === true)) throw new Error('烧录期间连接已断开，无法确认本次结果。');
    if (result?.verified !== true) throw new Error('未收到完整校验通过结果。');
    onProgress({phase: 'done', completed: 1, total: 1});
    const message = state.mode === 'update' ? connectionLost ? '应用已校验提交；连接已断开。重新连接 CONTROL，按一下 RESET 运行（不要按 BOOT）。' : result.runAcknowledged === true ? '应用已校验提交，启动指令已确认。请使用主机工具或“设备体检”验证运行。' : '应用已校验提交，启动指令未确认；请按一下 RESET 运行（不要按 BOOT）。' : '确认 BOOT 已松开，按一下 RESET。以后升级只需连接 CONTROL。';
    log(message);
    showStatus('烧录与校验完成', message, false, { showVerify: true });
  } catch (error) {
    log(`烧录未完成：${errorText(error)}`);
    showStatus('烧录未完成', `${errorText(error)} 请导出日志。${recovery()}`, true);
  } finally {
    await disconnect(); state.flashing = false; renderControls();
  }
});

elements['board-confirmation'].addEventListener('change', renderControls);
elements['post-flash-verify'].addEventListener('click', () => switchTab('health'));

elements['copy-log-button'].addEventListener('click', async () => {
  if (!state.logs.length) return;
  const text = state.logs.join('\n');
  try {
    if (navigator?.clipboard?.writeText) await navigator.clipboard.writeText(text);
    elements['copy-log-button'].textContent = '已复制';
    setTimeout(() => { elements['copy-log-button'].textContent = '复制日志'; }, 1500);
  } catch {
    log('浏览器未允许写入剪贴板，请改用“导出日志”。');
  }
});

elements['export-log-button'].addEventListener('click', () => {
  const text = [`FD21C RevC4.6 ${state.mode} 日志`, `导出时间：${new Date().toISOString()}`, `固件 SHA-256：${state.release?.sha256 || '未加载'}`, '', ...state.logs, ''].join('\n');
  const url = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'})), link = document.createElement('a');
  link.href = url; link.download = `fd21c-flash-${Date.now()}.txt`; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

elements['local-firmware-button'].addEventListener('click', () => {
  if (state.connecting || state.flashing || state.identityBusy) return;
  elements['local-firmware-input'].value = '';
  elements['local-firmware-input'].click();
});

elements['local-firmware-input'].addEventListener('change', async () => {
  const file = elements['local-firmware-input'].files?.[0];
  if (!file) return;
  const mode = state.mode;
  const maxBytes = mode === 'update' ? 0x1b000 : 0x20000;
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (bytes.length < 8 || bytes.length > maxBytes) {
      throw new Error(`本地固件大小超限（${bytes.length} B，允许 8 B ~ ${maxBytes / 1024} KiB）。`);
    }
    const sha256 = await sha256Hex(bytes);
    state.loadGeneration++;
    state.customFirmware = true;
    state.release = { bytes, role: mode, version: '本地文件', board: 'FD21C RevC4.6（自选）', sha256, size: bytes.length, filename: file.name };
    elements['firmware-version'].textContent = '本地 BIN';
    elements['firmware-summary'].textContent = `${mode === 'update' ? '本地应用升级' : '本地完整安装'} · ${(bytes.length / 1024).toFixed(1)} KiB · ${file.name}`;
    elements['firmware-check'].textContent = '✓';
    elements['firmware-filename'].textContent = file.name;
    elements['firmware-board'].textContent = 'FD21C RevC4.6（本地自选，请自行核对）';
    elements['firmware-sha'].textContent = sha256;
    elements['reload-button'].hidden = true;
    log(`已导入本地固件：${file.name}（${bytes.length} B，${mode}）。`);
  } catch (error) {
    log(`导入本地固件失败：${errorText(error)}`);
    showStatus('本地固件无效', errorText(error), true);
  } finally {
    renderControls();
  }
});

elements['restore-bundled-button'].addEventListener('click', () => {
  if (!state.loading && !state.connecting && !state.flashing && !state.identityBusy) {
    state.customFirmware = false;
    return prepareRelease();
  }
});

window.addEventListener('beforeunload', event => { if (state.flashing) { event.preventDefault(); event.returnValue = ''; } });

function unplugged(device) {
  if (device !== state.device) return;
  const old = state.flasher; state.session++; state.device = null; state.flasher = null; state.info = null;
  elements['board-confirmation'].checked = false;
  void closeQuietly(old); log('设备已断开。'); showStatus('设备已断开', recovery(), state.flashing); renderControls();
}
if (navigator.usb) navigator.usb.addEventListener('disconnect', event => unplugged(event.device));
if (navigator.serial) navigator.serial.addEventListener('disconnect', event => unplugged(event.port || event.target));

async function selectServerFirmware(item, mode, generation) {
  const resp = await fetch(item.url, { cache: 'no-store' });
  if (!resp.ok) throw new Error(`下载固件失败 (HTTP ${resp.status})`);
  const bytes = new Uint8Array(await resp.arrayBuffer());
  const sha256 = await sha256Hex(bytes);
  if (generation !== state.loadGeneration || mode !== state.mode) return;
  state.release = {
    bytes,
    role: mode,
    version: item.relpath.startsWith('build/') ? '本地最新编译' : '动态扫描',
    board: 'FD21C RevC4.6',
    sha256,
    size: bytes.length,
    filename: item.filename,
  };
  elements['firmware-version'].textContent = state.release.version;
  elements['hero-firmware-version'].textContent = state.release.version;
  elements['firmware-summary'].textContent = `${mode === 'update' ? '单线应用升级' : '完整首次安装'} · ${(bytes.length / 1024).toFixed(1)} KiB · ${item.label}`;
  elements['firmware-check'].textContent = '✓';
  elements['firmware-filename'].textContent = item.relpath || item.filename;
  elements['firmware-board'].textContent = 'FD21C RevC4.6 (CH32V305RBT6)';
  elements['firmware-sha'].textContent = sha256;
  log(`已加载固件：${item.relpath}（${bytes.length} B，${mode}）。`);
}

async function prepareRelease() {
  const mode = state.mode, generation = ++state.loadGeneration;
  state.loading = true; state.release = null; state.customFirmware = false;
  elements['reload-button'].hidden = true;
  elements['firmware-version'].textContent = '加载中';
  elements['firmware-summary'].textContent = '正在扫描/校验可用固件…';
  elements['firmware-check'].textContent = '···';
  renderControls();
  try {
    let fwSelect = null;
    try { fwSelect = document.getElementById('firmware-select'); } catch {}
    if (fwSelect && fwSelect.tagName === 'SELECT') {
      try {
        const listResp = await fetch('/api/flasher/firmwares', { cache: 'no-store' });
        if (listResp.ok) {
          const data = await listResp.json();
          const all = data.firmwares || [];
          const matching = all.filter(f => f.role === mode || f.role === 'any');
          const ordered = [...matching, ...all.filter(f => f.role !== mode && f.role !== 'any')];
          fwSelect.innerHTML = ordered.length
            ? ordered.map(f => `<option value="${f.id}">[${f.role === 'update' ? 'IAP' : f.role === 'install' ? '直刷' : '通用'}] ${f.label} (${(f.size / 1024).toFixed(1)} KiB)</option>`).join('')
            : '<option value="">未扫描到内置 .bin（请导入本地固件）</option>';
          fwSelect.onchange = async () => {
            const picked = ordered.find(f => f.id === fwSelect.value);
            if (!picked) return;
            state.loading = true; renderControls();
            try { await selectServerFirmware(picked, state.mode, state.loadGeneration); }
            catch (err) { log(`切换固件失败：${errorText(err)}`); }
            finally { state.loading = false; renderControls(); }
          };
          if (ordered.length) {
            const first = matching[0] || ordered[0];
            fwSelect.value = first.id;
            await selectServerFirmware(first, mode, generation);
            return;
          }
        }
      } catch { /* fallback to static manifest below */ }
    }

    const release = await loadRelease({mode});
    if (generation !== state.loadGeneration || mode !== state.mode) return;
    if (release.role !== mode) throw new Error('固件用途与升级方式不匹配。');
    state.release = release;
    elements['firmware-version'].textContent = `v${release.version}`;
    elements['hero-firmware-version'].textContent = `v${release.version}`;
    elements['firmware-summary'].textContent = `${mode === 'update' ? '单线应用升级' : '完整首次安装'} · ${(release.size / 1024).toFixed(1)} KiB · SHA-256 已匹配`;
    elements['firmware-check'].textContent = '✓';
    elements['firmware-filename'].textContent = release.filename;
    elements['firmware-board'].textContent = release.board;
    elements['firmware-sha'].textContent = release.sha256;
    log(`配套固件已校验：${release.version} / ${mode}。`);
  } catch (error) {
    if (generation !== state.loadGeneration) return;
    elements['firmware-version'].textContent = '加载失败';
    elements['firmware-summary'].textContent = errorText(error);
    elements['firmware-check'].textContent = '!';
    elements['reload-button'].hidden = false;
    log(`固件加载失败：${errorText(error)}`);
  } finally {
    if (generation === state.loadGeneration) { state.loading = false; renderControls(); }
  }
}

for (const mode of ['update', 'install']) {
  elements[`mode-${mode}`].addEventListener('click', async () => {
    if (state.connecting || state.flashing || state.identityBusy || mode === state.mode) return;
    // Invalidate previous load before awaiting connection cleanup.
    state.loadGeneration++; state.release = null; state.customFirmware = false; state.connecting = true;
    await disconnect(); state.mode = mode; state.connecting = false;
    elements['operation-status'].hidden = true; elements['post-flash-actions'].hidden = true;
    elements['progress-area'].hidden = true;
    renderMode(); renderControls(); await prepareRelease();
  });
}

for (const key of ['flash', 'health', 'tools']) {
  elements[`tab-${key}`].addEventListener('click', () => switchTab(key));
}

elements['reload-button'].addEventListener('click', () => {
  if (!state.loading && !state.connecting && !state.flashing && !state.identityBusy) return prepareRelease();
});

renderEnvCheck();
switchTab('flash');
renderMode();
renderControls();
log('默认 CONTROL 单线升级。首次需通过 TARGET 安装引导程序。');
prepareRelease();
mountDeviceIdentity({
  isFlashBusy: () => state.connecting || state.flashing || Boolean(state.flasher),
  onBusyChange: (busy) => { state.identityBusy = Boolean(busy); renderControls(); },
  onLog: log,
});
