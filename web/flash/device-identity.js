// Customer build 2026-12-14. See SOURCES.md.
// "设备体检与身份" panel: read the board's firmware, factory UID, run health
// selftest (clocks, PING RTT, STATE flags/errors), or blink ACT LED over
// WebUSB directly, without the vendor serial driver.

import { Ch341Uart } from './ch341.js';
import { Fd21cLink } from './fd21c.js';
import { t } from './i18n.js';

function setState(elements, state, message) {
  elements.state.textContent = t('id.state.' + state);
  elements.state.dataset.state = state;
  if (message !== undefined) elements.hint.textContent = message;
}

function formatError(error) {
  const name = error?.name ?? '';
  const secure = Boolean(globalThis.isSecureContext);
  if (name === 'NotFoundError') {
    return t('id.err.noDevice');
  }
  if (name === 'SecurityError' && !secure) {
    return t('id.err.insecure');
  }
  if (name === 'SecurityError') {
    return t('id.err.denied');
  }
  if (name === 'NetworkError' || /busy|access|claim/i.test(String(error?.message))) {
    return t('id.err.busy');
  }
  return String(error?.message ?? error);
}

function renderResult(elements, result) {
  const uidHex = Array.from(result.uid, (b) => b.toString(16).padStart(2, '0').toUpperCase()).join('');
  elements.firmware.textContent = `v${result.info.firmware}`;
  elements.board.textContent = result.info.pcb;
  elements.uid.textContent = uidHex;
  elements.serial.textContent = result.serial;
  elements.facts.hidden = false;
  if (elements.empty) elements.empty.hidden = true;

  if (elements.healthMetrics) {
    const sysMhz = Math.round(result.info.sysclk / 1e6);
    const usbMhz = Math.round(result.info.usbclk / 1e6);
    elements.healthClock.textContent = `${sysMhz} / ${usbMhz} MHz ${result.info.clocksOk && result.state.clockOk ? '✓' : t('id.clock.abnormal')}`;
    elements.healthPing.textContent = t('id.ping.value', {ms: result.ping.rttMs, bytes: result.ping.bytes});
    elements.healthVbus.textContent = result.state.targetPresent ? t('id.vbus.yes') : t('id.vbus.no');
    const errParts = [];
    if (result.state.fault) errParts.push('FAULT');
    errParts.push(`rx=${result.state.rxErrors}`, `ovf=${result.state.eventOverflows}`);
    elements.healthErrors.textContent = errParts.join(' · ');
    elements.healthMetrics.hidden = false;
  }
}

function wireCopy(button, sourceEl, label, onLog) {
  if (!button || !sourceEl) return;
  button.addEventListener('click', async () => {
    const text = sourceEl.textContent?.trim();
    if (!text || text === '—') return;
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = t('id.copied');
      setTimeout(() => { button.textContent = t('id.copy'); }, 1500);
      onLog(t('id.copiedLog', {label}));
    } catch {
      onLog(t('id.copyFailLog', {label}));
    }
  });
}

export function mountDeviceIdentity({
  isFlashBusy = () => false,
  onBusyChange = () => {},
  onLog = () => {},
} = {}) {
  const connectButton = document.getElementById('identity-connect');
  if (!connectButton) return;
  const locateButton = document.getElementById('identity-locate');
  const elements = {
    connectButton,
    locateButton,
    state: document.getElementById('identity-state'),
    hint: document.getElementById('identity-hint'),
    facts: document.getElementById('identity-facts'),
    firmware: document.getElementById('identity-firmware'),
    board: document.getElementById('identity-board'),
    uid: document.getElementById('identity-uid'),
    serial: document.getElementById('identity-serial'),
    empty: document.getElementById('identity-empty'),
    healthMetrics: document.getElementById('health-metrics'),
    healthClock: document.getElementById('health-clock'),
    healthPing: document.getElementById('health-ping'),
    healthVbus: document.getElementById('health-vbus'),
    healthErrors: document.getElementById('health-errors'),
  };

  wireCopy(document.getElementById('copy-uid'), elements.uid, t('id.label.uid'), onLog);
  wireCopy(document.getElementById('copy-serial'), elements.serial, t('id.label.serial'), onLog);

  let busy = false;
  const setBusy = (next) => {
    busy = next;
    connectButton.disabled = next;
    if (locateButton) locateButton.disabled = next;
    onBusyChange(next);
  };

  async function runWebUsbTask(taskName, work) {
    if (busy) return;
    if (isFlashBusy()) {
      const msg = t('id.flashBusy');
      setState(elements, 'failed', msg);
      onLog(t('id.skipLog', {task: taskName, msg}));
      return;
    }
    setBusy(true);
    elements.facts.hidden=true;
    if (elements.healthMetrics) elements.healthMetrics.hidden=true;
    if (elements.empty) elements.empty.hidden=false;
    setState(elements, 'working', t('id.selectPrompt'));
    let uart;
    let link;
    try {
      const device = await Ch341Uart.request();
      uart = new Ch341Uart(device, { onLog: (msg) => onLog(`[CH341] ${msg}`) });
      await uart.open({ baud: 115200 });
      link = new Fd21cLink(uart, { baud: 921600, onLog: (msg) => onLog(t('id.linkPrefix', {msg})) });
      await link.open();
      await work(link);
    } catch (error) {
      const msg = formatError(error);
      setState(elements, 'failed', msg);
      onLog(t('id.failLog', {task: taskName, msg}));
    } finally {
      if (link) await link.close().catch((err) => onLog(t('id.closeLinkErr', {error: err?.message || err})));
      if (uart) await uart.close().catch((err) => onLog(t('id.closeCh341Err', {error: err?.message || err})));
      setBusy(false);
    }
  }

  connectButton.addEventListener('click', () => runWebUsbTask(t('id.task.identity'), async (link) => {
    const result = await link.selftest();
    renderResult(elements, result);
    if (result.passed) {
      setState(elements, 'ok', t('id.ok'));
    } else {
      setState(elements, 'warn', t('id.warn'));
    }
    onLog(t('id.resultLog', {
      pcb: result.info.pcb,
      fw: result.info.firmware,
      ping: result.ping.rttMs,
      rx: result.state.rxErrors,
      ovf: result.state.eventOverflows,
      verdict: result.passed ? 'PASS' : 'WARN',
    }));
  }));

  if (locateButton) {
    locateButton.addEventListener('click', () => runWebUsbTask(t('id.task.locate'), async (link) => {
      setState(elements, 'working', t('id.locating'));
      await link.locateBoard({ flashes: 3, intervalMs: 180 });
      setState(elements, 'located', t('id.located'));
      onLog(t('id.locateLog', {pcb: link.info.pcb, fw: link.info.firmware}));
    }));
  }
}
