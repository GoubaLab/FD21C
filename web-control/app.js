"use strict";

// i18n: delegate to the runtime in the browser; in Node/tests fall back to the key's zh text.
const t = (key, vars) => (typeof window !== "undefined" && window.FD21C_I18N) ? window.FD21C_I18N.t(key, vars) : key;

const $ = (id) => document.getElementById(id);
const MAX_LINES = 5000;
const MAX_NODES = 1200;

const state = {
  port: null,
  ports: [],
  currentRun: null,
  currentProject: null,
  project: null,
  running: false,
  view: "overview",
  tab: "log",
  paused: false,
  filter: "",
  fuzzFilter: "all",
  fuzzTier: "smoke",
  graphNodeFilter: null,
  fuzzSetupCollapsed: false,
  fuzzResults: [],
  graphData: null,
  activeGraphNode: null,
  activeGraphLabel: t("top.job.idle"),
  stageList: [],
  stageSource: "empty",
  stageAvailable: [],
  stageJsonMode: false,
  lastReportData: null,
  reportRawMode: false,
  lastVerifyReport: null,
  log: [],
  trace: [],
  logJob: null,
  traceJob: null,
  devices: [],
  usb2shell: { hex: "", pointers: [], canaries: [], count: 0 },
  usb2shellChain: { stages: {}, notes: [], text: [], slots: [] },
  agentBusy: false,
  baselineBusy: false,
  verifyBusy: false,
  overviewRuns: [],
};

const VIEW_NAMES = {
  overview: "台架概览",
  diag: "诊断与身份",
  devices: "设备仿真",
  automation: "键鼠编排",
  fuzz: "Fuzz 工作台",
  logs: "日志与请求",
  reports: "报告与 Crash",
  agent: "AI Agent",
  flasher: "固件升级",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function parseUsb2ShellChain(line) {
  const text = String(line ?? "");
  let match = text.match(/\[USB2SHELL-CHAIN\] STAGE (\S+) (\S+)(.*)/);
  if (match) {
    return { type: "stage", stage: match[1], status: match[2], detail: match[3].trim() };
  }
  match = text.match(/\[USB2SHELL-CHAIN\] NOTE (.*)/);
  if (match) return { type: "note", text: match[1].trim() };
  match = text.match(/\[USB2SHELL-CHAIN\] (TEXT|SLOT) (?:buf)?\+(\d+) (0x[0-9a-fA-F]+)/);
  if (match) return { type: match[1].toLowerCase(), offset: Number(match[2]), value: match[3].toLowerCase() };
  return null;
}

function feedUsb2ShellChain(line) {
  const parsed = parseUsb2ShellChain(line);
  if (!parsed) return;
  if (parsed.type === "stage") {
    state.usb2shellChain.stages[parsed.stage] = { status: parsed.status, detail: parsed.detail };
  } else if (parsed.type === "note") {
    state.usb2shellChain.notes.push(parsed.text);
  } else if (parsed.type === "text") {
    state.usb2shellChain.text.push({ offset: parsed.offset, value: parsed.value });
  } else if (parsed.type === "slot") {
    state.usb2shellChain.slots.push({ offset: parsed.offset, value: parsed.value });
  }
  renderUsb2ShellChain();
}

function renderUsb2ShellChain() {
  if (typeof document === "undefined") return;
  const panel = $("usb2shellChainPanel");
  if (!panel) return;
  const data = state.usb2shellChain;
  const stages = Object.entries(data.stages);
  if (!stages.length && !data.notes.length) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const badge = $("usb2shellChainBadge");
  const output = $("usb2shellChainStages");
  const failed = stages.some(([, item]) => /blocked|aborted|needs-calibration/.test(item.status));
  const planned = stages.some(([name, item]) => name === "trigger" && item.status === "planned");
  if (badge) {
    badge.textContent = failed ? t("dev.chain.badgeBlocked") : planned ? t("dev.chain.badgePlanned") : t("state.running");
    badge.className = `tag ${failed ? "" : "ok"}`;
  }
  if (output) {
    const lines = stages.map(([name, item]) => {
      const suffix = item.detail ? `  ${item.detail}` : "";
      return `${name.padEnd(12)} ${item.status}${suffix}`;
    });
    for (const note of data.notes) lines.push(`note         ${note}`);
    output.textContent = lines.join("\n");
  }
}

function parseUsb2ShellLeak(line) {
  const text = String(line ?? "");
  let match = text.match(/\[USB2SHELL\] LEAK64 ([0-9a-fA-F]+)/);
  if (match) return { type: "leak", hex: match[1].toLowerCase() };
  match = text.match(/\[USB2SHELL\] PTR (\d+) (0x[0-9a-fA-F]+)/);
  if (match) return { type: "ptr", offset: Number(match[1]), value: match[2].toLowerCase() };
  match = text.match(/\[USB2SHELL\] CANARY (\d+) (0x[0-9a-fA-F]+)/);
  if (match) return { type: "canary", offset: Number(match[1]), value: match[2].toLowerCase() };
  if (text.includes("[USB2SHELL] device connected")) return { type: "start" };
  if (text.includes("[USB2SHELL] LEAK_DONE")) return { type: "done" };
  return null;
}

function formatLeakHex(hex) {
  const clean = String(hex ?? "").replace(/[^0-9a-fA-F]/g, "");
  const bytes = [];
  for (let index = 0; index + 1 < clean.length; index += 2) {
    bytes.push(parseInt(clean.slice(index, index + 2), 16));
  }
  const lines = [];
  for (let index = 0; index < bytes.length; index += 16) {
    const chunk = bytes.slice(index, index + 16);
    const hexPart = chunk.map((byte) => byte.toString(16).padStart(2, "0")).join(" ");
    const ascii = chunk.map((byte) => (byte >= 0x20 && byte < 0x7f ? String.fromCharCode(byte) : ".")).join("");
    lines.push(`${index.toString(16).padStart(4, "0")}  ${hexPart.padEnd(47)}  |${ascii}|`);
  }
  return lines.join("\n");
}

function feedUsb2ShellLine(line) {
  const parsed = parseUsb2ShellLeak(line);
  if (!parsed) return;
  if (parsed.type === "start") {
    state.usb2shell = { hex: "", pointers: [], canaries: [], count: 0 };
  } else if (parsed.type === "leak") {
    state.usb2shell.hex = parsed.hex;
    state.usb2shell.count += 1;
  } else if (parsed.type === "ptr") {
    state.usb2shell.pointers.push({ offset: parsed.offset, value: parsed.value });
  } else if (parsed.type === "canary") {
    state.usb2shell.canaries.push({ offset: parsed.offset, value: parsed.value });
  }
  renderUsb2Shell();
}

function renderUsb2Shell() {
  if (typeof document === "undefined") return;
  const panel = $("usb2shellPanel");
  if (!panel) return;
  const data = state.usb2shell;
  if (!data.count && !data.hex) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const badge = $("usb2shellBadge");
  const summary = $("usb2shellSummary");
  const output = $("usb2shellLeak");
  const copy = $("usb2shellCopy");
  const addresses = data.pointers.map((item) => `+${item.offset} ${item.value}`);
  const canaries = data.canaries.map((item) => `+${item.offset} ${item.value}`);
  if (badge) {
    badge.textContent = data.hex ? t("dev.usb2shell.captured", { count: data.count }) : t("dev.usb2shell.waiting");
    badge.className = `tag ${data.hex ? "ok" : ""}`;
  }
  if (summary) {
    const parts = [];
    if (data.hex) parts.push(t("dev.usb2shell.bytes", { n: data.hex.length / 2 }));
    if (addresses.length) parts.push(t("dev.usb2shell.kernelAddr", { addrs: addresses.join(" · ") }));
    if (canaries.length) parts.push(t("dev.usb2shell.canaryCand", { items: canaries.join(" · ") }));
    summary.textContent = parts.length ? parts.join(t("common.listSep")) : t("dev.usb2shell.waitMode");
  }
  if (output) {
    output.textContent = data.hex
      ? `${formatLeakHex(data.hex)}\n\n${t("dev.usb2shell.pointers")}\n${addresses.join("\n") || t("common.none")}`
      : t("dev.usb2shell.waitMode");
  }
  if (copy) copy.disabled = !data.hex;
}

function fuzzCellColor(colIndex, rawValue) {
  if (colIndex === 2) {
    if (rawValue === true || rawValue === "true" || rawValue === "True") return "var(--ok)";
    if (rawValue === false || rawValue === "false" || rawValue === "False") return "var(--warn)";
  }
  if (colIndex === 9 && rawValue !== 0 && rawValue !== null && rawValue !== undefined && rawValue !== "—") {
    return "var(--bad)";
  }
  if (colIndex === 10) {
    if (rawValue === false || rawValue === "false" || rawValue === "False") return "var(--bad)";
    if (rawValue === true || rawValue === "true" || rawValue === "True") return "var(--ok)";
  }
  return "";
}

function renderMarkdownSafe(raw) {
  const text = String(raw ?? "");
  const codeBlocks = [];
  const placeholderText = text.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_m, _lang, code) => {
    const token = `@@CODEBLOCK_${codeBlocks.length}@@`;
    codeBlocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return token;
  });

  const lines = placeholderText.split(/\r?\n/);
  const out = [];
  let inList = false;
  const formatInline = (line) => escapeHtml(line)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  const closeList = () => { if (inList) { out.push("</ul>"); inList = false; } };
  const isTableRow = (s) => /^\|.*\|$/.test(s.trim());
  const isTableSep = (s) => { const t = s.trim(); return /^[|:\-\s]+$/.test(t) && t.includes("-") && t.includes("|"); };
  const splitCells = (s) => s.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();
    if (/^@@CODEBLOCK_\d+@@$/.test(trimmed)) {
      closeList();
      const idx = Number(trimmed.slice(12, -2));
      out.push(codeBlocks[idx]);
      continue;
    }
    // GFM pipe table: a row immediately followed by a |---|---| separator.
    if (isTableRow(trimmed) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      closeList();
      const header = splitCells(trimmed);
      i += 2;
      const rows = [];
      while (i < lines.length && isTableRow(lines[i].trim())) { rows.push(splitCells(lines[i].trim())); i++; }
      i -= 1;
      let table = "<table><thead><tr>" + header.map((c) => `<th>${formatInline(c)}</th>`).join("") + "</tr></thead><tbody>";
      for (const row of rows) table += "<tr>" + row.map((c) => `<td>${formatInline(c)}</td>`).join("") + "</tr>";
      out.push(table + "</tbody></table>");
      continue;
    }
    const heading = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      closeList();
      const tag = heading[1].length <= 2 ? "h3" : "h4";
      out.push(`<${tag}>${formatInline(heading[2])}</${tag}>`);
      continue;
    }
    const bullet = trimmed.match(/^[-*•]\s+(.+)$/) || trimmed.match(/^\d+\.\s+(.+)$/);
    if (bullet) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${formatInline(bullet[1])}</li>`);
      continue;
    }
    closeList();
    if (trimmed) out.push(`<p>${formatInline(line)}</p>`);
  }
  closeList();
  return out.join("");
}

const STAGE_NODE = {
  device_descriptor: "device",
  configuration_descriptor: "config",
  device_qualifier_descriptor: "device",
  string_descriptor: "string2",
  string_descriptor_zero: "string0",
  hid_report_descriptor: "hid_report",
};

function collectTreeIds(node, set = new Set()) {
  if (!node) return set;
  set.add(node.id);
  for (const child of node.children || []) collectTreeIds(child, set);
  return set;
}

function resolveGraphNode(item, treeIds = new Set()) {
  const rawTarget = String(item?.target || "").trim();
  const rawName = String(item?.name || item?.mutation || "").trim();
  const mapped = STAGE_NODE[rawTarget] || rawTarget;
  if (mapped && treeIds.has(mapped)) return mapped;
  if (/^string\d+$/.test(mapped)) return mapped;

  const probe = `${rawTarget} ${rawName}`.toLowerCase();
  if (/\bdevice\b|^device[._-]|bmaxpacketsize0|bnumconfigurations|bdescriptortype/.test(probe)) return "device";
  if (/\bconfig\b|^config[._-]|wtotallength|bnuminterfaces|bconfigurationvalue/.test(probe)) return "config";
  if (/hid_report|report_desc|\bhid\b/.test(probe)) return treeIds.has("hid_report") ? "hid_report" : "dyn:hid_report";
  if (/string0|string_descriptor_zero|langid/.test(probe)) return "string0";
  if (/string/.test(probe)) return "string2";
  if (/endpoint|\bep\d|\bwmaxpacketsize|bendpointaddress/.test(probe)) {
    const firstEp = Array.from(treeIds).find((id) => /^ep\d+$/.test(id));
    return firstEp || "dyn:endpoint";
  }
  if (/iface|interface/.test(probe)) {
    return treeIds.has("iface0") ? "iface0" : "config";
  }
  if (rawTarget) return `dyn:${rawTarget}`;
  if (rawName && rawName !== "baseline") return `dyn:${rawName.split(/[.\s:]/)[0]}`;
  return "device";
}

function extractCaseField(item) {
  if (item?.field) return String(item.field);
  const name = String(item?.name || item?.mutation || "");
  const m = name.match(/\.([A-Za-z0-9_-]+)(?:=|\(|$)/);
  return m ? m[1] : "";
}

function resolveGraphFieldNode(item, parentId) {
  const fld = extractCaseField(item);
  return fld ? `fld:${parentId}:${fld}` : parentId;
}

function findNodeById(node, id) {
  if (!node) return null;
  if (node.id === id) return node;
  for (const child of node.children || []) {
    const hit = findNodeById(child, id);
    if (hit) return hit;
  }
  return null;
}

function cloneTreeWithDynamicNodes(baseTree, cases) {
  const tree = JSON.parse(JSON.stringify(baseTree || {
    id: "device",
    label: "device (live)",
    children: [
      { id: "config", label: "config", children: [{ id: "iface0", label: "iface0", children: [] }] },
    ],
  }));
  const treeIds = collectTreeIds(tree);
  const attachParent = (tree.children?.[0]?.children?.[0]) || tree.children?.[0] || tree;
  for (const item of cases || []) {
    const nodeId = resolveGraphNode(item, treeIds);
    if (!treeIds.has(nodeId)) {
      treeIds.add(nodeId);
      const isStringNode = /^string\d+$/.test(nodeId);
      const label = nodeId.startsWith("dyn:") ? `${nodeId.slice(4)} (${t("fuzz.dynamicTag")})` : nodeId;
      const targetParent = isStringNode ? tree : attachParent;
      targetParent.children = targetParent.children || [];
      targetParent.children.push({ id: nodeId, label, children: [] });
    }
    const fld = extractCaseField(item);
    if (fld) {
      const fldNodeId = `fld:${nodeId}:${fld}`;
      if (!treeIds.has(fldNodeId)) {
        const parentNode = findNodeById(tree, nodeId);
        if (parentNode) {
          treeIds.add(fldNodeId);
          parentNode.children = parentNode.children || [];
          parentNode.children.push({ id: fldNodeId, label: `.${fld}`, isField: true, parentNodeId: nodeId, children: [] });
        }
      }
    }
  }
  return { tree, treeIds };
}

async function api(path, body) {
  // 让后端消息（/api/devices 标签、错误文案等）跟随当前界面语言。
  const lang = (typeof window !== "undefined" && window.FD21C_I18N) ? window.FD21C_I18N.lang : "zh";
  const options = body === undefined ? {
    headers: { "X-Lang": lang },
  } : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Lang": lang },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function toast(message, kind = "", timeout = 3800) {
  const node = document.createElement("div");
  node.className = `toast ${kind}`.trim();
  node.textContent = message;
  $("toastStack").appendChild(node);
  setTimeout(() => node.remove(), timeout);
}

function setJobBadge(text, kind = "") {
  $("jobBadge").textContent = text;
  $("jobBadge").className = `badge ${kind}`.trim();
}

function syncBusyControls() {
  const busy = state.running || state.baselineBusy || state.verifyBusy;
  const busyTitle = busy ? t("msg.busyControl") : "";
  document.querySelectorAll("#deviceList button[data-device]").forEach((btn) => {
    btn.disabled = busy;
    btn.title = busyTitle;
  });
  document.querySelectorAll("#view-diag button[data-cmd]").forEach((btn) => {
    btn.disabled = busy;
    btn.title = busyTitle;
  });
  for (const id of ["runFuzz", "resumeFuzz", "hostScanBtn", "projectInit", "baselineInit", "diagVerifyBtn", "overviewVerify", "autoRunBtn"]) {
    const el = $(id);
    if (el) {
      el.disabled = busy;
      el.title = busyTitle;
    }
  }
}

function updatePortHint(portName) {
  const chosen = (state.ports || []).find((port) => port.port === portName);
  const hint = chosen
    ? (chosen.looks_like_control ? t("top.port.ch341") : t("top.port.notCh341"))
    : t("top.port.none");
  $("portHint").textContent = hint;
  $("overviewPort").textContent = portName || t("ov.metric.port.none");
  $("overviewPortHint").textContent = hint;
}

function updateReportContext() {
  const el = $("reportContext");
  if (!el) return;
  const projLabel = state.project ? `${state.project.name} (${state.project.base})` : t("rep.noProject");
  if (state.currentRun) {
    el.textContent = t("rep.ctxWithRun", { proj: projLabel, run: state.currentRun });
  } else {
    el.textContent = t("rep.ctxNoRun", { proj: projLabel });
  }
}

function setFuzzSetupCollapsed(collapsed) {
  state.fuzzSetupCollapsed = Boolean(collapsed);
  const body = $("fuzzSetupBody");
  const btn = $("toggleFuzzSetup");
  if (body) body.classList.toggle("hidden", state.fuzzSetupCollapsed);
  if (btn) btn.textContent = state.fuzzSetupCollapsed ? t("fuzz.expandSetup") : t("fuzz.collapseSetup");
}

function switchView(name, { skipLoad = false } = {}) {
  if (!VIEW_NAMES[name]) return;
  state.view = name;
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("hidden", section.id !== `view-${name}`);
  });
  document.querySelectorAll("#nav button").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === name);
  });
  // On the mobile horizontal nav strip, keep the active view's button in view.
  document.querySelector("#nav button.active")?.scrollIntoView({ inline: "center", block: "nearest" });
  $("crumb").textContent = `${t("crumb.console")} / ${t("nav.view." + name)}`;
  if (location.hash !== `#${name}`) history.replaceState(null, "", `#${name}`);
  if (skipLoad) return;
  if (name === "overview") loadOverview().catch((error) => toast(error.message, "bad"));
  if (name === "automation") window.FDAuto?.onOpen();
  if (name === "fuzz") {
    loadProjects().then(loadRuns).then(() => {
      loadFuzz();
      loadGraph().catch(() => {});
      loadCrashes().catch(() => {});
      if ($("stageEditorPanel") && !$("stageEditorPanel").classList.contains("hidden")) {
        loadProjectStages().catch(() => {});
      }
    }).catch((error) => toast(error.message, "bad"));
  }
  if (name === "agent") loadAgentConfigSafe();
  if (name === "reports") {
    updateReportContext();
    loadCrashes().catch(() => {});
    loadReport(false).catch(() => {});
  }
}

