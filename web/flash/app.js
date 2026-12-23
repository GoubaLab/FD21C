// FD21C 2026-12-14 customer build. See SOURCES.md for changes.
import { WebUsbTransport, IspFlasher } from './isp.js';
import { SerialUpdater } from './serial.js';
import { loadFactory as loadRelease } from './release.js';
import { mountDeviceIdentity } from './device-identity.js';
import { t, applyStatic, wireToggles, onChange } from './i18n.js';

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
  'post-flash-actions', 'post-flash-verify', 'env-secure', 'env-serial', 'env-usb',
].map(id => [id, byId(id)]));
const state = {
  mode: 'update', tab: 'flash', release: null,
  device: null, flasher: null, info: null,
  connecting: false, flashing: false, loading: false, identityBusy: false,
  session: 0, loadGeneration: 0, logs: [],
};
const supported = () => window.isSecureContext && Boolean(state.mode === 'update' ? navigator.serial : navigator.usb);
const recovery = () => t(state.mode === 'update' ? 'recovery.update' : 'recovery.install');

function log(message) {
  message = String(message).replace(/UID\s+[a-f0-9]{16}\b/ig, value => 'ISP ID ****'+value.slice(-4)).replace(/(?:FD21C-)?[A-Fa-f0-9]{24}\b/g, value => '****'+value.slice(-4));
  state.logs.push(`[${new Date().toLocaleTimeString('zh-CN', {hour12: false})}] ${String(message)}`);
  if (state.logs.length > 5000) state.logs.shift();
  elements['log-output'].textContent = state.logs.join('\n');
  elements['log-output'].scrollTop = elements['log-output'].scrollHeight;
  elements['export-log-button'].disabled = false;
  elements['copy-log-button'].disabled = false;
}

