// Customer build 2026-12-14. See SOURCES.md.
// "设备体检与身份" panel: read the board's firmware, factory UID, run health
// selftest (clocks, PING RTT, STATE flags/errors), or blink ACT LED over
// WebUSB directly, without the vendor serial driver.

import { Ch341Uart } from './ch341.js';
import { Fd21cLink } from './fd21c.js';

const STATE_TEXT = {
  idle: '未连接',
  working: '通信中',
  ok: '自检通过',
  warn: '已读取（有告警）',
  located: '已闪烁定位',
  failed: '失败',
};

function setState(elements, state, message) {
  elements.state.textContent = STATE_TEXT[state] ?? state;
  elements.state.dataset.state = state;
  if (message !== undefined) elements.hint.textContent = message;
}

function formatError(error) {
  const name = error?.name ?? '';
  const secure = Boolean(globalThis.isSecureContext);
  if (name === 'NotFoundError') {
    return '没有选择设备。请确认 CONTROL 已接电脑，并在列表中选择 CH341（1A86:5523）。';
  }
  if (name === 'SecurityError' && !secure) {
    return '页面不在安全上下文：必须通过 HTTPS 或本机 localhost 打开。';
  }
  if (name === 'SecurityError') {
    return '浏览器拒绝了本次请求：需要你亲自点击按钮，且设备未被其他程序占用。';
  }
  if (name === 'NetworkError' || /busy|access|claim/i.test(String(error?.message))) {
    return '设备被占用：系统串口驱动或烧录区可能正持有该设备。请先断开其他串口工具后重试。';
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
    elements.healthClock.textContent = `${sysMhz} / ${usbMhz} MHz ${result.info.clocksOk && result.state.clockOk ? '✓' : '异常'}`;
    elements.healthPing.textContent = `${result.ping.rttMs} ms（${result.ping.bytes} B）`;
    elements.healthVbus.textContent = result.state.targetPresent ? '检测到 VBUS' : '无 VBUS';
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
      button.textContent = '已复制';
      setTimeout(() => { button.textContent = '复制'; }, 1500);
      onLog(`已复制${label}`);
    } catch {
      onLog(`复制${label}失败，请手动选中复制。`);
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

  wireCopy(document.getElementById('copy-uid'), elements.uid, '芯片 UID', onLog);
  wireCopy(document.getElementById('copy-serial'), elements.serial, '设备序列号', onLog);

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
      const msg = '烧录区正在连接或擦写 CONTROL 接口，请先断开烧录连接后再执行体检。';
      setState(elements, 'failed', msg);
      onLog(`[设备体检] 跳过${taskName}：${msg}`);
      return;
    }
    setBusy(true);
    elements.facts.hidden=true;
    if (elements.healthMetrics) elements.healthMetrics.hidden=true;
    if (elements.empty) elements.empty.hidden=false;
    setState(elements, 'working', '请在弹出的设备列表中选择 CH341（1A86:5523）。');
    let uart;
    let link;
    try {
      const device = await Ch341Uart.request();
      uart = new Ch341Uart(device, { onLog: (msg) => onLog(`[CH341] ${msg}`) });
      await uart.open({ baud: 115200 });
      link = new Fd21cLink(uart, { baud: 921600, onLog: (msg) => onLog(`[链路] ${msg}`) });
      await link.open();
      await work(link);
    } catch (error) {
      const msg = formatError(error);
      setState(elements, 'failed', msg);
      onLog(`[设备体检] ${taskName}失败：${msg}`);
    } finally {
      if (link) await link.close().catch((err) => onLog(`[设备体检] 关闭链路异常：${err?.message || err}`));
      if (uart) await uart.close().catch((err) => onLog(`[设备体检] 关闭 CH341 异常：${err?.message || err}`));
      setBusy(false);
    }
  }

  connectButton.addEventListener('click', () => runWebUsbTask('身份与自检', async (link) => {
    const result = await link.selftest();
    renderResult(elements, result);
    if (result.passed) {
      setState(elements, 'ok', '时钟、PING 与链路状态均正常；序列号由芯片出厂 UID 派生（只读）。');
    } else {
      setState(elements, 'warn', '身份已读取，但自检存在异常计数或时钟告警，请查看上方指标。');
    }
    onLog(`[设备体检] ${result.info.pcb} v${result.info.firmware} · PING ${result.ping.rttMs}ms · rx=${result.state.rxErrors} ovf=${result.state.eventOverflows} (${result.passed ? 'PASS' : 'WARN'})`);
  }));

  if (locateButton) {
    locateButton.addEventListener('click', () => runWebUsbTask('闪灯找板', async (link) => {
      setState(elements, 'working', '正在闪烁板载 ACT 指示灯（3 次）…');
      await link.locateBoard({ flashes: 3, intervalMs: 180 });
      setState(elements, 'located', '已完成 ACT 指示灯 3 次闪烁，可据此确认对应的物理板卡。');
      onLog(`[设备体检] 已完成 ACT LED 闪灯定位（${link.info.pcb} v${link.info.firmware}）。`);
    }));
  }
}