async function loadPorts() {
  const data = await api("/api/ports");
  state.ports = data.ports || [];
  const select = $("portSelect");
  const previous = select.value;
  select.innerHTML = "";
  for (const port of state.ports) {
    const option = document.createElement("option");
    option.value = port.port;
    option.textContent = `${port.port} — ${port.description}`;
    select.appendChild(option);
  }
  const preferred = state.ports.find((port) => port.looks_like_control);
  select.value = state.ports.some((port) => port.port === previous) ? previous
    : (preferred ? preferred.port : (state.ports[0] || {}).port || "");
  state.port = select.value || null;
  updatePortHint(state.port);
}

const DEVICE_CATS = {
  hello: "dev.cat.hid", keyboard: "dev.cat.hid", mouse: "dev.cat.hid", badusb: "dev.cat.hid",
  composite: "dev.cat.compositeBulk", loopback: "dev.cat.compositeBulk",
  mass_storage: "dev.cat.storage", usb2shell: "dev.cat.uas", usb2shell_chain: "dev.cat.uas",
  gps: "dev.cat.serialGps", cdc_acm: "dev.cat.serial", ftdi: "dev.cat.serial", hackrf: "dev.cat.vendor",
};

const GPS_CITY_PRESETS = [
  { labelKey: "dev.gps.bund", lat: 31.2397, lon: 121.4900 },
  { labelKey: "dev.gps.tiananmen", lat: 39.9087, lon: 116.3975 },
  { labelKey: "dev.gps.shenzhenBay", lat: 22.5170, lon: 113.9442 },
  { labelKey: "dev.gps.shinjuku", lat: 35.6895, lon: 139.6917 },
];

async function loadDevices() {
  const data = await api("/api/devices");
  state.devices = data.devices;
  const list = $("deviceList");
  list.innerHTML = "";
  for (const device of data.devices) {
    const visibleFields = (device.fields || []).filter((f) => f.name !== "confirm");
    const card = document.createElement("article");
    card.className = `device${visibleFields.length >= 4 ? " device-wide" : ""}`;
    card.dataset.cardDevice = device.id;

    const head = document.createElement("div");
    head.className = "device-head";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = device.title;
    const cat = document.createElement("span");
    cat.className = "tag";
    cat.textContent = t(DEVICE_CATS[device.id] || "dev.cat.usb");
    head.append(title, cat);

    const detail = document.createElement("div");
    detail.className = "detail";
    detail.textContent = device.detail;
    card.append(head, detail);

    if (device.id === "gps") {
      const presetsBar = document.createElement("div");
      presetsBar.className = "device-presets";
      const hint = document.createElement("span");
      hint.className = "hint";
      hint.textContent = t("dev.gps.presets");
      presetsBar.appendChild(hint);
      for (const city of GPS_CITY_PRESETS) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "small ghost";
        chip.textContent = t(city.labelKey);
        chip.addEventListener("click", () => {
          const latEl = $("f-gps-lat");
          const lonEl = $("f-gps-lon");
          if (latEl) latEl.value = city.lat;
          if (lonEl) lonEl.value = city.lon;
          toast(t("toast.gpsFilled", { city: t(city.labelKey), lat: city.lat, lon: city.lon }), "ok");
        });
        presetsBar.appendChild(chip);
      }
      card.appendChild(presetsBar);
    }

    if (visibleFields.length) {
      const grid = document.createElement("div");
      grid.className = `device-fields${visibleFields.length <= 2 ? " compact" : ""}`;
      for (const field of visibleFields) {
        const wrap = document.createElement("label");
        wrap.className = `field-item${field.kind === "bool" ? " bool-field" : ""}`;
        const span = document.createElement("span");
        span.textContent = field.label;
        let control;
        if (field.kind === "select") {
          control = document.createElement("select");
          for (const value of field.options) {
            const option = document.createElement("option");
            option.value = value;
            option.textContent = value;
            control.appendChild(option);
          }
          control.value = field.default;
        } else if (field.kind === "bool") {
          control = document.createElement("input");
          control.type = "checkbox";
          control.checked = !!field.default;
        } else {
          control = document.createElement("input");
          control.type = field.kind === "number" ? "number" : "text";
          control.value = field.default;
          if (field.kind === "number") {
            control.min = field.min;
            control.max = field.max;
            control.step = field.integer ? 1 : "any";
          } else {
            control.maxLength = 200;
          }
        }
        control.id = `f-${device.id}-${field.name}`;
        control.setAttribute("aria-label", field.label);
        if (field.kind === "bool") wrap.append(control, span);
        else wrap.append(span, control);
        grid.appendChild(wrap);
      }
      card.appendChild(grid);
    }

    const footer = document.createElement("div");
    footer.className = "device-footer";
    if (device.image) {
      const input = document.createElement("input");
      input.type = "text";
      input.id = `image-${device.id}`;
      input.className = "grow";
      input.placeholder = t("dev.imagePath");
      const generate = document.createElement("button");
      generate.className = "small ghost";
      generate.type = "button";
      generate.textContent = t("dev.genImage");
      generate.addEventListener("click", async () => {
        generate.disabled = true;
        try {
          const result = await api("/api/make_image", { size_mib: 1 });
          input.value = result.path;
          toast(t("toast.imageGenerated"), "ok");
        } catch (error) {
          toast(error.message, "bad");
        } finally {
          generate.disabled = false;
        }
      });
      footer.append(input, generate);
    } else {
      const spacer = document.createElement("span");
      spacer.className = "hint grow";
      spacer.textContent = device.id === "gps"
        ? t("dev.gpsVerifyHint")
        : "";
      footer.appendChild(spacer);
    }
    const button = document.createElement("button");
    button.className = "primary";
    button.type = "button";
    button.textContent = t("dev.start");
    button.dataset.device = device.id;
    button.addEventListener("click", () => runDevice(device.id, button));
    footer.appendChild(button);
    card.appendChild(footer);
    list.appendChild(card);
  }
  syncBusyControls();
}

async function runDevice(id, button) {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyStop"), "bad");
    return;
  }
  const spec = state.devices.find((device) => device.id === id);
  const body = { port: requirePort(), device: id, log: true };
  for (const field of (spec && spec.fields) || []) {
    const control = $(`f-${id}-${field.name}`);
    if (!control) continue;
    body[field.name] = field.kind === "bool" ? control.checked : control.value;
  }
  const image = $(`image-${id}`);
  if (image) body.image = image.value;
  if (button) button.disabled = true;
  try {
    renderState(await api("/api/run", body));
    toast(t("toast.deviceStarted", { name: spec ? spec.title : id }), "ok");
  } catch (error) {
    toast(error.message, "bad");
  } finally {
    syncBusyControls();
  }
}

function requirePort() {
  const port = $("portSelect").value;
  if (!port) throw new Error(t("msg.selectControl"));
  return port;
}

function updateDiagCardsFromText(text) {
  if (!text) return;
  const fw = text.match(/(?:firmware|fw)\s*[:=]\s*([^\s,\r\n]+)/i);
  const pcb = text.match(/(?:pcb|board)\s*[:=]\s*([^\s,\r\n]+)/i);
  const serial = text.match(/FD21C-[0-9A-Fa-f]{24}/);
  const uid = text.match(/\b([0-9A-Fa-f]{24})\b/);
  if (fw && $("cardFirmware")) $("cardFirmware").textContent = fw[1];
  if (pcb && $("cardBoard")) $("cardBoard").textContent = pcb[1];
  if (serial && $("cardSerial")) {
    $("cardSerial").textContent = serial[0].toUpperCase();
    if ($("cardUid") && $("cardUid").textContent === "—") {
      $("cardUid").textContent = serial[0].split("-")[1].toUpperCase();
    }
  }
  if (uid && $("cardUid")) $("cardUid").textContent = uid[1].toUpperCase();
}