function renderEnvCheck() {
  const checks = [
    ['env-secure', Boolean(window.isSecureContext), t('env.ready'), t('env.needSecure')],
    ['env-serial', Boolean(navigator?.serial), t('env.supported'), t('env.unsupported')],
    ['env-usb', Boolean(navigator?.usb), t('env.supported'), t('env.unsupported')],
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
  elements['header-mode-tag'].textContent = t(update ? 'mode.update.tag' : 'mode.install.tag');
  elements['setup-title'].textContent = t(update ? 'setup.title.update' : 'setup.title.install');
  elements['step-one-title'].textContent = t(update ? 'step1.title.update' : 'step1.title.install');
  elements['step-one-copy'].textContent = t(update ? 'step1.copy.update' : 'step1.copy.install');
  elements['step-two-title'].textContent = t(update ? 'step2.title.update' : 'step2.title.install');
  elements['step-two-copy'].textContent = t(update ? 'step2.copy.update' : 'step2.copy.install');
  elements['step-three-title'].textContent = t(update ? 'step3.title.update' : 'step3.title.install');
  elements['step-three-copy'].textContent = t(update ? 'step3.copy.update' : 'step3.copy.install');
  elements['connection-note-copy'].textContent = t(update ? 'connNote.update' : 'connNote.install');
  elements['download-interface'].textContent = t(update ? 'download.update' : 'download.install');
  elements['device-id-label'].textContent = t(update ? 'idLabel.update' : 'idLabel.install');
  elements['confirmation-note'].textContent = t(update ? 'confirmNote.update' : 'confirmNote.install');
  elements['reset-callout'].hidden = !update;
  for (const mode of ['update', 'install']) {
    const button = elements[`mode-${mode}`];
    button.setAttribute('aria-pressed', String(state.mode === mode));
    button.classList.toggle('button-primary', state.mode === mode);
    button.classList.toggle('button-secondary', state.mode !== mode);
  }
  elements['environment-notice'].hidden = supported();
  elements['environment-notice'].textContent = !window.isSecureContext ? t('notice.insecure') : t('notice.noFeature', {feature: update ? 'Web Serial' : 'WebUSB'});
}

function renderControls() {
  const busy = state.connecting || state.flashing || state.identityBusy;
  elements['connect-button'].disabled = !supported() || busy;
  elements['connect-button'].textContent = state.connecting ? t('connect.connecting') : state.flasher ? t('connect.disconnect') : t('connect.default');
  elements['board-confirmation'].disabled = busy || !state.flasher || !state.release;
  for (const k of ['flash','health','tools']) elements['tab-'+k].disabled=busy;
  document.getElementById('back-home').disabled=busy || Boolean(state.flasher);
  elements['reload-button'].disabled = busy || state.loading;
  for (const mode of ['update', 'install']) elements[`mode-${mode}`].disabled = busy;
  elements['flash-button'].disabled = busy || !supported() || !state.flasher || !state.release || state.release.role !== state.mode || !elements['board-confirmation'].checked;
  elements['flash-button-label'].textContent = state.flashing ? t('flashLabel.busy') : t('flashLabel.idle');
  elements['connection-state'].textContent = state.connecting ? t('state.connecting') : state.flasher ? t('state.connected') : t('state.disconnected');
  elements['connection-badge'].classList.toggle('connected', Boolean(state.flasher));
  elements['device-details'].hidden = !state.info;
  elements['action-hint'].textContent = state.identityBusy ? t('hint.identityBusy')
    : state.flashing ? t(state.mode === 'update' ? 'hint.flashing.update' : 'hint.flashing.install')
    : !supported() ? t('hint.unsupported') : !state.release ? (state.loading ? t('hint.loading') : t('hint.noRelease'))
    : !state.flasher ? t('hint.needConnect') : !elements['board-confirmation'].checked ? t('hint.needConfirm') : t('hint.ready');
}

function showStatus(title, message, error = false, { showVerify = false } = {}) {
  elements['operation-status'].hidden = false;
  elements['operation-status'].classList.toggle('error', error);
  elements['operation-title'].textContent = title;
  elements['operation-message'].textContent = message;
  elements['post-flash-actions'].hidden = !showVerify;
}

function errorText(error) {
  if (error?.name === 'NotFoundError') return t('err.noDevice');
  if (error?.name === 'SecurityError') return t('err.security');
  return error?.message || String(error);
}

function displayValue(value) {
  if (ArrayBuffer.isView(value) || Array.isArray(value)) return Array.from(value, byte => Number(byte).toString(16).padStart(2, '0')).join(' ').toUpperCase();
  return value == null ? t('val.unknown') : String(value);
}

async function closeQuietly(flasher) {
  if (flasher) try { await flasher.close(); } catch (error) { log(t('log.release', {error: errorText(error)})); }
}

async function disconnect() {
  const flasher = state.flasher; state.session++; state.device = null; state.flasher = null; state.info = null;
  elements['board-confirmation'].checked = false;
  elements['device-summary'].textContent = t(state.mode === 'update' ? 'dev.summary.update' : 'dev.summary.install');
  renderControls(); await closeQuietly(flasher);
}

function onProgress({phase, completed = 0, total = 0}) {
  const names = {prepare: t('progress.prepare'), erase: t('progress.erase'), write: t('progress.write'), verify: t('progress.verify'), done: t('progress.done')};
  const amount = total > 0 ? Math.min(100, Math.max(0, Math.round(completed / total * 100))) : 0;
  elements['progress-area'].hidden = false;
  elements['progress-phase'].textContent = names[phase] || phase;
  elements['progress-value'].textContent = `${amount}%`;
  elements['flash-progress'].value = amount;
  elements['flash-progress'].textContent = `${amount}%`;
}

elements['connect-button'].addEventListener('click', async () => {
  if (!supported() || state.connecting || state.flashing || state.identityBusy) return;
  if (state.flasher) {
    state.connecting = true;
    try { await disconnect(); log(t('log.closed')); } finally { state.connecting = false; renderControls(); }
    return;
  }
  elements['board-confirmation'].checked = false;
  state.connecting = true; const session = ++state.session; let flasher; let slowHintTimer;
  elements['operation-status'].hidden = true; elements['post-flash-actions'].hidden = true;
  elements['progress-area'].hidden = true; renderControls();
  try {
    // Permission request stays directly inside the click gesture.
    const device = await (state.mode === 'update' ? SerialUpdater.requestPort() : WebUsbTransport.requestDevice());
    state.device = device;
    if (state.mode === 'update') {
      elements['device-summary'].textContent = t('dev.handshaking');
      slowHintTimer = setTimeout(() => {
        if (state.connecting && session === state.session) {
          elements['device-summary'].textContent = t('dev.noAutoReset');
        }
      }, 2000);
    }
    flasher = state.mode === 'update' ? new SerialUpdater(device, {onProgress, onLog: log}) : new IspFlasher(new WebUsbTransport(device), {onProgress, onLog: log});
    const info = await flasher.connect();
    if (session !== state.session) throw new Error(t('connect.lost'));
    state.flasher = flasher; state.info = info;
    elements['chip-name'].textContent = displayValue(info.chipName);
    elements['boot-version'].textContent = displayValue(info.bootloaderVersion);
    elements['device-uid'].textContent = displayValue(state.mode === 'update' ? info.boardId : info.uid);
    elements['device-summary'].textContent = state.mode === 'update' ? (info.appValid === false ? t('dev.connected.appInvalid') : t('dev.connected.update')) : t('dev.connected.install');
    log(t('log.connected', {chip: displayValue(info.chipName), boot: displayValue(info.bootloaderVersion)}));
  } catch (error) {
    state.device = null; state.flasher = null; state.info = null;
    log(t('log.connectFail', {error: errorText(error)}));
    showStatus(t('op.connectFail'), t('op.connectFailMsg', {error: errorText(error), recovery: recovery()}), true);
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
  log(t('log.flashStart', {mode: state.mode, file: state.release.filename, size: state.release.size}));
  try {
    const result = await flasher.flash(state.release.bytes);
    const connectionLost = session !== state.session;
    // CONTROL returns verified only after COMMIT's size/CRC acknowledgement.
    // A later RUN disconnect cannot undo that durable result.
    if (connectionLost && !(state.mode === 'update' && result?.verified === true)) throw new Error(t('err.flashLostConn'));
    if (result?.verified !== true) throw new Error(t('err.noVerify'));
    onProgress({phase: 'done', completed: 1, total: 1});
    const message = state.mode === 'update' ? connectionLost ? t('msg.updateLostConn') : result.runAcknowledged === true ? t('msg.updateRunAck') : t('msg.updateNoRunAck') : t('msg.installDone');
    log(message);
    showStatus(t('op.flashDone'), message, false, { showVerify: true });
  } catch (error) {
    log(t('log.flashFail', {error: errorText(error)}));
    showStatus(t('op.flashFail'), t('op.flashFailMsg', {error: errorText(error), recovery: recovery()}), true);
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
    elements['copy-log-button'].textContent = t('log.copied');
    setTimeout(() => { elements['copy-log-button'].textContent = t('log.copy'); }, 1500);
  } catch {
    log(t('clipboard.denied'));
  }
});

elements['export-log-button'].addEventListener('click', () => {
  const text = [t('log.exportHeader', {mode: state.mode}), t('log.exportTime', {time: new Date().toISOString()}), t('log.exportSha', {sha: state.release?.sha256 || t('log.shaNone')}), '', ...state.logs, ''].join('\n');
  const url = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'})), link = document.createElement('a');
  link.href = url; link.download = `fd21c-flash-${Date.now()}.txt`; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

window.addEventListener('beforeunload', event => { if (state.flashing) { event.preventDefault(); event.returnValue = ''; } });

function unplugged(device) {
  if (device !== state.device) return;
  const old = state.flasher; state.session++; state.device = null; state.flasher = null; state.info = null;
  elements['board-confirmation'].checked = false;
  void closeQuietly(old); log(t('log.disconnected')); showStatus(t('op.disconnected'), recovery(), state.flashing); renderControls();
}
if (navigator.usb) navigator.usb.addEventListener('disconnect', event => unplugged(event.device));
if (navigator.serial) navigator.serial.addEventListener('disconnect', event => unplugged(event.port || event.target));

function paintRelease() {
  if (!state.release) return;
  elements['firmware-version'].textContent = `v${state.release.version}`;
  elements['hero-firmware-version'].textContent = `v${state.release.version}`;
  elements['firmware-summary'].textContent = `${t(state.mode === 'update' ? 'fw.summaryUpdate' : 'fw.summaryInstall')} · ${t('fw.summaryTail', {kib: (state.release.size / 1024).toFixed(1)})}`;
}

async function prepareRelease() {
  const mode = state.mode, generation = ++state.loadGeneration;
  state.loading = true; state.release = null;
  elements['reload-button'].hidden = true;
  elements['firmware-version'].textContent = t('fw.loading');
  for (const k of ['firmware-filename','firmware-sha','firmware-board']) elements[k].textContent='—';
  elements['firmware-summary'].textContent = t('fw.verifying');
  elements['firmware-check'].textContent = '···';
  renderControls();
  try {
    const release = await loadRelease({mode});
    if (generation !== state.loadGeneration || mode !== state.mode) return;
    if (release.role !== mode) throw new Error(t('fw.mismatch'));
    state.release = release;
    paintRelease();
    elements['firmware-check'].textContent = '✓';
    elements['firmware-filename'].textContent = release.filename;
    elements['firmware-board'].textContent = release.board;
    elements['firmware-sha'].textContent = release.sha256;
    log(t('log.fwVerified', {version: release.version, mode}));
  } catch (error) {
    if (generation !== state.loadGeneration) return;
    elements['firmware-version'].textContent = t('fw.loadFail');
    elements['firmware-summary'].textContent = errorText(error);
    elements['firmware-check'].textContent = '!';
    elements['reload-button'].hidden = false;
    log(t('log.fwFail', {error: errorText(error)}));
  } finally {
    if (generation === state.loadGeneration) { state.loading = false; renderControls(); }
  }
}

for (const mode of ['update', 'install']) {
  elements[`mode-${mode}`].addEventListener('click', async () => {
    if (state.connecting || state.flashing || state.identityBusy || mode === state.mode) return;
    // Invalidate previous load before awaiting connection cleanup.
    state.loadGeneration++; state.release = null;  state.connecting = true;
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

applyStatic();
renderEnvCheck();
switchTab('flash');
renderMode();
renderControls();
log(t('bootStart'));
prepareRelease();
mountDeviceIdentity({
  isFlashBusy: () => state.connecting || state.flashing || Boolean(state.flasher),
  onBusyChange: (busy) => { state.identityBusy = Boolean(busy); renderControls(); },
  onLog: log,
});

elements['board-confirmation'].checked=false;
document.getElementById('back-home').addEventListener('click', () => {
  if (!state.connecting && !state.flashing && !state.flasher && !state.identityBusy) window.location.assign('../');
});

// 语言切换：重绘静态标签与所有依赖语言的动态文案。
wireToggles();
onChange(() => { renderEnvCheck(); renderMode(); renderControls(); paintRelease(); });