async function runDiag(command, extra) {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyDiag"), "bad");
    return;
  }
  const meta = $("diagMeta");
  const out = $("diagOut");
  meta.textContent = t("diag.running", { command });
  out.textContent = "";
  try {
    const result = await api("/api/diag", Object.assign({ port: requirePort(), command }, extra || {}));
    meta.textContent = t("diag.resultMeta", { command: result.command, port: result.port, rc: result.returncode });
    const text = (result.stdout || "") + (result.stderr ? "\n[stderr]\n" + result.stderr : "");
    out.textContent = text;
    updateDiagCardsFromText(text);
    return result;
  } catch (error) {
    meta.textContent = t("diag.failed", { command });
    out.textContent = error.message;
    throw error;
  }
}

async function runVerifyBoard() {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyVerify"), "bad");
    return;
  }
  state.verifyBusy = true;
  syncBusyControls();
  const meta = $("diagMeta");
  const out = $("diagOut");
  meta.textContent = t("diag.verifyRunning");
  out.textContent = t("diag.verifyWait");
  try {
    const res = await api("/api/verify_board", { port: requirePort() });
    state.lastVerifyReport = res;
    meta.textContent = res.ok
      ? t("diag.verifyMetaPass", { path: res.report_path || "" })
      : t("diag.verifyMetaFail", { path: res.report_path || "" });
    out.textContent = res.markdown || res.stdout || res.stderr || t("common.noOutput");
    updateDiagCardsFromText(out.textContent);
    if (res.markdown && $("diagDownloadReport")) {
      $("diagDownloadReport").classList.remove("hidden");
    }
    toast(res.ok ? t("toast.verifyOk") : t("toast.verifyFail"), res.ok ? "ok" : "bad");
  } catch (error) {
    meta.textContent = t("diag.verifyFailed");
    out.textContent = error.message;
    toast(error.message, "bad");
  } finally {
    state.verifyBusy = false;
    syncBusyControls();
  }
}

function setFuzzStep(step) {
  const clamped = Math.max(1, Math.min(4, step));
  document.querySelectorAll("#fuzzStepper li").forEach((item) => {
    const value = Number(item.dataset.step);
    const isActive = value === clamped;
    item.classList.toggle("active", isActive);
    item.classList.toggle("done", value < clamped);
    // Roving tabindex: only the active step is in the tab order; others are reachable by arrow keys.
    item.tabIndex = isActive ? 0 : -1;
    if (isActive) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
  if ($("fuzzStepBadge")) $("fuzzStepBadge").textContent = t("fuzz.stepBadgeN", { n: clamped });
}

function updateProjectHealth(project) {
  state.project = project || null;
  updateReportContext();
  const strip = $("projectHealth");
  const title = $("baselineTitle");
  const detail = $("baselineDetail");
  if (!project) {
    strip.innerHTML = `<span class="status-dot neutral"></span><span>${t("fuzz.projectHealth")}</span>`;
    title.textContent = t("fuzz.baseline.title");
    detail.textContent = t("fuzz.baseline.detail");
    setFuzzStep(1);
    return;
  }
  const ready = !!project.initialized;
  const customTag = project.has_custom_stages ? t("fuzz.customStageTag") : "";
  strip.innerHTML = `<span class="status-dot ${ready ? "ok" : "warn"}"></span><span>${escapeHtml(project.name)} · ${escapeHtml(project.base)} · ${ready ? t("fuzz.baselineReady") : t("fuzz.notInitialized")}${customTag}</span>`;
  title.textContent = ready ? (project.has_custom_stages ? t("fuzz.baselineReadyCustom") : t("fuzz.baselineReady")) : t("fuzz.baseline.title");
  detail.textContent = ready ? t("fuzz.baselineReadyDetail") : t("fuzz.baseline.detail");
  setFuzzStep(ready ? 3 : 2);
}

async function loadProjects() {
  const data = await api("/api/fuzz/projects");
  const select = $("projectSelect");
  select.innerHTML = "";
  for (const project of data.projects) {
    const option = document.createElement("option");
    option.value = project.id;
    option.textContent = `${project.name} · ${project.base} · ${t("fuzz.runsCount", { n: project.runs || 0 })}${project.initialized ? "" : t("fuzz.notInitSuffix")}`;
    select.appendChild(option);
  }
  if (!state.currentProject || !data.projects.some((project) => project.id === state.currentProject)) {
    state.currentProject = data.projects.length ? data.projects[0].id : null;
  }
  select.value = state.currentProject || "";
  const current = data.projects.find((project) => project.id === state.currentProject) || null;
  if (current) {
    $("fuzzBase").value = current.base;
    $("graphBase").value = current.base;
    $("fuzzModel").value = current.mode || "stage";
    document.querySelectorAll(".preset").forEach((button) => button.classList.toggle("active", button.dataset.preset === current.base));
  }
  updateProjectHealth(current);
}

async function loadProjectStages() {
  if (!state.currentProject) {
    state.stageList = [];
    state.stageSource = "empty";
    renderStageEditor();
    return;
  }
  const data = await api(`/api/fuzz/projects/stages?project=${encodeURIComponent(state.currentProject)}`);
  state.stageList = data.stages || [];
  state.stageSource = data.source || "empty";
  state.stageAvailable = data.available_stages || [];
  renderStageEditor();
}

function renderStageEditor() {
  const badge = $("stageSourceBadge");
  const hint = $("stageCountHint");
  const tbody = $("stageTableBody");
  const jsonArea = $("stageJsonArea");
  const wrap = $("stageTableWrap");
  if (!badge || !tbody) return;
  const srcMap = { custom: "fuzz.stageSrc.custom", baseline: "fuzz.stageSrc.baseline", empty: "fuzz.stageSrc.empty" };
  const sourceLabel = srcMap[state.stageSource] ? t(srcMap[state.stageSource]) : state.stageSource;
  badge.textContent = t("fuzz.stageSource", { src: sourceLabel });
  const enabledCount = state.stageList.filter((s) => s.enabled !== false && s.fuzzable !== false).length;
  hint.textContent = t("fuzz.stageCount", { total: state.stageList.length, enabled: enabledCount });

  if (state.stageJsonMode) {
    wrap.classList.add("hidden");
    jsonArea.classList.remove("hidden");
    jsonArea.value = JSON.stringify(state.stageList.map((s) => ({
      stage: s.stage, occ: s.occ, enabled: s.enabled !== false,
      ...(s.fields && s.fields.length ? { fields: s.fields } : {}),
    })), null, 2);
    return;
  }
  wrap.classList.remove("hidden");
  jsonArea.classList.add("hidden");
  tbody.innerHTML = "";
  if (!state.stageList.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="hint">${t("fuzz.stageEmpty")}</td></tr>`;
    return;
  }
  state.stageList.forEach((item, idx) => {
    const tr = document.createElement("tr");
    const tdEn = document.createElement("td");
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = item.enabled !== false;
    chk.addEventListener("change", () => { item.enabled = chk.checked; });
    tdEn.appendChild(chk);

    const tdIdx = document.createElement("td");
    tdIdx.textContent = String(idx + 1);

    const tdName = document.createElement("td");
    const nameInput = document.createElement("input");
    nameInput.type = "text";
    nameInput.value = item.stage;
    nameInput.setAttribute("list", "stageNameOptions");
    nameInput.addEventListener("input", () => { item.stage = nameInput.value.trim(); });
    tdName.appendChild(nameInput);

    const tdOcc = document.createElement("td");
    const occInput = document.createElement("input");
    occInput.type = "number";
    occInput.min = "1";
    occInput.max = "999";
    occInput.style.width = "64px";
    occInput.value = String(item.occ || 1);
    occInput.addEventListener("change", () => { item.occ = Math.max(1, Number(occInput.value) || 1); });
    tdOcc.appendChild(occInput);

    const tdFields = document.createElement("td");
    const fldInput = document.createElement("input");
    fldInput.type = "text";
    fldInput.placeholder = t("fuzz.stageFieldsPlaceholder");
    fldInput.value = Array.isArray(item.fields) ? item.fields.join(",") : "";
    fldInput.addEventListener("input", () => {
      item.fields = fldInput.value.split(",").map((v) => v.trim()).filter(Boolean);
    });
    tdFields.appendChild(fldInput);

    const tdStat = document.createElement("td");
    tdStat.innerHTML = item.fuzzable === false
      ? `<span class="tag">${t("fuzz.stageCtrl")}</span>`
      : `<span class="badge ok">${t("fuzz.stageMutable")}</span>`;

    const tdOps = document.createElement("td");
    tdOps.className = "row";
    const up = document.createElement("button");
    up.type = "button"; up.className = "small ghost"; up.textContent = "↑"; up.disabled = idx === 0;
    up.addEventListener("click", () => {
      [state.stageList[idx - 1], state.stageList[idx]] = [state.stageList[idx], state.stageList[idx - 1]];
      renderStageEditor();
    });
    const down = document.createElement("button");
    down.type = "button"; down.className = "small ghost"; down.textContent = "↓"; down.disabled = idx === state.stageList.length - 1;
    down.addEventListener("click", () => {
      [state.stageList[idx + 1], state.stageList[idx]] = [state.stageList[idx], state.stageList[idx + 1]];
      renderStageEditor();
    });
    const del = document.createElement("button");
    del.type = "button"; del.className = "small ghost"; del.textContent = "×";
    del.addEventListener("click", () => {
      state.stageList.splice(idx, 1);
      renderStageEditor();
    });
    tdOps.append(up, down, del);
    tr.append(tdEn, tdIdx, tdName, tdOcc, tdFields, tdStat, tdOps);
    tbody.appendChild(tr);
  });
}

async function saveProjectStages() {
  if (!state.currentProject) throw new Error(t("msg.selectProject"));
  let payload = state.stageList;
  if (state.stageJsonMode) {
    try {
      payload = JSON.parse($("stageJsonArea").value);
    } catch (e) {
      throw new Error(t("msg.jsonError", { msg: e.message }));
    }
  }
  const saved = await api("/api/fuzz/projects/stages", { project: state.currentProject, stages: payload });
  state.stageList = saved.stages || [];
  state.stageSource = saved.source || "custom";
  renderStageEditor();
  await loadProjects();
  toast(t("toast.stageSaved"), "ok");
}

async function resetProjectStages() {
  if (!state.currentProject) throw new Error(t("msg.selectProject"));
  const res = await api("/api/fuzz/projects/stages", { project: state.currentProject, reset: true });
  state.stageList = res.stages || [];
  state.stageSource = res.source || "baseline";
  renderStageEditor();
  await loadProjects();
  toast(t("toast.stageReset"), "ok");
}

function applyTier(tier) {
  const tiers = {
    smoke: { cases: 30, probe: 1, countCap: 2 },
    standard: { cases: 120, probe: 1, countCap: 2 },
    deep: { cases: 400, probe: 2, countCap: 3 },
  };
  const cfg = tiers[tier];
  if (!cfg) return;
  state.fuzzTier = tier;
  $("fuzzCases").value = cfg.cases;
  $("fuzzProbe").value = cfg.probe;
  $("fuzzCountCap").value = cfg.countCap;
  document.querySelectorAll(".tier").forEach((btn) => btn.classList.toggle("active", btn.dataset.tier === tier));
}

async function initializeBaseline() {
  if (state.baselineBusy || state.running || state.verifyBusy) return;
  if (!state.currentProject) throw new Error(t("msg.selectOrCreateProject"));
  state.baselineBusy = true;
  syncBusyControls();
  $("baselineTitle").textContent = t("fuzz.baselineRecording");
  $("baselineDetail").textContent = t("fuzz.baselineRecordingDetail");
  setFuzzStep(2);
  try {
    await api("/api/fuzz/projects/init", { project: state.currentProject, port: requirePort() });
    toast(t("toast.baselineStarted"), "ok");
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      await loadProjects();
      if (state.project && state.project.initialized) {
        toast(t("toast.baselineDone"), "ok");
        await loadProjectStages().catch(() => {});
        setFuzzStep(3);
        return;
      }
    }
    toast(t("toast.baselineTimeout"), "bad");
    $("baselineTitle").textContent = t("fuzz.baselineFailed");
    $("baselineDetail").textContent = t("fuzz.baselineFailedDetail");
  } finally {
    state.baselineBusy = false;
    syncBusyControls();
  }
}

async function applyPreset(name) {
  const presets = {
    hid: { base: "hid", mode: "stage" },
    msc: { base: "msc", mode: "stage" },
    cdc: { base: "cdc", mode: "stage" },
    vendor: { base: "vendor", mode: "stage" },
    uas: { base: "uas", mode: "model" },
    fs: { base: "fs", mode: "model" },
  };
  const preset = presets[name];
  if (!preset) return;
  $("fuzzBase").value = preset.base;
  $("graphBase").value = preset.base;
  $("fuzzModel").value = preset.mode;
  $("fsOptions")?.classList.toggle("hidden", name !== "fs");
  document.querySelectorAll(".preset").forEach((button) => button.classList.toggle("active", button.dataset.preset === name));
  try {
    const data = await api("/api/fuzz/projects");
    const match = (data.projects || []).find((project) => project.base === preset.base);
    if (match) {
      state.currentProject = match.id;
      state.currentRun = null;
      await loadProjects();
      await loadRuns();
      loadFuzz();
      loadGraph().catch(() => {});
      loadCrashes().catch(() => {});
      if ($("stageEditorPanel") && !$("stageEditorPanel").classList.contains("hidden")) {
        loadProjectStages().catch(() => {});
      }
      setFuzzStep(match.initialized ? 3 : 2);
    } else {
      state.currentProject = null;
      state.currentRun = null;
      $("projectSelect").value = "";
      updateProjectHealth(null);
      $("projectForm").classList.remove("hidden");
      $("projectBase").value = preset.base;
      $("projectMode").value = preset.mode;
      $("projectName").value = `${preset.base}-${new Date().toISOString().slice(0, 10)}`;
      $("projectName").focus();
      setFuzzStep(1);
      toast(t("toast.noPresetProject", { base: preset.base }), "ok");
    }
  } catch (error) {
    toast(error.message, "bad");
  }
}

async function runFuzz() {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyStop"), "bad");
    return;
  }
  const button = $("runFuzz");
  button.disabled = true;
  button.textContent = t("fuzz.starting");
  setFuzzStep(4);
  try {
    if (!state.currentProject) throw new Error(t("msg.createFuzzProject"));
    const body = {
      port: requirePort(),
      cases: Number($("fuzzCases").value),
      timeout: Number($("fuzzTimeout").value),
      model: $("fuzzModel").value,
      base: $("fuzzBase").value,
      project: state.currentProject,
      seed: Number($("fuzzSeed").value),
      count_cap: Number($("fuzzCountCap").value),
      probe_every: Number($("fuzzProbe").value),
    };
    if (body.base === "fs") {
      const layers = [];
      for (const [id, layer] of [["fsLayerMbr", "mbr"], ["fsLayerBpb", "bpb"], ["fsLayerFat", "fat"],
                                 ["fsLayerDir", "dir"], ["fsLayerLfn", "lfn"], ["fsLayerChain", "chain"],
                                 ["fsLayerContent", "content"]]) {
        if ($(id)?.checked) layers.push(layer);
      }
      body.fs = {
        type: $("fsType")?.value || "fat16",
        layout: $("fsLayout")?.value || "auto",
        size_mib: Number($("fsSizeMib")?.value) || 16,
        layers,
      };
    }
    $("graphBase").value = body.base;
    const started = await api("/api/fuzz", body);
    state.currentRun = started.run_id || null;
    state.activeRunId = state.currentRun;
    state.fuzzResults = [];
    state.graphData = null;
    state.graphNodeFilter = null;
    state.activeGraphNode = null;
    state.activeGraphLabel = t("fuzz.graphPrecheck");
    renderState(started);
    updateReportContext();
    setFuzzSetupCollapsed(true);
    $("fuzzTable").innerHTML = "";
    $("crashList").innerHTML = "";
    $("reportView").classList.add("hidden");
    $("caseDetail").classList.add("hidden");
    $("fuzzLive").textContent = t("fuzz.livePrecheck");
    $("fuzzLive").className = "badge warn";
    $("fuzzProgressBar").style.width = "3%";
    $("fuzzStatus").textContent = t("fuzz.statusStarted");
    await loadRuns();
    await loadGraph().catch(() => {});
    toast(t("toast.fuzzStarted"), "ok");
  } catch (error) {
    toast(error.message, "bad");
    setFuzzStep(3);
  } finally {
    button.textContent = t("fuzz.runBtn");
    syncBusyControls();
  }
}

function rowMatchesFilter(row) {
  if (state.fuzzFilter === "anomaly") {
    const errCount = (row.errors || 0) + (row.failures || 0);
    if (!(row.host_alive === false || row.returncode !== 0 || row.wedge || errCount > 0)) return false;
  } else if (state.fuzzFilter === "rejected") {
    if (row.configured === true) return false;
  } else if (state.fuzzFilter === "configured") {
    if (row.configured !== true) return false;
  }
  if (state.graphNodeFilter) {
    const treeIds = collectTreeIds(state.graphData?.tree);
    const parentId = resolveGraphNode({ target: row.target, name: row.mutation }, treeIds);
    const fldId = resolveGraphFieldNode({ target: row.target, field: row.field, name: row.mutation }, parentId);
    if (state.graphNodeFilter.startsWith("fld:")) {
      if (fldId !== state.graphNodeFilter) return false;
    } else if (parentId !== state.graphNodeFilter) {
      return false;
    }
  }
  return true;
}

function createFuzzTr(row) {
  const tr = document.createElement("tr");
  tr.className = "clickable";
  tr.dataset.case = row.case;
  const rawCells = [
    row.case, row.mutation, row.configured, row.setups, row.set_configuration,
    row.resets, row.stalls, (row.errors || 0) + (row.failures || 0),
    row.config_latency_ms === null ? "—" : row.config_latency_ms, row.returncode,
    row.host_alive === null || row.host_alive === undefined ? "—" : row.host_alive,
  ];
  rawCells.forEach((raw, index) => {
    const td = document.createElement("td");
    td.textContent = raw === null || raw === undefined ? "—" : String(raw);
    if (index >= 3 && index <= 9) td.className = "num";
    const color = fuzzCellColor(index, raw);
    if (color) td.style.color = color;
    tr.appendChild(td);
  });
  tr.title = t("fuzz.rowTitle");
  tr.addEventListener("click", () => showCase(row.case));
  return tr;
}

function renderFilteredFuzzTable() {
  const tbody = $("fuzzTable");
  tbody.innerHTML = "";
  const matched = state.fuzzResults.filter(rowMatchesFilter);
  for (const row of matched) tbody.appendChild(createFuzzTr(row));
  const nodePill = $("graphNodeFilter");
  if (nodePill) {
    if (state.graphNodeFilter) {
      nodePill.classList.remove("hidden");
      nodePill.textContent = t("fuzz.nodeFilter", { node: state.graphNodeFilter.replace(/^dyn:/, "") });
    } else {
      nodePill.classList.add("hidden");
    }
  }
  $("fuzzStatus").textContent = matched.length === state.fuzzResults.length
    ? t("fuzz.statusAll", { n: state.fuzzResults.length })
    : t("fuzz.statusFiltered", { m: matched.length, n: state.fuzzResults.length });
}

function addFuzzRow(row) {
  const idx = state.fuzzResults.findIndex((item) => String(item.case) === String(row.case));
  if (idx >= 0) state.fuzzResults[idx] = row;
  else state.fuzzResults.push(row);
  renderFilteredFuzzTable();
}

function renderFuzz(results) {
  state.fuzzResults = Array.isArray(results) ? results.slice() : [];
  renderFilteredFuzzTable();
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("toast.copied"), "ok");
  } catch {
    toast(t("toast.copyFailed"), "bad");
  }
}

async function showCase(index) {
  const detail = $("caseDetail");
  detail.classList.remove("hidden");
  detail.textContent = t("fuzz.caseLoading");
  try {
    const run = state.currentRun ? `?run=${encodeURIComponent(state.currentRun)}` : "";
    const [packets, stderr, trace] = await Promise.all([
      api(`/api/fuzz/case/${index}/packets${run}`),
      api(`/api/fuzz/case/${index}/stderr${run}`).catch(() => ({ text: "" })),
      api(`/api/fuzz/case/${index}/trace${run}`).catch(() => ({ text: "" })),
    ]);
    const lines = (packets.packets || []).map((packet) =>
      `SETUP ${packet.setup}  ->  ${packet.response ? `ep${packet.endpoint} ${packet.response}` : "(no data)"}`);
    const packetText = `${t("fuzz.casePacketsHeader", { i: index })}\n${lines.join("\n") || t("fuzz.casePacketsEmpty")}\n\n== stderr ==\n${stderr.text || t("fuzz.caseStderrEmpty")}`;
    detail.textContent = packetText;
    const actions = document.createElement("div");
    actions.className = "case-actions";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "small ghost";
    copy.textContent = t("fuzz.copyPackets");
    copy.addEventListener("click", () => copyText(packetText));
    const download = document.createElement("button");
    download.type = "button";
    download.className = "small ghost";
    download.textContent = t("fuzz.downloadTrace");
    download.addEventListener("click", () => {
      const url = URL.createObjectURL(new Blob([trace.text || ""], { type: "application/jsonl" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `case-${String(index).padStart(2, "0")}.jsonl`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    const replayBtn = document.createElement("button");
    replayBtn.type = "button";
    replayBtn.className = "small";
    replayBtn.textContent = t("fuzz.replayCase");
    replayBtn.addEventListener("click", () => replayCase(index));
    actions.append(copy, download, replayBtn);
    detail.appendChild(actions);
    detail.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    detail.textContent = error.message;
  }
}

function renderHostScan(items) {
  const box = $("hostScanResult");
  if (!box) return;
  if (!items || !items.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = items.map((item) => {
    const cls = item.driver_active ? "active" : (item.supported ? "enum" : "none");
    const tag = item.driver_active ? t("fuzz.scan.active") : (item.supported ? t("fuzz.scan.enum") : t("fuzz.scan.none"));
    const clickable = ["hid", "msc", "cdc", "vendor"].includes(item.id);
    return clickable
      ? `<button type="button" class="scan-chip ${cls}" data-scan-target="${escapeHtml(item.id)}" title="${escapeHtml(t("fuzz.scanSetTarget"))}">${escapeHtml(item.label)} · ${tag}</button>`
      : `<span class="scan-chip ${cls}">${escapeHtml(item.label)} · ${tag}</span>`;
  }).join("");
}

async function runHostScan() {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyScan"), "bad");
    return;
  }
  const box = $("hostScanResult");
  if (box) {
    box.classList.remove("hidden");
    box.innerHTML = `<span class="hint">${t("fuzz.scanProbing")}</span>`;
  }
  try {
    const started = await api("/api/fuzz/scan", { port: requirePort() });
    renderState(started);
    toast(t("toast.scanStarted"), "ok");
  } catch (error) {
    toast(error.message, "bad");
  }
}

async function resumeFuzz() {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyResume"), "bad");
    return;
  }
  if (!state.currentRun) {
    toast(t("toast.resumeSelect"), "bad");
    return;
  }
  try {
    const started = await api("/api/fuzz/resume", { port: requirePort(), run: state.currentRun });
    renderState(started);
    setFuzzSetupCollapsed(true);
    toast(t("toast.resumeFrom", { run: state.currentRun }), "ok");
  } catch (error) {
    toast(error.message, "bad");
  }
}

async function replayCase(caseIdx) {
  if (state.running || state.baselineBusy || state.verifyBusy) {
    toast(t("toast.busyReplay"), "bad");
    return;
  }
  try {
    const started = await api("/api/fuzz/replay", {
      port: requirePort(),
      run: state.currentRun,
      case: Number(caseIdx),
    });
    renderState(started);
    toast(t("toast.replayStarted", { case: caseIdx }), "ok");
  } catch (error) {
    toast(error.message, "bad");
  }
}

function syncRunActionButtons() {
  const hasRun = Boolean(state.currentRun && state.currentRun !== "legacy");
  const busy = state.running || state.baselineBusy || state.verifyBusy;
  if ($("deleteRun")) $("deleteRun").disabled = !hasRun || busy;
  if ($("resumeFuzz")) $("resumeFuzz").disabled = !hasRun || busy;
}

async function loadRuns() {
  const data = await api(`/api/fuzz/runs${state.currentProject ? "?project=" + encodeURIComponent(state.currentProject) : ""}`);
  const select = $("runSelect");
  select.innerHTML = `<option value="">${t("fuzz.runNewOption")}</option>`;
  for (const run of data.runs || []) {
    const option = document.createElement("option");
    option.value = run.id;
    option.textContent = `${run.id} · ${run.mode || "legacy"}/${run.base || "-"} · crash ${run.crashes || 0}`;
    select.appendChild(option);
  }
  if (state.currentRun && !(data.runs || []).some((run) => run.id === state.currentRun)) {
    state.currentRun = null;
  }
  select.value = state.currentRun || "";
  // Reports has its own run selector so it no longer depends on the Fuzz view.
  const rsel = $("reportRunSelect");
  if (rsel) {
    rsel.innerHTML = `<option value="">${t("rep.runNone")}</option>`;
    for (const run of data.runs || []) {
      const o = document.createElement("option");
      o.value = run.id;
      o.textContent = `${run.id} · ${run.mode || "legacy"}/${run.base || "-"} · crash ${run.crashes || 0}`;
      rsel.appendChild(o);
    }
    rsel.value = state.currentRun || "";
  }
  syncRunActionButtons();
  updateReportContext();
  updateOverviewRun(data.runs || []);
}

function runQuery() {
  return state.currentRun ? `?run=${encodeURIComponent(state.currentRun)}` : "";
}

function syncFuzzHistoricalBanner(results) {
  if (state.running && state.activeRunId && state.activeRunId === state.currentRun) return;
  const n = (results || []).length;
  if (!state.currentRun || !n) {
    $("fuzzLive").textContent = t("fuzz.liveReady");
    $("fuzzLive").className = "badge";
    $("fuzzProgressBar").style.width = "0%";
    state.activeGraphNode = null;
    state.activeGraphLabel = t("top.job.idle");
    return;
  }
  const hasDead = results.some((r) => r.host_alive === false && r.wedge !== "host-suspended");
  const hasSusp = results.some((r) => r.wedge === "host-suspended");
  $("fuzzLive").textContent = hasDead
    ? t("fuzz.liveHistoryAnomaly", { n })
    : (hasSusp ? t("fuzz.liveHistorySusp", { n }) : t("fuzz.liveHistory", { n }));
  $("fuzzLive").className = `badge ${hasDead ? "bad" : (hasSusp ? "warn" : "")}`.trim();
  $("fuzzProgressBar").style.width = "100%";
  state.activeGraphNode = null;
  state.activeGraphLabel = t("fuzz.graphHistory");
}

async function loadFuzz() {
  if (!state.currentRun) {
    renderFuzz([]);
    syncFuzzHistoricalBanner([]);
    return;
  }
  try {
    const data = await api(`/api/fuzz/results${runQuery()}`);
    const rows = data.results || [];
    renderFuzz(rows);
    syncFuzzHistoricalBanner(rows);
  } catch (error) {
    $("fuzzStatus").textContent = error.message;
  }
}

async function loadCrashes() {
  if (state.currentProject && !state.currentRun) {
    renderCrashes([], false);
    return;
  }
  renderCrashes((await api(`/api/fuzz/crashes${runQuery()}`)).crashes || [], false);
}

function renderKittyReport(data) {
  state.lastReportData = data || null;
  const verdictEl = $("reportVerdict");
  const kpisEl = $("reportKpis");
  const covWrap = $("reportCovWrap");
  const covBody = $("reportCovBody");
  const renderedEl = $("reportRendered");
  const rawEl = $("reportView");
  const dlMd = $("downloadReportMd");
  const dlJson = $("downloadReportJson");
  const dlDoc = $("exportReportDoc");
  const dlPdf = $("exportReportPdf");

  if (!data) {
    verdictEl?.classList.add("hidden");
    kpisEl?.classList.add("hidden");
    covWrap?.classList.add("hidden");
    renderedEl?.classList.add("hidden");
    rawEl?.classList.add("hidden");
    if (dlMd) dlMd.disabled = true;
    if (dlJson) dlJson.disabled = true;
    if (dlDoc) dlDoc.disabled = true;
    if (dlPdf) dlPdf.disabled = true;
    return;
  }
  if (dlMd) dlMd.disabled = !data.markdown;
  if (dlJson) dlJson.disabled = !data.structured;
  if (dlDoc) dlDoc.disabled = !data.markdown;
  if (dlPdf) dlPdf.disabled = !data.markdown;

  const st = data.structured;
  if (st && verdictEl && kpisEl) {
    const cls = st.verdict === "FAIL" ? "fail" : (st.verdict === "PASS" ? "pass" : "empty");
    // Derive the label from the neutral verdict + stats via i18n, so it follows the
    // UI language regardless of which language report.json was last generated in.
    const s0 = st.stats || {};
    const label = st.verdict === "FAIL"
      ? t("rep.verdictLabel.fail", { n: s0.crashes ?? 0 })
      : (st.verdict === "EMPTY" ? t("rep.verdictLabel.empty") : t("rep.verdictLabel.pass", { n: s0.total_cases ?? 0 }));
    verdictEl.className = `report-verdict ${cls}`;
    verdictEl.innerHTML = `<span>${escapeHtml(st.verdict)} · ${escapeHtml(label)}</span><span class="tag">${escapeHtml(st.mode || "-")} / ${escapeHtml(st.base || "-")}</span>`;
    verdictEl.classList.remove("hidden");

    const s = st.stats || {};
    $("repKpiTotal").textContent = t("rep.kpiTotalVal", { n: s.total_cases ?? 0, pct: s.pass_rate_pct ?? 0 });
    $("repKpiCov").textContent = t("rep.kpiCovVal", { t: s.targets_covered ?? 0, f: s.fields_covered ?? 0 });
    $("repKpiCrash").textContent = t("rep.kpiCrashVal", { c: s.crashes ?? 0, w: s.wedged ?? 0 });
    $("repKpiLat").textContent = s.latency_avg_ms != null
      ? `${s.latency_min_ms} / ${s.latency_avg_ms} / ${s.latency_max_ms} ms`
      : "—";
    kpisEl.classList.remove("hidden");

    if (covWrap && covBody) {
      const rows = st.coverage_by_target || [];
      covBody.innerHTML = rows.map((r) => {
        const flds = (r.fields || []).slice(0, 8).join(", ") + ((r.fields || []).length > 8 ? " …" : "");
        return `<tr><td><code>${escapeHtml(r.target)}</code></td><td class="num">${r.total}</td><td class="num">${r.field_count}</td><td class="num" style="color:var(--ok)">${r.configured}</td><td class="num" style="color:var(--warn)">${r.rejected}</td><td class="num" style="color:${r.crashes ? "var(--bad)" : "inherit"}">${r.crashes}</td><td>${escapeHtml(flds || "-")}</td></tr>`;
      }).join("");
      covWrap.classList.toggle("hidden", !rows.length);
    }
  }
  if (rawEl) rawEl.textContent = data.markdown || "";
  if (renderedEl) renderedEl.innerHTML = renderMarkdownSafe(data.markdown || "");
  if (state.reportRawMode) {
    rawEl?.classList.remove("hidden");
    renderedEl?.classList.add("hidden");
  } else {
    renderedEl?.classList.remove("hidden");
    rawEl?.classList.add("hidden");
  }
}

// Build a self-contained HTML document (embedded CSS) from the current,
// already-localized report body. Reused for Word (.doc) and PDF (print),
// so both exports follow the UI language with no extra dependency.
function buildReportExportHtml(forWord) {
  const st = state.lastReportData?.structured;
  const body = $("reportRendered")?.innerHTML
    || renderMarkdownSafe(state.lastReportData?.markdown || "");
  const run = (st && st.run) || state.currentRun || "fd21c-fuzz";
  const title = `FD21C USB Fuzz Report · ${run}`;
  const css = [
    "body{font-family:'Segoe UI',system-ui,'Microsoft YaHei',sans-serif;color:#1a1a1a;line-height:1.5;margin:32px;}",
    "h1{font-size:22px;border-bottom:2px solid #333;padding-bottom:6px;}",
    "h2{font-size:17px;margin-top:22px;border-bottom:1px solid #ccc;padding-bottom:4px;}",
    "h3{font-size:14px;margin-top:16px;}",
    "table{border-collapse:collapse;width:100%;table-layout:fixed;margin:10px 0;font-size:12px;}",
    "th,td{border:1px solid #999;padding:5px 8px;text-align:left;vertical-align:top;word-break:break-all;overflow-wrap:anywhere;}",
    "th{background:#f0f0f0;}",
    "code{font-family:Consolas,'Courier New',monospace;}",
    "pre{font-family:Consolas,'Courier New',monospace;font-size:11px;background:#f5f5f5;border:1px solid #ddd;padding:8px;white-space:pre-wrap;word-break:break-all;}",
    "blockquote{margin:10px 0;padding:6px 12px;border-left:4px solid #666;background:#f7f7f7;}",
    "@media print{body{margin:12mm;}}",
  ].join("");
  const wordHead = forWord
    ? "<!--[if gte mso 9]><xml><w:WordDocument><w:View>Print</w:View><w:Zoom>100</w:Zoom></w:WordDocument></xml><![endif]-->"
    : "";
  return `<!DOCTYPE html><html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word" xmlns="http://www.w3.org/TR/REC-html40"><head><meta charset="utf-8"><title>${escapeHtml(title)}</title>${wordHead}<style>${css}</style></head><body>${body}</body></html>`;
}

async function loadReport(force = false) {
  if (!state.currentRun) {
    renderKittyReport(null);
    return;
  }
  try {
    const data = force
      ? await api("/api/fuzz/report", { run: state.currentRun })
      : await api(`/api/fuzz/report${runQuery()}`);
    renderKittyReport(data);
    if (force) toast(t("msg.reportGenerated", { path: data.path }), "ok");
  } catch (error) {
    renderKittyReport(null);
    if (force) toast(error.message, "bad");
  }
}

function renderState(snapshot) {
  const wasRunningFuzz = state.running && state.activeRunId;
  state.running = !!snapshot.running;
  const job = snapshot.job;
  state.activeRunId = (snapshot.running && job && job.kind === "fuzz") ? (job.run_id || null) : null;
  $("stopJob").disabled = !snapshot.running;
  syncBusyControls();
  document.querySelectorAll("#deviceList .device[data-card-device]").forEach((card) => {
    card.classList.toggle("is-running", Boolean(snapshot.running && job && job.device === card.dataset.cardDevice));
  });
  if (!job) {
    setJobBadge(t("top.job.idle"));
    $("jobState").textContent = t("dev.jobState.empty");
    updateOverviewJob(null, false);
    return;
  }
  const label = job.kind === "fuzz" ? "Fuzz" : (job.device || t("job.emulation"));
  if (snapshot.running) {
    setJobBadge(t("job.runningAt", { label, port: job.port }), "ok");
  } else {
    const ok = job.returncode === 0;
    setJobBadge(t("job.endedRc", { label, rc: job.returncode }), ok ? "" : "bad");
    if (job.kind === "fuzz" && wasRunningFuzz && (!job.run_id || job.run_id === state.currentRun)) {
      state.activeGraphNode = null;
      state.activeGraphLabel = ok ? t("fuzz.graphDone") : t("fuzz.graphEnded");
      if (ok) {
        $("fuzzProgressBar").style.width = "100%";
        $("fuzzLive").textContent = t("fuzz.liveRoundDone", { n: (job.results || state.fuzzResults || []).length });
        $("fuzzLive").className = "badge ok";
      } else if (!$("fuzzLive").textContent.startsWith(t("fuzz.liveAbortedPrefix"))) {
        $("fuzzLive").textContent = t("fuzz.liveStopped", { rc: job.returncode });
        $("fuzzLive").className = "badge warn";
      }
      setFuzzSetupCollapsed(false);
      if (state.graphData) renderGraph(state.graphData);
    }
  }
  $("jobState").textContent = JSON.stringify(job, null, 2);
  if (job.kind === "fuzz" && job.results && job.run_id && job.run_id === state.currentRun) {
    renderFuzz(job.results);
  }
  updateOverviewJob(job, snapshot.running);
}

function updateOverviewJob(job, running) {
  if (!job) {
    $("overviewJob").textContent = t("top.job.idle");
    $("overviewJobDetail").textContent = t("ov.metric.job.hint");
    return;
  }
  const label = job.kind === "fuzz" ? "Fuzz" : (job.device || t("dev.title"));
  $("overviewJob").textContent = running ? t("ov.jobRunning", { label }) : t("ov.jobEnded", { label });
  $("overviewJobDetail").textContent = `${job.port || "-"} · rc=${job.returncode ?? t("state.running")}`;
}

function updateOverviewRun(runs) {
  state.overviewRuns = runs;
  const run = runs[0];
  $("overviewRun").textContent = run ? run.id : t("ov.metric.run.none");
  $("overviewRunDetail").textContent = run ? `${run.mode || "legacy"}/${run.base || "-"} · crash ${run.crashes || 0}` : t("ov.metric.run.hint");
  const list = $("overviewRunsList");
  list.innerHTML = "";
  if (!runs.length) {
    list.innerHTML = `<div class="empty">${t("ov.recent.empty")}</div>`;
    return;
  }
  for (const item of runs.slice(0, 5)) {
    const node = document.createElement("button");
    node.type = "button";
    node.className = "run-item";
    node.innerHTML = `<span><strong>${escapeHtml(item.id)}</strong><small>${escapeHtml(item.mode || "legacy")}/${escapeHtml(item.base || "-")} · ${item.crashes || 0} crash</small></span><span class="badge ${item.crashes ? "bad" : ""}">${item.crashes ? t("ov.runAnomaly") : t("fuzz.graphDone")}</span>`;
    node.addEventListener("click", () => {
      state.currentProject = item.project || state.currentProject;
      state.currentRun = item.id;
      switchView("fuzz");
    });
    list.appendChild(node);
  }
}

async function loadOverview() {
  const [snapshot, runs, config] = await Promise.all([
    api("/api/state"), api("/api/fuzz/runs"), api("/api/agent/config"),
  ]);
  renderState(snapshot);
  updateOverviewRun(runs.runs || []);
  const configured = !!(config.base_url && config.model);
  $("overviewAgent").textContent = configured ? config.model : t("ov.metric.agent.none");
  $("overviewAgentDetail").textContent = configured ? t("ov.agentConfigured") : t("ov.agentUnconfigured");
}

function streamArrays() {
  return state.tab === "log" ? state.log : state.trace;
}

function streamNode() {
  return state.tab === "log" ? $("logStream") : $("traceStream");
}

function matches(text) {
  return !state.filter || text.toLowerCase().includes(state.filter);
}

function appendLine(kind, text, className) {
  const array = kind === "log" ? state.log : state.trace;
  array.push({ text, className });
  if (array.length > MAX_LINES) array.shift();
  if (state.paused || state.tab !== kind || !matches(text)) return;
  const node = kind === "log" ? $("logStream") : $("traceStream");
  const div = document.createElement("div");
  div.textContent = text;
  if (className) div.className = className;
  node.appendChild(div);
  while (node.childElementCount > MAX_NODES) node.removeChild(node.firstChild);
  node.scrollTop = node.scrollHeight;
  $("streamCount").textContent = t("logs.countN", { n: array.length });
}

function beginLogJob(jobId) {
  if (state.logJob === jobId) return;
  state.logJob = jobId;
  state.log = [];
  $("logStream").innerHTML = "";
}

function beginTraceJob(jobId) {
  if (state.traceJob === jobId) return;
  state.traceJob = jobId;
  state.trace = [];
  $("traceStream").innerHTML = "";
}

function rebuildStream() {
  const node = streamNode();
  node.innerHTML = "";
  const array = streamArrays().filter((entry) => matches(entry.text));
  for (const entry of array.slice(-MAX_NODES)) {
    const div = document.createElement("div");
    div.textContent = entry.text;
    if (entry.className) div.className = entry.className;
    node.appendChild(div);
  }
  node.scrollTop = node.scrollHeight;
  $("streamCount").textContent = t("logs.countN", { n: array.length });
}

function traceClass(event) {
  if (event === "usb.setup") return "setup";
  if (event === "usb.stall") return "stall";
  if (event === "usb.reset" || event === "usb.suspend") return "reset";
  if (event === "usb.error" || event === "session.failure") return "err";
  return "";
}

function formatTrace(record) {
  const parts = [`#${record.seq}`, record.event];
  if (record.endpoint !== null && record.endpoint !== undefined) parts.push(`ep${record.endpoint}`);
  if (record.bmRequestType !== undefined && record.bmRequestType !== null) {
    parts.push(`rt=${record.bmRequestType.toString(16).padStart(2, "0")}`);
    parts.push(`req=${record.bRequest.toString(16).padStart(2, "0")}`);
    parts.push(`v=${record.wValue.toString(16).padStart(4, "0")}`);
    parts.push(`i=${record.wIndex.toString(16).padStart(4, "0")}`);
    parts.push(`l=${record.wLength}`);
  }
  return parts.join(" ");
}

function upsertLiveGraphCase(caseItem) {
  if (!state.graphData) {
    state.graphData = { tree: null, cases: [], crashes: [], run: state.currentRun };
  }
  const cases = state.graphData.cases || (state.graphData.cases = []);
  const idx = cases.findIndex((c) => c.case === caseItem.case);
  if (idx >= 0) cases[idx] = { ...cases[idx], ...caseItem };
  else cases.push(caseItem);
  renderGraph(state.graphData);
}

function connectEvents() {
  // EventSource 无法设置请求头，改用查询参数传语言，供后端按语言返回事件文案。
  const lang = (typeof window !== "undefined" && window.FD21C_I18N) ? window.FD21C_I18N.lang : "zh";
  const source = new EventSource("/api/events?lang=" + encodeURIComponent(lang));
  const badge = $("sseStatus");
  // Do not put data-i18n on the badge: applyStatic() runs at DOMContentLoaded
  // (and on every language switch) and would overwrite the "connected" text
  // set by onopen with the initial "connecting" text. Keep its state here and
  // repaint the localized label when i18n changes language.
  let sseState = "connecting";
  const paintSse = () => {
    badge.textContent = t("top.sse." + sseState);
    badge.className = "badge" + (sseState === "connected" ? " ok" : sseState === "disconnected" ? " bad" : "");
  };
  paintSse();
  if (window.FD21C_I18N && typeof window.FD21C_I18N.onChange === "function") {
    window.FD21C_I18N.onChange(paintSse);
  }
  source.onopen = () => { sseState = "connected"; paintSse(); };
  source.onerror = () => { sseState = "disconnected"; paintSse(); };
  source.addEventListener("state", (event) => renderState(JSON.parse(event.data)));
  source.addEventListener("log", (event) => {
    const data = JSON.parse(event.data);
    beginLogJob(data.job);
    appendLine("log", data.line, /error|Traceback|Exception/i.test(data.line) ? "err" : "");
    feedUsb2ShellLine(data.line);
    feedUsb2ShellChain(data.line);
  });
  source.addEventListener("backlog", (event) => {
    const data = JSON.parse(event.data);
    beginLogJob(data.job);
    for (const line of data.lines) {
      appendLine("log", line, "");
      feedUsb2ShellLine(line);
      feedUsb2ShellChain(line);
    }
  });
  source.addEventListener("trace", (event) => {
    const data = JSON.parse(event.data);
    beginTraceJob(data.job);
    for (const record of data.events) appendLine("trace", formatTrace(record), traceClass(record.event));
  });
  source.addEventListener("fuzz", (event) => {
    const data = JSON.parse(event.data);
    if (!data.run || data.run === state.currentRun) {
      renderFuzz(data.results || []);
      loadGraph().catch(() => {});
    }
    loadRuns().catch(() => {});
  });
  source.addEventListener("case_start", (event) => {
    const data = JSON.parse(event.data);
    if (data.run && data.run !== state.currentRun) {
      state.currentRun = data.run;
      state.fuzzResults = [];
      state.graphData = null;
      updateReportContext();
      const select = $("runSelect");
      if (!Array.from(select.options).some((option) => option.value === data.run)) {
        const option = document.createElement("option");
        option.value = data.run;
        option.textContent = `${data.run} · ${t("state.running")}`;
        select.prepend(option);
      }
      select.value = data.run;
      $("fuzzTable").innerHTML = "";
      loadGraph().catch(() => {});
    }
    const extra = data.target ? ` · ${data.target}.${data.field} [${data.strategy}]` : "";
    $("fuzzLive").textContent = `case ${data.case + 1}/${data.total} · ${data.mutation}${extra}`;
    $("fuzzLive").className = "badge ok";
    $("fuzzProgressBar").style.width = `${Math.max(3, (data.case + 1) / data.total * 100)}%`;
    $("fuzzStatus").textContent = t("fuzz.statusRunning", { cur: data.case + 1, total: data.total });
    const treeIds = collectTreeIds(state.graphData?.tree);
    const parentId = resolveGraphNode({ target: data.target, name: data.mutation }, treeIds);
    state.activeGraphNode = resolveGraphFieldNode({ target: data.target, field: data.field, name: data.mutation }, parentId);
    state.activeGraphLabel = data.field ? `${data.target || parentId}.${data.field}` : (data.mutation || parentId);
    if (!state.graphData) {
      state.graphData = { tree: null, cases: [], crashes: [], run: state.currentRun };
    }
    renderGraph(state.graphData);
  });
  source.addEventListener("case_end", (event) => {
    const data = JSON.parse(event.data);
    $("fuzzLive").textContent = t("fuzz.liveCaseEnd", { case: data.case + 1, configured: data.configured, wedge: data.wedge || t("common.none") });
    $("fuzzLive").className = `badge ${data.wedge ? "bad" : ""}`;
    if (!data.run || data.run === state.currentRun) {
      state.activeGraphNode = null;
      addFuzzRow(data);
      upsertLiveGraphCase({
        case: data.case,
        name: data.mutation,
        target: data.target,
        field: data.field,
        strategy: data.strategy,
        configured: data.configured,
        wedge: data.wedge,
        alive: data.host_alive,
      });
    }
  });
  source.addEventListener("project", () => {
    loadProjects().catch(() => {});
    loadOverview().catch(() => {});
  });
  source.addEventListener("run_aborted", (event) => {
    const data = JSON.parse(event.data);
    if (data.run && data.run !== state.currentRun) return;
    $("fuzzLive").textContent = t("fuzz.liveAborted", { reason: data.reason });
    $("fuzzLive").className = "badge warn";
    state.activeGraphNode = null;
    state.activeGraphLabel = t("fuzz.graphAborted");
    setFuzzSetupCollapsed(false);
    if (state.graphData) renderGraph(state.graphData);
    toast(data.reason, "bad");
  });
  source.addEventListener("crash", (event) => {
    const data = JSON.parse(event.data);
    if (data.run && data.run !== state.currentRun) return;
    renderCrashes([data], true);
    if (state.graphData) {
      state.graphData.crashes = [...(state.graphData.crashes || []), data];
      renderGraph(state.graphData);
    }
    toast(t("toast.crashDetected"), "bad");
  });
  source.addEventListener("scan_start", () => {
    state.scanItems = [];
    renderHostScan([]);
  });
  source.addEventListener("scan_item", (event) => {
    const data = JSON.parse(event.data);
    state.scanItems = [...(state.scanItems || []), data];
    renderHostScan(state.scanItems);
  });
  source.addEventListener("scan_done", (event) => {
    const data = JSON.parse(event.data);
    state.scanItems = data.results || state.scanItems || [];
    renderHostScan(state.scanItems);
    toast(t("toast.scanDone"), "ok");
  });
  for (const evName of ["auto_start", "auto_loop", "auto_step", "auto_done"]) {
    source.addEventListener(evName, (event) => {
      window.FDAuto?.onEvent(evName, JSON.parse(event.data));
    });
  }
  source.addEventListener("report", (event) => {
    const payload = JSON.parse(event.data);
    $("fuzzStatus").textContent = t("msg.reportGenerated", { path: payload.path });
    state.activeGraphNode = null;
    state.activeGraphLabel = t("fuzz.graphDone");
    if (state.graphData) renderGraph(state.graphData);
    loadOverview().catch(() => {});
    if (state.view === "reports") loadReport(false).catch(() => {});
  });
  source.addEventListener("agent", (event) => {
    const data = JSON.parse(event.data);
    agentAppend(data.role, data.text);
  });
}

function renderCrashes(list, prepend) {
  const box = $("crashList");
  if (!prepend) box.innerHTML = "";
  if (!list.length && !prepend) {
    box.innerHTML = `<div class="empty">${t("rep.crashEmpty")}</div>`;
    return;
  }
  for (const crash of list) {
    const card = document.createElement("article");
    card.className = "device";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = `case ${crash.case} · ${crash.signature}`;
    const detail = document.createElement("div");
    detail.className = "detail";
    detail.textContent = `${crash.mutation} · ${crash.detected_utc} · alive=${crash.host_alive}`;
    const row = document.createElement("div");
    row.className = "row";
    const replay = document.createElement("div");
    replay.className = "hint grow";
    replay.textContent = t("rep.crashReplay", { cmd: crash.replay || t("rep.seeReport") });
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "small";
    btn.textContent = t("rep.replayOneClick");
    btn.addEventListener("click", () => replayCase(crash.case));
    row.append(replay, btn);
    card.append(title, detail, row);
    if (prepend) box.prepend(card);
    else box.appendChild(card);
  }
}

function nodeColor(id, cases, crashCases, treeIds = new Set()) {
  const mine = cases.filter((item) => {
    const parentId = resolveGraphNode(item, treeIds);
    if (id.startsWith("fld:")) return resolveGraphFieldNode(item, parentId) === id;
    return parentId === id;
  });
  if (!mine.length) return "#3a4553";
  if (mine.some((item) => crashCases.has(item.case) || (item.alive === false && item.wedge !== "host-suspended"))) return "#f85149";
  if (mine.some((item) => item.wedge)) return "#d29922";
  if (mine.some((item) => item.configured)) return "#3fb950";
  return "#8b98a9";
}

function renderGraph(data) {
  state.graphData = data;
  const cases = data.cases || [];
  const crashCases = new Set((data.crashes || []).map((item) => item.case));
  const { tree, treeIds } = cloneTreeWithDynamicNodes(data.tree, cases);
  const countsByNode = new Map();
  const coveredParents = new Set();
  const coveredFields = new Set();

  for (const item of cases) {
    const nid = resolveGraphNode(item, treeIds);
    coveredParents.add(nid);
    const stat = countsByNode.get(nid) || { total: 0, ok: 0 };
    stat.total += 1;
    if (item.configured) stat.ok += 1;
    countsByNode.set(nid, stat);

    const fld = extractCaseField(item);
    if (fld) {
      const fid = `fld:${nid}:${fld}`;
      coveredFields.add(fid);
      const fstat = countsByNode.get(fid) || { total: 0, ok: 0 };
      fstat.total += 1;
      if (item.configured) fstat.ok += 1;
      countsByNode.set(fid, fstat);
    }
  }

  if ($("kpiCases")) $("kpiCases").textContent = String(cases.length);
  if ($("kpiNodes")) $("kpiNodes").textContent = String(coveredParents.size);
  if ($("kpiFields")) $("kpiFields").textContent = String(coveredFields.size);
  if ($("kpiActive")) $("kpiActive").textContent = state.activeGraphLabel || (state.running ? t("fuzz.legend.running") : t("top.job.idle"));

  if (!data.tree && !cases.length) {
    $("graphTree").innerHTML = `<div class="empty">${t("fuzz.graphNoData")}</div>`;
    $("graphBars").innerHTML = "";
    $("graphTimeline").innerHTML = "";
    return;
  }

  const layoutState = { leaf: 0, maxDepth: 0 };
  const layout = (node, depth) => {
    node.depth = depth;
    layoutState.maxDepth = Math.max(layoutState.maxDepth, depth);
    if (!node.children || !node.children.length) node.y = layoutState.leaf++;
    else {
      node.children.forEach((child) => layout(child, depth + 1));
      node.y = (node.children[0].y + node.children[node.children.length - 1].y) / 2;
    }
  };
  layout(tree, 0);
  const width = (layoutState.maxDepth + 1) * 195 + 36;
  const height = Math.max(1, layoutState.leaf) * 34 + 24;
  let svg = `<svg width="${width}" height="${height}" xmlns="http://www.w3.org/2000/svg">`;
  const draw = (node) => {
    const x = node.depth * 195 + 10;
    const y = node.y * 34 + 8;
    for (const child of node.children || []) {
      const childX = child.depth * 195 + 10;
      const childY = child.y * 34 + 8;
      const edgeActive = state.activeGraphNode === child.id || countsByNode.has(child.id);
      svg += `<line x1="${x + 175}" y1="${y + 13}" x2="${childX}" y2="${childY + 13}" stroke="${edgeActive ? "#46688e" : "#2a3442"}" stroke-width="${edgeActive ? 1.6 : 1}"/>`;
      draw(child);
    }
    const stat = countsByNode.get(node.id);
    const isSelected = state.graphNodeFilter === node.id;
    const isActive = state.activeGraphNode === node.id || (state.activeGraphNode && state.activeGraphNode.startsWith(`fld:${node.id}:`));
    const color = isActive ? "#58a6ff" : nodeColor(node.id, cases, crashCases, treeIds);
    const strokeWidth = isSelected || isActive ? 2.4 : (stat ? 1.8 : 1.1);
    const labelText = stat ? `${node.label} [${stat.ok}/${stat.total}]` : node.label;
    const trimmedLabel = labelText.length > 25 ? `${labelText.slice(0, 24)}…` : labelText;
    const fill = isSelected ? "#243548" : (node.isField ? "#131b26" : "#1b2430");
    svg += `<g class="graph-node${isActive ? " active" : ""}" data-node="${escapeHtml(node.id)}">`
      + `<title>${escapeHtml(t("fuzz.graphNodeTitle", { label: labelText }))}</title>`
      + `<rect x="${x}" y="${y}" width="175" height="26" rx="6" fill="${fill}" stroke="${color}" stroke-width="${strokeWidth}"/>`
      + `<text x="${x + 8}" y="${y + 17}" fill="#e6edf3" font-size="11" font-family="Consolas,monospace">${escapeHtml(trimmedLabel)}</text></g>`;
  };
  draw(tree);
  svg += "</svg>";
  $("graphTree").innerHTML = svg;

  const targets = {};
  for (const item of cases) {
    const parentName = resolveGraphNode(item, treeIds).replace(/^dyn:/, "");
    const fld = extractCaseField(item);
    const name = fld ? `${parentName}.${fld}` : parentName;
    const target = targets[name] || (targets[name] = { ok: 0, reject: 0, crash: 0 });
    if (crashCases.has(item.case) || (item.alive === false && item.wedge !== "host-suspended")) target.crash++;
    else if (item.configured) target.ok++;
    else target.reject++;
  }
  $("graphBars").innerHTML = Object.entries(targets).map(([name, target]) => {
    const total = target.ok + target.reject + target.crash || 1;
    return `<div class="row"><span class="hint" style="width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${escapeHtml(name)}">${escapeHtml(name)}</span><div style="flex:1;display:flex;height:12px;border-radius:4px;overflow:hidden"><div style="width:${target.ok / total * 100}%;background:#3fb950"></div><div style="width:${target.reject / total * 100}%;background:#d29922"></div><div style="width:${target.crash / total * 100}%;background:#f85149"></div></div><span class="hint">${target.ok}/${target.reject}/${target.crash}</span></div>`;
  }).join("") || `<div class="hint">${t("fuzz.graphBarsEmpty")}</div>`;

  $("graphTimeline").innerHTML = `<div class="hint">${t("fuzz.graphTimeline")}</div><div class="row" style="margin-top:6px;flex-wrap:wrap;gap:4px">`
    + cases.map((item) => {
      const color = (crashCases.has(item.case) || (item.alive === false && item.wedge !== "host-suspended")) ? "#f85149"
        : item.wedge ? "#d29922" : item.configured ? "#3fb950" : "#3a4553";
      return `<button type="button" class="timeline-cell" data-case="${item.case}" title="${escapeHtml(t("fuzz.timelineCellTitle", { case: item.case, name: item.name || "" }))}" style="background:${color}"></button>`;
    }).join("") + "</div>";
}

async function loadGraph() {
  if (!state.currentRun) {
    state.graphData = null;
    $("graphTree").innerHTML = `<div class="empty">${t("fuzz.graphIdle")}</div>`;
    $("graphBars").innerHTML = "";
    $("graphTimeline").innerHTML = "";
    if ($("kpiCases")) $("kpiCases").textContent = "0";
    if ($("kpiNodes")) $("kpiNodes").textContent = "0";
    if ($("kpiFields")) $("kpiFields").textContent = "0";
    if ($("kpiActive")) $("kpiActive").textContent = t("top.job.idle");
    return;
  }
  const runParam = state.currentRun ? `&run=${encodeURIComponent(state.currentRun)}` : "";
  const data = await api(`/api/fuzz/graph?base=${encodeURIComponent($("graphBase").value)}${runParam}`);
  renderGraph(data);
}

async function loadAgentConfig() {
  const config = await api("/api/agent/config");
  $("agentBaseUrl").value = config.base_url || "";
  $("agentModel").value = config.model || "";
  $("agentKey").placeholder = config.has_key ? t("agent.keySaved") : t("agent.config.keyPlaceholder");
  const configured = !!(config.base_url && config.model);
  $("agentStatus").textContent = configured ? t("agent.providerConfigured") : t("agent.providerUnconfigured");
  $("agentOffline").classList.toggle("hidden", configured);
  $("overviewAgent").textContent = configured ? config.model : t("ov.metric.agent.none");
  $("overviewAgentDetail").textContent = configured ? t("ov.agentConfigured") : t("ov.agentUnconfigured");
}

function resetAgentBusy() {
  state.agentBusy = false;
  $("agentSend").disabled = false;
  $("agentStop").disabled = true;
}

function agentAppend(role, text) {
  const box = $("agentChat");
  box.querySelector(".chat-empty")?.remove();
  if (role === "done") {
    resetAgentBusy();
    return;
  }
  const item = document.createElement("div");
  item.className = `msg ${role}`;
  const who = document.createElement("span");
  who.className = "who";
  who.textContent = {
    user: t("agent.role.user"), assistant: t("agent.role.assistant"), tool: t("agent.role.tool"),
    toolresult: t("agent.role.toolresult"), error: t("agent.role.error"), plan: t("agent.role.plan"),
  }[role] || role;
  const body = document.createElement("div");
  body.className = "msg-body";
  if (role === "tool" || role === "toolresult") {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = text.length > 120 ? `${text.slice(0, 120)}…` : text;
    const content = document.createElement("pre");
    content.className = "hint";
    content.style.whiteSpace = "pre-wrap";
    content.textContent = text;
    details.append(summary, content);
    body.appendChild(details);
  } else if (role === "assistant" || role === "plan") {
    body.classList.add("md-body");
    body.innerHTML = renderMarkdownSafe(text);
  } else {
    body.textContent = text;
  }
  item.append(who, body);
  box.appendChild(item);
  box.scrollTop = box.scrollHeight;
  if (role === "error") resetAgentBusy();
}

async function sendAgent() {
  const message = $("agentInput").value.trim();
  if (!message || state.agentBusy) return;
  state.agentBusy = true;
  $("agentInput").value = "";
  $("agentSend").disabled = true;
  $("agentStop").disabled = false;
  agentAppend("user", message);
  try {
    await api("/api/agent/chat", { message });
  } catch (error) {
    agentAppend("error", error.message);
  }
}

async function loadAgentConfigSafe() {
  try {
    await loadAgentConfig();
  } catch (error) {
    $("agentStatus").textContent = error.message;
  }
}

function wire() {
  document.querySelectorAll("#nav button").forEach((button) => {
    button.addEventListener("click", () => switchView(button.dataset.view));
  });
  window.addEventListener("hashchange", () => switchView(location.hash.slice(1)));
  $("refreshPorts").addEventListener("click", () => loadPorts().catch((error) => toast(error.message, "bad")));
  $("portSelect").addEventListener("change", (event) => {
    state.port = event.target.value || null;
    updatePortHint(state.port);
  });
  $("stopJob").addEventListener("click", async () => {
    try { renderState(await api("/api/stop", {})); } catch (error) { toast(error.message, "bad"); }
  });
  $("usb2shellCopy").addEventListener("click", async () => {
    if (!state.usb2shell.hex) return;
    try {
      await navigator.clipboard.writeText(state.usb2shell.hex);
      toast(t("toast.copiedHex"), "ok");
    } catch (error) {
      toast(error.message, "bad");
    }
  });
  $("view-diag").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-cmd]");
    if (!button || button.disabled) return;
    const extra = {};
    if (button.dataset.mask !== undefined) extra.mask = Number(button.dataset.mask);
    if (button.dataset.cmd === "ping") extra.payload = $("pingPayload").value;
    runDiag(button.dataset.cmd, extra).catch(() => {});
  });
  $("pingPayload").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      runDiag("ping", { payload: $("pingPayload").value }).catch(() => {});
    }
  });
  $("diagVerifyBtn")?.addEventListener("click", () => runVerifyBoard());
  $("overviewVerify")?.addEventListener("click", () => {
    switchView("diag");
    runVerifyBoard();
  });
  $("diagDownloadReport")?.addEventListener("click", () => {
    const md = state.lastVerifyReport?.markdown;
    if (!md) return;
    const url = URL.createObjectURL(new Blob([md], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `FD21C-Acceptance-${Date.now()}.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("copyCardUid")?.addEventListener("click", () => {
    const v = $("cardUid")?.textContent?.trim();
    if (v && v !== "—") copyText(v);
  });
  $("copyCardSerial")?.addEventListener("click", () => {
    const v = $("cardSerial")?.textContent?.trim();
    if (v && v !== "—") copyText(v);
  });

  $("overviewInfo").addEventListener("click", () => {
    switchView("diag");
    runDiag("uid").catch(() => {});
  });
  $("overviewFuzz").addEventListener("click", () => switchView("fuzz"));
  $("quickDiag").addEventListener("click", () => { switchView("diag"); runDiag("selftest").catch(() => {}); });
  $("quickHello").addEventListener("click", async () => {
    switchView("devices");
    await loadDevices();
    const button = document.querySelector('button[data-device="hello"]');
    if (button) runDevice("hello", button);
  });
  $("quickProject").addEventListener("click", () => {
    switchView("fuzz");
    setFuzzSetupCollapsed(false);
    $("projectForm").classList.remove("hidden");
  });
  $("quickLogs").addEventListener("click", () => switchView("logs"));
  $("overviewRuns").addEventListener("click", () => switchView("fuzz"));

  $("toggleFuzzSetup")?.addEventListener("click", () => setFuzzSetupCollapsed(!state.fuzzSetupCollapsed));
  const gotoFuzzStep = (li) => {
    if (!li) return;
    const step = Number(li.dataset.step);
    if (step <= 3) setFuzzSetupCollapsed(false);
    const sec = document.querySelector(`.workflow-section[data-workflow="${step}"]`);
    if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  $("fuzzStepper")?.addEventListener("click", (event) => gotoFuzzStep(event.target.closest("li[data-step]")));
  // Steps are role="button"; honor keyboard activation (Enter/Space) and roving arrow focus.
  $("fuzzStepper")?.addEventListener("keydown", (event) => {
    const li = event.target.closest("li[data-step]");
    if (!li) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      gotoFuzzStep(li);
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const steps = [...document.querySelectorAll("#fuzzStepper li[data-step]")];
      const i = steps.indexOf(li);
      const next = steps[event.key === "ArrowRight" ? Math.min(i + 1, steps.length - 1) : Math.max(i - 1, 0)];
      if (next) { next.tabIndex = 0; next.focus(); }
    }
  });
  $("fuzzFilters")?.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-filter]");
    if (!btn) return;
    state.fuzzFilter = btn.dataset.filter;
    document.querySelectorAll("#fuzzFilters .filter-pill").forEach((b) => b.classList.toggle("active", b === btn));
    renderFilteredFuzzTable();
  });
  $("graphNodeFilter")?.addEventListener("click", () => {
    state.graphNodeFilter = null;
    renderFilteredFuzzTable();
    if (state.graphData) renderGraph(state.graphData);
  });
  $("graphTree")?.addEventListener("click", (event) => {
    const g = event.target.closest("g.graph-node[data-node]");
    if (!g) return;
    const nid = g.dataset.node;
    state.graphNodeFilter = state.graphNodeFilter === nid ? null : nid;
    renderFilteredFuzzTable();
    if (state.graphData) renderGraph(state.graphData);
  });
  $("graphTimeline")?.addEventListener("click", (event) => {
    const cell = event.target.closest("button.timeline-cell[data-case]");
    if (!cell) return;
    showCase(Number(cell.dataset.case));
  });

  $("runFuzz")?.addEventListener("click", runFuzz);
  $("resumeFuzz")?.addEventListener("click", resumeFuzz);
  $("hostScanBtn")?.addEventListener("click", runHostScan);
  $("hostScanResult")?.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-scan-target]");
    if (btn) applyPreset(btn.dataset.scanTarget);
  });
  $("openRunReport")?.addEventListener("click", () => switchView("reports"));
  $("runRefresh")?.addEventListener("click", () => loadRuns().catch((error) => toast(error.message, "bad")));
  $("projectNew")?.addEventListener("click", () => $("projectForm").classList.toggle("hidden"));
  $("projectCreate")?.addEventListener("click", async () => {
    try {
      const created = await api("/api/fuzz/projects", {
        name: $("projectName").value, base: $("projectBase").value, mode: $("projectMode").value,
      });
      state.currentProject = created.id;
      state.currentRun = null;
      $("projectForm").classList.add("hidden");
      await loadProjects();
      await loadRuns();
      loadFuzz();
      loadGraph().catch(() => {});
      loadCrashes().catch(() => {});
      toast(t("toast.projectCreated"), "ok");
      setFuzzStep(2);
    } catch (error) {
      toast(error.message, "bad");
    }
  });
  $("baselineInit")?.addEventListener("click", () => initializeBaseline().catch((error) => toast(error.message, "bad")));
  document.querySelectorAll(".preset").forEach((button) => button.addEventListener("click", () => applyPreset(button.dataset.preset)));
  document.querySelectorAll(".tier").forEach((button) => button.addEventListener("click", () => applyTier(button.dataset.tier)));

  $("toggleStageEditor")?.addEventListener("click", async () => {
    const panel = $("stageEditorPanel");
    if (!panel) return;
    const willShow = panel.classList.contains("hidden");
    panel.classList.toggle("hidden", !willShow);
    if (willShow) {
      try { await loadProjectStages(); } catch (error) { toast(error.message, "bad"); }
    }
  });
  $("stageClassOnlyBtn")?.addEventListener("click", () => {
    if (!state.stageList.length) return;
    state.stageList.forEach((item) => {
      item.enabled = item.fuzzable !== false && item.stage !== "device_descriptor";
    });
    renderStageEditor();
    toast(t("toast.stageClassOnly"), "ok");
  });
  $("stageAddBtn")?.addEventListener("click", () => {
    if (state.stageJsonMode) {
      try { state.stageList = JSON.parse($("stageJsonArea").value); } catch { /* ignore */ }
      state.stageJsonMode = false;
      $("stageModeToggle").textContent = t("fuzz.stage.jsonToggle");
    }
    state.stageList.push({ stage: "device_descriptor", occ: 1, enabled: true, fuzzable: true, fields: [] });
    renderStageEditor();
  });
  $("stageModeToggle")?.addEventListener("click", () => {
    if (state.stageJsonMode) {
      try {
        const parsed = JSON.parse($("stageJsonArea").value);
        if (Array.isArray(parsed)) state.stageList = parsed;
      } catch (e) {
        toast(t("msg.jsonParseFailed", { msg: e.message }), "bad");
        return;
      }
    }
    state.stageJsonMode = !state.stageJsonMode;
    $("stageModeToggle").textContent = state.stageJsonMode ? t("fuzz.stage.tableToggle") : t("fuzz.stage.jsonToggle");
    renderStageEditor();
  });
  $("stageSaveBtn")?.addEventListener("click", () => saveProjectStages().catch((error) => toast(error.message, "bad")));
  $("stageResetBtn")?.addEventListener("click", () => resetProjectStages().catch((error) => toast(error.message, "bad")));

  $("projectSelect")?.addEventListener("change", async (event) => {
    state.currentProject = event.target.value;
    state.currentRun = null;
    state.graphNodeFilter = null;
    await loadProjects();
    await loadRuns();
    loadFuzz();
    loadGraph().catch(() => {});
    loadCrashes().catch(() => {});
    if ($("stageEditorPanel") && !$("stageEditorPanel").classList.contains("hidden")) {
      loadProjectStages().catch(() => {});
    }
  });
  $("runSelect")?.addEventListener("change", (event) => {
    state.currentRun = event.target.value || null;
    state.graphNodeFilter = null;
    syncRunActionButtons();
    updateReportContext();
    loadFuzz();
    loadGraph().catch(() => {});
    loadCrashes().catch(() => {});
    loadReport(false).catch(() => {});
    const rr = $("reportRunSelect"); if (rr) rr.value = state.currentRun || "";
    $("caseDetail")?.classList.add("hidden");
    setFuzzStep(state.currentRun ? 4 : 3);
  });
  // Reports-side run selector: drives the report independently of the Fuzz view.
  $("reportRunSelect")?.addEventListener("change", (event) => {
    state.currentRun = event.target.value || null;
    const rs = $("runSelect"); if (rs) rs.value = state.currentRun || "";
    syncRunActionButtons();
    updateReportContext();
    loadReport(false).catch(() => {});
    loadCrashes().catch(() => {});
  });
  // Firmware flasher is a separate same-origin page (Web Serial/WebUSB); open it in a new tab.
  $("openFlasher")?.addEventListener("click", () => window.open("/flasher/", "_blank", "noopener"));
  $("deleteRun")?.addEventListener("click", async () => {
    if (!state.currentRun || state.currentRun === "legacy") return;
    if (!window.confirm(t("fuzz.confirmDeleteRun", { run: state.currentRun }))) return;
    try {
      await api("/api/fuzz/runs/delete", { run: state.currentRun });
      toast(t("toast.runDeleted", { run: state.currentRun }), "ok");
      state.currentRun = null;
      await loadRuns();
      await loadFuzz();
      await loadGraph().catch(() => {});
      await loadCrashes().catch(() => {});
      $("caseDetail")?.classList.add("hidden");
    } catch (error) {
      toast(error.message, "bad");
    }
  });
  $("graphRefresh")?.addEventListener("click", () => loadGraph().catch((error) => toast(error.message, "bad")));
  $("graphBase")?.addEventListener("change", () => loadGraph().catch((error) => toast(error.message, "bad")));
  $("genReport")?.addEventListener("click", () => loadReport(true));
  $("toggleRawReport")?.addEventListener("click", () => {
    state.reportRawMode = !state.reportRawMode;
    $("toggleRawReport").textContent = state.reportRawMode ? t("rep.renderedView") : t("rep.rawView");
    if (state.lastReportData) renderKittyReport(state.lastReportData);
  });
  $("downloadReportMd")?.addEventListener("click", () => {
    const md = state.lastReportData?.markdown;
    if (!md) return;
    const url = URL.createObjectURL(new Blob([md], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${state.currentRun || "fd21c-fuzz"}-report.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("downloadReportJson")?.addEventListener("click", () => {
    const st = state.lastReportData?.structured;
    if (!st) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(st, null, 2)], { type: "application/json;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${state.currentRun || "fd21c-fuzz"}-report.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("exportReportDoc")?.addEventListener("click", () => {
    if (!state.lastReportData?.markdown) return;
    // A self-contained HTML document served as .doc: Word opens it with the
    // headings/tables intact, and the user can Save As .docx. No library needed.
    const blob = new Blob(["﻿", buildReportExportHtml(true)], { type: "application/msword;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${state.currentRun || "fd21c-fuzz"}-report.doc`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("exportReportPdf")?.addEventListener("click", () => {
    if (!state.lastReportData?.markdown) return;
    // Print the report in an isolated iframe so the console chrome is excluded;
    // the browser's "Save as PDF" produces the file. No library needed.
    const frame = document.createElement("iframe");
    frame.setAttribute("aria-hidden", "true");
    frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
    document.body.appendChild(frame);
    const doc = frame.contentWindow.document;
    doc.open();
    doc.write(buildReportExportHtml(false));
    doc.close();
    const cleanup = () => setTimeout(() => frame.remove(), 1500);
    setTimeout(() => {
      try {
        frame.contentWindow.focus();
        frame.contentWindow.print();
      } catch (error) {
        toast(error.message, "bad");
      } finally {
        cleanup();
      }
    }, 300);
  });

  $("agentSave").addEventListener("click", async () => {
    try {
      const body = { base_url: $("agentBaseUrl").value.trim(), model: $("agentModel").value.trim() };
      if ($("agentKey").value) body.api_key = $("agentKey").value;
      await api("/api/agent/config", body);
      $("agentKey").value = "";
      await loadAgentConfig();
      toast(t("toast.agentSaved"), "ok");
    } catch (error) {
      toast(error.message, "bad");
    }
  });
  $("agentSend").addEventListener("click", sendAgent);
  $("agentInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      sendAgent();
    }
  });
  document.querySelectorAll(".prompt-chips button").forEach((button) => {
    button.addEventListener("click", () => {
      $("agentInput").value = button.dataset.prompt;
      $("agentInput").focus();
    });
  });
  $("agentStop").addEventListener("click", async () => {
    try {
      await api("/api/agent/stop", {});
      toast(t("toast.stopSent"), "");
    } catch (error) {
      toast(error.message, "bad");
    } finally {
      resetAgentBusy();
    }
  });
  $("agentReset")?.addEventListener("click", async () => {
    try {
      await api("/api/agent/reset", {});
      $("agentChat").innerHTML = `<div class="chat-empty"><strong>${t("agent.newConvTitle")}</strong><span>${t("agent.newConvBody")}</span></div>`;
      toast(t("toast.agentReset"), "ok");
    } catch (error) {
      toast(error.message, "bad");
    }
  });
  $("agentClear").addEventListener("click", () => {
    $("agentChat").innerHTML = `<div class="chat-empty"><strong>${t("agent.clearedTitle")}</strong><span>${t("agent.clearedBody")}</span></div>`;
  });

  document.querySelectorAll(".tabs button").forEach((button) => {
    button.addEventListener("click", () => {
      state.tab = button.dataset.tab;
      document.querySelectorAll(".tabs button").forEach((item) => item.classList.toggle("active", item === button));
      $("logStream").classList.toggle("hidden", state.tab !== "log");
      $("traceStream").classList.toggle("hidden", state.tab !== "trace");
      rebuildStream();
    });
  });
  $("streamFilter").addEventListener("input", (event) => {
    state.filter = event.target.value.trim().toLowerCase();
    rebuildStream();
  });
  $("pauseStream").addEventListener("click", () => {
    state.paused = !state.paused;
    $("pauseStream").textContent = state.paused ? t("common.resume") : t("common.pause");
    if (!state.paused) rebuildStream();
  });
  $("clearStream").addEventListener("click", () => {
    if (state.tab === "log") state.log = [];
    else state.trace = [];
    rebuildStream();
  });
  $("downloadStream").addEventListener("click", () => {
    const text = streamArrays().map((entry) => entry.text).join("\n");
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `fd21c-${state.tab}-${Date.now()}.txt`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}

// Re-render the breadcrumb and the currently-visible view's dynamic text when the
// UI language changes. Static DOM (data-i18n) is re-translated by the runtime itself;
// here we only refresh what app.js renders imperatively, re-deriving from cached state.
function rerenderDynamic() {
  if (typeof document === "undefined") return;
  $("crumb").textContent = `${t("crumb.console")} / ${t("nav.view." + state.view)}`;
  updatePortHint(state.port);
  if (state.view === "overview") {
    updateReportContext();
    updateOverviewRun(state.overviewRuns || []);
  } else if (state.view === "fuzz") {
    renderFilteredFuzzTable();
    if ($("stageEditorPanel") && !$("stageEditorPanel").classList.contains("hidden")) renderStageEditor();
    if (state.graphData) renderGraph(state.graphData);
  } else if (state.view === "reports") {
    updateReportContext();
    // The report body/raw/download come from the server in the request language,
    // so re-fetch on a language switch rather than re-rendering the cached copy.
    if (state.currentRun) loadReport(false).catch(() => {});
    else renderKittyReport(state.lastReportData);
  } else if (state.view === "logs") {
    rebuildStream();
  }
}

// Keep --topbar-h equal to the real topbar height, so the sticky sidebar offset
// stays exact when the bar wraps (narrow screens, long CONTROL port text, EN/ZH).
function syncTopbarHeight() {
  if (typeof document === "undefined") return;
  const bar = document.querySelector(".topbar");
  if (!bar) return;
  const apply = () => document.documentElement.style.setProperty("--topbar-h", bar.offsetHeight + "px");
  apply();
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(apply).observe(bar);
  else window.addEventListener("resize", apply);
}

async function boot() {
  wire();
  syncTopbarHeight();
  if (typeof window !== "undefined" && window.FD21C_I18N) {
    window.FD21C_I18N.onChange(() => rerenderDynamic());
  }
  const initialView = location.hash.slice(1) || "overview";
  switchView(initialView, { skipLoad: true });
  connectEvents();
  try {
    await loadPorts();
    await loadDevices();
    renderState(await api("/api/state"));
    const existing = await api("/api/log");
    beginLogJob(existing.job);
    for (const line of existing.lines) appendLine("log", line, "");
    await loadProjects().catch(() => {});
    await loadRuns().catch(() => {});
    await loadFuzz();
    await loadGraph().catch(() => {});
    await loadAgentConfigSafe();
    await loadOverview();
    if (initialView === "reports") {
      updateReportContext();
      await loadCrashes().catch(() => {});
      await loadReport(false).catch(() => {});
    }
  } catch (error) {
    toast(error.message, "bad");
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    escapeHtml, formatTrace, traceClass, nodeColor, fuzzCellColor,
    resolveGraphNode, extractCaseField, resolveGraphFieldNode, renderMarkdownSafe,
    parseUsb2ShellLeak, formatLeakHex, parseUsb2ShellChain,
  };
}
if (typeof document !== "undefined") boot();
