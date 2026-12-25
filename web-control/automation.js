"use strict";

(() => {
  // Local i18n alias, scoped to this IIFE so it does not collide with app.js's
  // top-level `const t`. Falls back to the key itself outside the browser.
  const t = (key, vars) => (typeof window !== "undefined" && window.FD21C_I18N) ? window.FD21C_I18N.t(key, vars) : key;

  const autoState = {
    steps: [],
    jsonMode: false,
    activeStepId: null,
    currentId: null,
    savedScripts: [],
    selectedIds: new Set(),
    libFilter: "",
    previewLine: null,
  };

  const TEMPLATES = {
    phone_scroll: {
      name: "刷信息流(下滑+停顿+循环)",
      mode: "rel", width: 1440, height: 3200, loops: 3,
      steps: [
        { op: "drag_rel", button: "left", dx: 0, dy: -320, duration: 0.45, hold_before: 0.08, hold_after: 0.05 },
        { op: "wait", min: 1.5, max: 3.0 },
        { op: "scroll", delta: -5, steps: 5, interval: 0.08 },
        { op: "wait", seconds: 1.0 },
      ],
    },
    hold_drag: {
      name: "左键长按+往下拖+滚轮",
      mode: "rel", width: 1440, height: 3200, loops: 1,
      steps: [
        { op: "hold_click", button: "left", duration: 2.0 },
        { op: "wait", seconds: 1.0 },
        { op: "drag_rel", button: "left", dx: 0, dy: 260, duration: 0.6, hold_before: 0.15, hold_after: 0.15 },
        { op: "wait", seconds: 0.8 },
        { op: "scroll", delta: -5, steps: 5, interval: 0.08 },
        { op: "wait", seconds: 0.8 },
        { op: "scroll", delta: 5, steps: 5, interval: 0.08 },
      ],
    },
    right_kb: {
      name: "右击+快捷键+打字",
      mode: "rel", width: 1440, height: 3200, loops: 1,
      steps: [
        { op: "click", button: "right", hold: 0.06 },
        { op: "wait", seconds: 0.6 },
        { op: "key", combo: "esc", hold: 0.06 },
        { op: "wait", seconds: 0.4 },
        { op: "type", text: "FD21C rel ready", interval: 0.04 },
        { op: "key", combo: "enter", hold: 0.06 },
      ],
    },
  };

  const QUICK_ACTIONS = {
    lclick: () => ({ op: "click", button: "left", hold: 0.06 }),
    ldbl: () => ({ op: "double_click", button: "left" }),
    lhold: () => ({ op: "hold_click", button: "left", duration: 2.0 }),
    ldown: () => ({ op: "mouse_down", button: "left" }),
    up: () => ({ op: "mouse_up", button: "all" }),
    rclick: () => ({ op: "click", button: "right", hold: 0.06 }),
    rhold: () => ({ op: "hold_click", button: "right", duration: 1.0 }),
    m_up: () => ({ op: "move_rel", dx: 0, dy: -200, duration: 0.25 }),
    m_down: () => ({ op: "move_rel", dx: 0, dy: 200, duration: 0.25 }),
    m_left: () => ({ op: "move_rel", dx: -200, dy: 0, duration: 0.25 }),
    m_right: () => ({ op: "move_rel", dx: 200, dy: 0, duration: 0.25 }),
    d_down: () => ({ op: "drag_rel", button: "left", dx: 0, dy: 260, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }),
    d_up: () => ({ op: "drag_rel", button: "left", dx: 0, dy: -260, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }),
    d_left: () => ({ op: "drag_rel", button: "left", dx: -260, dy: 0, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }),
    d_right: () => ({ op: "drag_rel", button: "left", dx: 260, dy: 0, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }),
    w_down: () => ({ op: "scroll", delta: -5, steps: 5, interval: 0.08 }),
    w_up: () => ({ op: "scroll", delta: 5, steps: 5, interval: 0.08 }),
    type: () => ({ op: "type", text: "hello", interval: 0.04 }),
    k_enter: () => ({ op: "key", combo: "enter", hold: 0.06 }),
    k_esc: () => ({ op: "key", combo: "esc", hold: 0.06 }),
    k_home: () => ({ op: "key", combo: "ctrl+c", hold: 0.06 }),
    wait_05: () => ({ op: "wait", seconds: 0.5 }),
    wait_1: () => ({ op: "wait", seconds: 1.0 }),
    wait_3: () => ({ op: "wait", seconds: 3.0 }),
    wait_rand: () => ({ op: "wait", min: 1.0, max: 3.0 }),
  };

  // `labelKey` is an i18n key (translated at render time so the tag relabels on
  // language switch); `color` is a CSS value and stays byte-exact.
  const OP_META = {
    click: { labelKey: "auto.op.click", color: "#58a6ff" },
    double_click: { labelKey: "auto.op.doubleClick", color: "#58a6ff" },
    hold_click: { labelKey: "auto.op.holdClick", color: "#d29922" },
    mouse_down: { labelKey: "auto.op.mouseDown", color: "#d29922" },
    mouse_up: { labelKey: "auto.op.mouseUp", color: "#8b98a9" },
    move: { labelKey: "auto.op.move", color: "#3fb950" },
    move_rel: { labelKey: "auto.op.moveRel", color: "#3fb950" },
    drag: { labelKey: "auto.op.drag", color: "#a371f7" },
    drag_rel: { labelKey: "auto.op.dragRel", color: "#a371f7" },
    scroll: { labelKey: "auto.op.scroll", color: "#39c5cf" },
    type: { labelKey: "auto.op.type", color: "#f778ba" },
    key: { labelKey: "auto.op.key", color: "#f778ba" },
    wait: { labelKey: "auto.op.wait", color: "#8b98a9" },
    loop: { labelKey: "auto.op.loop", color: "#f0883e" },
  };

  function screenSize() {
    return {
      w: Math.max(100, Number($("autoWidth")?.value) || 1440),
      h: Math.max(100, Number($("autoHeight")?.value) || 3200),
    };
  }

  function makeNumInput(val, step, widthPx, onChange) {
    const inp = document.createElement("input");
    inp.type = "number";
    inp.className = "inline-num";
    inp.value = val;
    if (step) inp.step = step;
    if (widthPx) inp.style.width = `${widthPx}px`;
    inp.addEventListener("change", () => { onChange(Number(inp.value)); renderCanvas(); });
    return inp;
  }

  function makeSelect(options, current, onChange) {
    const sel = document.createElement("select");
    sel.className = "inline-sel";
    for (const [val, text] of options) {
      const opt = document.createElement("option");
      opt.value = val; opt.textContent = text;
      sel.appendChild(opt);
    }
    sel.value = current;
    sel.addEventListener("change", () => onChange(sel.value));
    return sel;
  }

  function makeText(txt) {
    const s = document.createElement("span");
    s.className = "inline-txt";
    s.textContent = txt;
    return s;
  }

  function buildInlineEditor(step) {
    const wrap = document.createElement("div");
    wrap.className = "step-inline";
    const btnOpts = [["left", t("auto.btn.left")], ["right", t("auto.btn.right")], ["middle", t("auto.btn.middle")]];

    if (step.op === "click" || step.op === "double_click") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText(step.op === "double_click" ? t("auto.op.doubleClick") : t("auto.op.click")),
      );
      if (step.x != null && step.y != null) {
        wrap.append(makeText("@ X"), makeNumInput(step.x, 1, 60, (v) => { step.x = v; }), makeText("Y"), makeNumInput(step.y, 1, 60, (v) => { step.y = v; }));
      }
    } else if (step.op === "hold_click") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText(t("auto.inline.hold")),
        makeNumInput(step.duration ?? 2.0, 0.1, 58, (v) => { step.duration = Math.max(0.05, v); }),
        makeText(t("auto.inline.secThenRelease")),
      );
    } else if (step.op === "mouse_down") {
      wrap.append(makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }), makeText(t("auto.inline.pressHold")));
    } else if (step.op === "mouse_up") {
      wrap.append(makeText(t("auto.op.mouseUp")), makeSelect([["all", t("auto.inline.allButtons")], ...btnOpts], step.button || "all", (v) => { step.button = v; }));
    } else if (step.op === "move_rel") {
      wrap.append(
        makeText(t("auto.inline.offsetDx")), makeNumInput(step.dx ?? 0, 10, 62, (v) => { step.dx = v; }),
        makeText("dy"), makeNumInput(step.dy ?? 200, 10, 62, (v) => { step.dy = v; }),
        makeText(t("auto.inline.duration")), makeNumInput(step.duration ?? 0.25, 0.05, 54, (v) => { step.duration = Math.max(0, v); }), makeText("s"),
      );
    } else if (step.op === "drag_rel") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText(t("auto.inline.dragDx")), makeNumInput(step.dx ?? 0, 10, 60, (v) => { step.dx = v; }),
        makeText("dy"), makeNumInput(step.dy ?? 260, 10, 60, (v) => { step.dy = v; }),
        makeText(t("auto.inline.duration")), makeNumInput(step.duration ?? 0.5, 0.1, 52, (v) => { step.duration = Math.max(0.1, v); }), makeText("s"),
      );
    } else if (step.op === "move") {
      wrap.append(
        makeText(t("auto.inline.moveToX")), makeNumInput(step.x ?? 0, 10, 62, (v) => { step.x = v; }),
        makeText("Y"), makeNumInput(step.y ?? 0, 10, 62, (v) => { step.y = v; }),
        makeText(t("auto.inline.duration")), makeNumInput(step.duration ?? 0.3, 0.05, 52, (v) => { step.duration = Math.max(0, v); }), makeText("s"),
      );
    } else if (step.op === "drag") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText(t("auto.inline.from")), makeNumInput(step.x1 ?? 0, 10, 56, (v) => { step.x1 = v; }), makeNumInput(step.y1 ?? 0, 10, 56, (v) => { step.y1 = v; }),
        makeText("→"), makeNumInput(step.x2 ?? 0, 10, 56, (v) => { step.x2 = v; }), makeNumInput(step.y2 ?? 0, 10, 56, (v) => { step.y2 = v; }),
      );
    } else if (step.op === "scroll") {
      const dir = (step.delta ?? -5) < 0 ? "-1" : "1";
      const ticks = Math.abs(step.delta ?? 5) || 1;
      const syncScroll = (d, n) => { step.delta = Number(d) * Math.max(1, Number(n)); step.steps = Math.max(1, Number(n)); };
      wrap.append(
        makeText(t("auto.op.scroll")),
        makeSelect([["-1", t("auto.inline.scrollDown")], ["1", t("auto.inline.scrollUp")]], dir, (d) => syncScroll(d, Math.abs(step.delta || 5))),
        makeNumInput(ticks, 1, 52, (n) => syncScroll((step.delta ?? -5) < 0 ? -1 : 1, n)),
        makeText(t("auto.inline.notches")),
      );
    } else if (step.op === "type") {
      const inp = document.createElement("input");
      inp.type = "text"; inp.className = "inline-text"; inp.value = step.text || "";
      inp.addEventListener("input", () => { step.text = inp.value; });
      wrap.append(makeText(t("auto.op.type")), inp);
    } else if (step.op === "key") {
      const inp = document.createElement("input");
      inp.type = "text"; inp.className = "inline-text"; inp.style.width = "110px"; inp.value = step.combo || "enter";
      inp.addEventListener("input", () => { step.combo = inp.value; });
      wrap.append(makeText(t("auto.op.key")), inp);
    } else if (step.op === "wait") {
      if (step.min != null && step.max != null) {
        wrap.append(
          makeText(t("auto.inline.randomWait")),
          makeNumInput(step.min, 0.1, 54, (v) => { step.min = Math.max(0.05, v); }),
          makeText("~"),
          makeNumInput(step.max, 0.1, 54, (v) => { step.max = Math.max(0.05, v); }),
          makeText(t("auto.inline.sec")),
        );
      } else {
        wrap.append(
          makeText(t("auto.inline.waitFor")),
          makeNumInput(step.seconds ?? 1.0, 0.1, 58, (v) => { step.seconds = Math.max(0.05, v); }),
          makeText(t("auto.inline.sec")),
        );
      }
    } else if (step.op === "loop") {
      wrap.append(
        makeText(t("auto.op.loop")),
        makeNumInput(step.count ?? 3, 1, 54, (v) => { step.count = Math.max(0, v); }),
        makeText(t("auto.inline.loopTimes", { n: (step.steps || []).length })),
      );
    }
    return wrap;
  }

  function renderCanvas() {
    const svg = $("autoCanvas");
    if (!svg) return;
    const { w, h } = screenSize();
    const isPortrait = h > w;
    const vw = isPortrait ? Math.max(190, Math.round(320 * (w / h))) : 560;
    const vh = isPortrait ? 320 : Math.max(190, Math.round(560 * (h / w)));
    svg.setAttribute("viewBox", `0 0 ${vw} ${vh}`);
    svg.style.aspectRatio = `${w} / ${h}`;
    svg.style.maxHeight = "320px";
    svg.style.width = isPortrait ? "auto" : "100%";
    svg.style.margin = "0 auto";
    const sx = (x) => (Number(x) / w) * vw;
    const sy = (y) => (Number(y) / h) * vh;

    let out = "";
    for (let i = 1; i < 4; i++) {
      out += `<line x1="${(i * vw) / 4}" y1="0" x2="${(i * vw) / 4}" y2="${vh}" stroke="#1e2835" stroke-width="1"/>`;
      out += `<line x1="0" y1="${(i * vh) / 4}" x2="${vw}" y2="${(i * vh) / 4}" stroke="#1e2835" stroke-width="1"/>`;
    }
    // Visualize relative & absolute trajectories from center
    let curX = vw / 2, curY = vh / 2;
    autoState.steps.forEach((s, idx) => {
      if (s.op === "drag_rel" || s.op === "move_rel") {
        const nx = Math.max(8, Math.min(vw - 8, curX + sx(s.dx || 0)));
        const ny = Math.max(8, Math.min(vh - 8, curY + sy(s.dy || 0)));
        const col = s.op === "drag_rel" ? "#a371f7" : "#3fb950";
        out += `<line x1="${curX}" y1="${curY}" x2="${nx}" y2="${ny}" stroke="${col}" stroke-width="2.4" ${s.op === "drag_rel" ? 'stroke-dasharray="5 3"' : ""}/>`;
        out += `<circle cx="${nx}" cy="${ny}" r="6" fill="#151b23" stroke="${col}" stroke-width="2"/>`;
        out += `<text x="${nx + 8}" y="${ny + 3.5}" fill="#e6edf3" font-size="10" font-family="Consolas,monospace">#${idx + 1}</text>`;
        curX = nx; curY = ny;
      } else if (s.op === "drag" && s.x1 != null && s.x2 != null) {
        const x1 = sx(s.x1), y1 = sy(s.y1), x2 = sx(s.x2), y2 = sy(s.y2);
        out += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#a371f7" stroke-width="2.4" stroke-dasharray="5 3"/>`;
        out += `<circle cx="${x2}" cy="${y2}" r="6" fill="#151b23" stroke="#a371f7" stroke-width="2"/>`;
        curX = x2; curY = y2;
      } else if (s.x != null && s.y != null) {
        const px = sx(s.x), py = sy(s.y);
        out += `<circle cx="${px}" cy="${py}" r="6" fill="#151b23" stroke="#58a6ff" stroke-width="2"/>`;
        curX = px; curY = py;
      }
    });
    if (autoState.previewLine) {
      const { x1, y1, x2, y2 } = autoState.previewLine;
      out += `<line x1="${sx(x1)}" y1="${sy(y1)}" x2="${sx(x2)}" y2="${sy(y2)}" stroke="#58a6ff" stroke-width="2.5"/>`;
      out += `<circle cx="${sx(x1)}" cy="${sy(y1)}" r="4" fill="#58a6ff"/>`;
      out += `<circle cx="${sx(x2)}" cy="${sy(y2)}" r="5" fill="#fff" stroke="#58a6ff" stroke-width="2"/>`;
    }
    svg.innerHTML = out;
  }

  function renderSteps() {
    const list = $("autoStepList");
    const jsonArea = $("autoJsonArea");
    const countEl = $("autoStepCount");
    if (!list) return;
    if (countEl) countEl.textContent = t("auto.stepCount", { n: autoState.steps.length });
    if (autoState.jsonMode) {
      list.classList.add("hidden");
      jsonArea.classList.remove("hidden");
      jsonArea.value = JSON.stringify(currentWorkflow(), null, 2);
      renderCanvas();
      return;
    }
    list.classList.remove("hidden");
    jsonArea.classList.add("hidden");
    list.innerHTML = "";
    if (!autoState.steps.length) {
      list.innerHTML = `<div class="empty">${t("auto.stepsEmpty")}</div>`;
      renderCanvas();
      return;
    }
    autoState.steps.forEach((step, idx) => {
      const meta = OP_META[step.op] || { labelKey: null, color: "#8b98a9" };
      const row = document.createElement("div");
      const isActive = autoState.activeStepId === String(idx) || String(autoState.activeStepId || "").startsWith(`${idx}.`);
      row.className = `auto-step-item${isActive ? " active" : ""}`;

      const idxEl = document.createElement("span");
      idxEl.className = "auto-step-idx";
      idxEl.textContent = String(idx + 1);

      const tagEl = document.createElement("span");
      tagEl.className = "auto-step-tag";
      tagEl.style.borderColor = meta.color;
      tagEl.style.color = meta.color;
      tagEl.textContent = meta.labelKey ? t(meta.labelKey) : step.op;

      const editor = buildInlineEditor(step);

      const ops = document.createElement("div");
      ops.className = "row";
      ops.style.flexShrink = "0";
      const mkBtn = (txt, title, disabled, fn) => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "small ghost"; b.textContent = txt; b.title = title; b.disabled = disabled;
        b.addEventListener("click", fn);
        return b;
      };
      ops.append(
        mkBtn("↑", t("auto.stepUp"), idx === 0, () => { [autoState.steps[idx - 1], autoState.steps[idx]] = [autoState.steps[idx], autoState.steps[idx - 1]]; renderSteps(); }),
        mkBtn("↓", t("auto.stepDown"), idx === autoState.steps.length - 1, () => { [autoState.steps[idx + 1], autoState.steps[idx]] = [autoState.steps[idx], autoState.steps[idx + 1]]; renderSteps(); }),
        mkBtn("⧉", t("common.copy"), false, () => { autoState.steps.splice(idx + 1, 0, JSON.parse(JSON.stringify(step))); renderSteps(); }),
        mkBtn("×", t("auto.delete"), false, () => { autoState.steps.splice(idx, 1); renderSteps(); }),
      );
      row.append(idxEl, tagEl, editor, ops);
      list.appendChild(row);
    });
    renderCanvas();
  }

  function currentWorkflow() {
    const { w, h } = screenSize();
    return {
      name: $("autoName")?.value?.trim() || "手机自动化流程",
      mode: $("autoMode")?.value || "rel",
      width: w,
      height: h,
      loops: Math.max(0, Number($("autoLoops")?.value) || 0),
      steps: autoState.steps,
    };
  }

  function applyWorkflow(wf) {
    if (!wf || typeof wf !== "object") return;
    if ($("autoName")) $("autoName").value = wf.name || "手机自动化流程";
    if ($("autoMode")) $("autoMode").value = wf.mode || "rel";
    if ($("autoWidth")) $("autoWidth").value = wf.width || 1440;
    if ($("autoHeight")) $("autoHeight").value = wf.height || 3200;
    if ($("autoLoops")) $("autoLoops").value = wf.loops ?? 1;
    autoState.steps = JSON.parse(JSON.stringify(wf.steps || []));
    autoState.activeStepId = null;
    renderSteps();
  }

  function renderLibrary() {
    const sel = $("autoSavedSelect");
    if (sel) {
      sel.innerHTML = `<option value="">${t("auto.field.savedPlaceholder")}</option>`;
      for (const sc of autoState.savedScripts) {
        const opt = document.createElement("option");
        opt.value = sc.id;
        opt.textContent = `${sc.name} (${t("auto.stepsN", { n: (sc.steps || []).length })} · ${sc.mode || "rel"})`;
        sel.appendChild(opt);
      }
      if (autoState.currentId) sel.value = autoState.currentId;
    }
    const validIds = new Set(autoState.savedScripts.map((s) => s.id));
    for (const id of Array.from(autoState.selectedIds)) {
      if (!validIds.has(id)) autoState.selectedIds.delete(id);
    }
    const q = (autoState.libFilter || "").trim().toLowerCase();
    const visible = q ? autoState.savedScripts.filter((s) => (s.name || s.id || "").toLowerCase().includes(q)) : autoState.savedScripts;
    const batchBtn = $("autoBatchDel");
    if (batchBtn) {
      batchBtn.disabled = autoState.selectedIds.size === 0;
      batchBtn.textContent = t("auto.batchDelN", { n: autoState.selectedIds.size });
    }
    const selAllBtn = $("autoSelectAll");
    if (selAllBtn) {
      const allChecked = visible.length > 0 && visible.every((s) => autoState.selectedIds.has(s.id));
      selAllBtn.textContent = allChecked ? t("auto.deselectAll") : t("common.selectAll");
    }
    const grid = $("autoLibraryGrid");
    if (!grid) return;
    grid.innerHTML = "";
    if (!visible.length) {
      grid.innerHTML = `<div class="empty">${q ? t("auto.libNoMatch") : t("auto.libGridEmpty")}</div>`;
      return;
    }
    for (const sc of visible) {
      const card = document.createElement("article");
      const isChecked = autoState.selectedIds.has(sc.id);
      card.className = `auto-lib-card${autoState.currentId === sc.id ? " active" : ""}${isChecked ? " selected" : ""}`;
      const loopsTxt = sc.loops === 0 ? t("auto.loopInfinite") : t("auto.loopRounds", { n: sc.loops ?? 1 });
      const head = document.createElement("div");
      head.className = "auto-lib-head";
      const titleWrap = document.createElement("label");
      titleWrap.className = "auto-lib-check";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = isChecked;
      chk.addEventListener("change", () => {
        if (chk.checked) autoState.selectedIds.add(sc.id);
        else autoState.selectedIds.delete(sc.id);
        renderLibrary();
      });
      const strong = document.createElement("strong");
      strong.textContent = sc.name || sc.id;
      titleWrap.append(chk, strong);
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = `${sc.mode || "rel"} · ${sc.width || 1440}×${sc.height || 3200}`;
      head.append(titleWrap, tag);
      const meta = document.createElement("div");
      meta.className = "hint";
      meta.textContent = `${t("auto.stepsN", { n: (sc.steps || []).length })} · ${loopsTxt}${sc.updated_utc ? ` · ${sc.updated_utc}` : ""}`;
      card.append(head, meta);
      const actions = document.createElement("div");
      actions.className = "row auto-lib-actions";
      const mk = (txt, cls, fn) => {
        const b = document.createElement("button");
        b.type = "button"; b.className = cls; b.textContent = txt;
        b.addEventListener("click", fn);
        return b;
      };
      actions.append(
        mk(t("auto.loadEdit"), "small", () => {
          autoState.currentId = sc.id;
          autoState.jsonMode = false;
          $("autoToggleJson").textContent = t("auto.steps.jsonToggle");
          applyWorkflow(sc);
          renderLibrary();
          toast(t("auto.toast.loaded", { name: sc.name }), "ok");
        }),
        mk(t("auto.runDirect"), "small primary", async () => {
          if (state.running || state.baselineBusy || state.verifyBusy) {
            toast(t("toast.busyResume"), "bad");
            return;
          }
          try {
            autoState.currentId = sc.id;
            applyWorkflow(sc);
            renderLibrary();
            const started = await api("/api/automation/run", { port: requirePort(), ...sc });
            renderState(started);
            $("autoLiveBadge").textContent = t("auto.badge.waitTarget");
            $("autoLiveBadge").className = "badge warn";
            toast(t("auto.toast.scriptStarted", { name: sc.name }), "ok");
          } catch (err) { toast(err.message, "bad"); }
        }),
        mk(t("common.copy"), "small ghost", async () => {
          try {
            const res = await api("/api/automation/scripts/duplicate", { id: sc.id });
            autoState.savedScripts = res.scripts || [];
            renderLibrary();
            toast(t("auto.toast.duplicated", { name: res.workflow.name }), "ok");
          } catch (err) { toast(err.message, "bad"); }
        }),
        mk(t("auto.export"), "small ghost", () => {
          const blob = new Blob([JSON.stringify(sc, null, 2)], { type: "application/json;charset=utf-8" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url; a.download = `${sc.id || "workflow"}.json`; a.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        }),
        mk(t("auto.delete"), "small danger", async () => {
          if (!window.confirm(t("auto.confirm.delete", { name: sc.name }))) return;
          try {
            const res = await api("/api/automation/scripts/delete", { id: sc.id });
            if (autoState.currentId === sc.id) autoState.currentId = null;
            autoState.savedScripts = res.scripts || [];
            renderLibrary();
            toast(t("auto.toast.scriptDeleted", { name: sc.name }), "ok");
          } catch (err) { toast(err.message, "bad"); }
        }),
      );
      card.appendChild(actions);
      grid.appendChild(card);
    }
  }

  async function loadSavedScripts() {
    try {
      const data = await api("/api/automation/scripts");
      autoState.savedScripts = data.scripts || [];
      renderLibrary();
    } catch { /* ignore */ }
  }

  function syncJsonIfEditing() {
    if (!autoState.jsonMode) return true;
    try {
      applyWorkflow(JSON.parse($("autoJsonArea").value));
      return true;
    } catch (e) {
      toast(t("msg.jsonError", { msg: e.message }), "bad");
      return false;
    }
  }

  function wireCanvas() {
    const svg = $("autoCanvas");
    if (!svg) return;
    const toScreen = (ev) => {
      const rect = svg.getBoundingClientRect();
      const { w, h } = screenSize();
      const rx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      const ry = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
      return { x: Math.round(rx * w), y: Math.round(ry * h) };
    };
    let downPt = null;
    svg.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      try { svg.setPointerCapture(ev.pointerId); } catch { /* ignore */ }
      downPt = toScreen(ev);
      autoState.previewLine = { x1: downPt.x, y1: downPt.y, x2: downPt.x, y2: downPt.y };
      renderCanvas();
    });
    svg.addEventListener("pointermove", (ev) => {
      const pt = toScreen(ev);
      if (downPt) {
        autoState.previewLine = { x1: downPt.x, y1: downPt.y, x2: pt.x, y2: pt.y };
        $("autoCoordReadout").textContent = `dx=${pt.x - downPt.x}, dy=${pt.y - downPt.y}`;
        renderCanvas();
      } else {
        $("autoCoordReadout").textContent = `(${pt.x}, ${pt.y})`;
      }
    });
    svg.addEventListener("pointerup", (ev) => {
      try { svg.releasePointerCapture(ev.pointerId); } catch { /* ignore */ }
      if (!downPt) return;
      const upPt = toScreen(ev);
      const dx = upPt.x - downPt.x;
      const dy = upPt.y - downPt.y;
      const dist = Math.hypot(dx, dy);
      const mode = $("autoMode")?.value || "rel";
      const drawAct = $("autoDrawAction")?.value || "drag";
      autoState.previewLine = null;
      if (dist > 25) {
        if (mode === "rel") {
          const step = drawAct === "drag"
            ? { op: "drag_rel", button: "left", dx, dy, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }
            : { op: "move_rel", dx, dy, duration: 0.3 };
          autoState.steps.push(step);
          toast(`${t("auto.toast.added", { what: drawAct === "drag" ? t("auto.gesture.leftDrag") : t("auto.gesture.relMove") })} (dx=${dx}, dy=${dy})`, "ok");
        } else {
          const step = drawAct === "drag"
            ? { op: "drag", button: "left", x1: downPt.x, y1: downPt.y, x2: upPt.x, y2: upPt.y, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }
            : { op: "move", x: upPt.x, y: upPt.y, duration: 0.3 };
          autoState.steps.push(step);
          toast(t("auto.toast.added", { what: drawAct === "drag" ? t("auto.gesture.twoPointDrag") : t("auto.gesture.pointMove") }), "ok");
        }
      } else {
        const step = mode === "rel"
          ? { op: "click", button: "left", hold: 0.06 }
          : { op: "click", button: "left", x: upPt.x, y: upPt.y, hold: 0.06 };
        autoState.steps.push(step);
        toast(t("auto.toast.added", { what: t("auto.q.lclick") }), "ok");
      }
      downPt = null;
      renderSteps();
    });
  }

  function init() {
    if (!$("view-automation")) return;
    applyWorkflow(TEMPLATES.hold_drag);
    wireCanvas();
    loadSavedScripts();

    document.querySelectorAll(".chip-btn[data-quick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!syncJsonIfEditing()) return;
        const key = btn.dataset.quick;
        if (key === "loop_2") {
          if (!autoState.steps.length) { toast(t("auto.toast.loopNeedsSteps"), "bad"); return; }
          const slice = autoState.steps.splice(-Math.min(2, autoState.steps.length));
          autoState.steps.push({ op: "loop", count: 3, steps: slice });
          renderSteps();
          return;
        }
        const factory = QUICK_ACTIONS[key];
        if (!factory) return;
        autoState.steps.push(factory());
        renderSteps();
      });
    });

    document.querySelectorAll(".auto-res").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nw = Number(btn.dataset.w), nh = Number(btn.dataset.h);
        if ($("autoWidth")) $("autoWidth").value = nw;
        if ($("autoHeight")) $("autoHeight").value = nh;
        renderCanvas();
        toast(t("auto.toast.resSwitched", { w: nw, h: nh }), "ok");
      });
    });
    $("autoWidth")?.addEventListener("change", renderCanvas);
    $("autoHeight")?.addEventListener("change", renderCanvas);

    document.querySelectorAll(".auto-tpl").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tpl = TEMPLATES[btn.dataset.tpl];
        if (!tpl) return;
        autoState.jsonMode = false;
        $("autoToggleJson").textContent = t("auto.steps.jsonToggle");
        applyWorkflow(tpl);
        toast(t("auto.toast.tplLoaded", { name: tpl.name }), "ok");
      });
    });

    $("autoClearSteps")?.addEventListener("click", () => {
      autoState.steps = [];
      autoState.activeStepId = null;
      renderSteps();
    });
    $("autoToggleJson")?.addEventListener("click", () => {
      if (autoState.jsonMode && !syncJsonIfEditing()) return;
      autoState.jsonMode = !autoState.jsonMode;
      $("autoToggleJson").textContent = autoState.jsonMode ? t("auto.visualSteps") : t("auto.steps.jsonToggle");
      renderSteps();
    });
    $("autoSavedSelect")?.addEventListener("change", (ev) => {
      const hit = autoState.savedScripts.find((s) => s.id === ev.target.value);
      if (hit) {
        autoState.currentId = hit.id;
        autoState.jsonMode = false;
        $("autoToggleJson").textContent = t("auto.steps.jsonToggle");
        applyWorkflow(hit);
        renderLibrary();
        toast(t("auto.toast.scriptLoaded", { name: hit.name }), "ok");
      }
    });
    $("autoSaveBtn")?.addEventListener("click", async () => {
      if (!syncJsonIfEditing()) return;
      try {
        const res = await api("/api/automation/scripts", currentWorkflow());
        autoState.currentId = res.id;
        if (Array.isArray(res.scripts)) {
          autoState.savedScripts = res.scripts;
          renderLibrary();
        } else {
          await loadSavedScripts();
        }
        toast(t("auto.toast.scriptSaved", { name: res.workflow.name }), "ok");
      } catch (err) {
        toast(err.message, "bad");
      }
    });
    $("autoNewBlank")?.addEventListener("click", () => {
      autoState.currentId = null;
      autoState.jsonMode = false;
      $("autoToggleJson").textContent = t("auto.steps.jsonToggle");
      const { w, h } = screenSize();
      applyWorkflow({ name: `新建方案-${new Date().toTimeString().slice(0, 5).replace(":", "")}`, mode: $("autoMode")?.value || "rel", width: w, height: h, loops: 1, steps: [] });
      renderLibrary();
      $("autoName")?.focus();
    });
    $("autoRefreshLib")?.addEventListener("click", () => loadSavedScripts());
    $("autoLibSearch")?.addEventListener("input", (ev) => {
      autoState.libFilter = ev.target.value;
      renderLibrary();
    });
    $("autoSelectAll")?.addEventListener("click", () => {
      const q = (autoState.libFilter || "").trim().toLowerCase();
      const visible = q ? autoState.savedScripts.filter((s) => (s.name || s.id || "").toLowerCase().includes(q)) : autoState.savedScripts;
      const allChecked = visible.length > 0 && visible.every((s) => autoState.selectedIds.has(s.id));
      for (const sc of visible) {
        if (allChecked) autoState.selectedIds.delete(sc.id);
        else autoState.selectedIds.add(sc.id);
      }
      renderLibrary();
    });
    $("autoBatchDel")?.addEventListener("click", async () => {
      const ids = Array.from(autoState.selectedIds);
      if (!ids.length) return;
      if (!window.confirm(t("auto.confirm.batchDelete", { n: ids.length }))) return;
      try {
        const res = await api("/api/automation/scripts/batch_delete", { ids });
        for (const id of ids) {
          autoState.selectedIds.delete(id);
          if (autoState.currentId === id) autoState.currentId = null;
        }
        autoState.savedScripts = res.scripts || [];
        renderLibrary();
        toast(t("auto.toast.batchDeleted", { n: (res.deleted || ids).length }), "ok");
      } catch (err) {
        toast(err.message, "bad");
      }
    });
    $("autoImportBtn")?.addEventListener("click", () => $("autoImportInput")?.click());
    $("autoImportInput")?.addEventListener("change", async (ev) => {
      const file = ev.target.files?.[0];
      ev.target.value = "";
      if (!file) return;
      try {
        const parsed = JSON.parse(await file.text());
        const res = await api("/api/automation/scripts", parsed);
        autoState.currentId = res.id;
        autoState.savedScripts = res.scripts || [];
        applyWorkflow(res.workflow);
        renderLibrary();
        toast(t("auto.toast.imported", { name: res.workflow.name }), "ok");
      } catch (err) {
        toast(t("auto.toast.importFailed", { msg: err.message }), "bad");
      }
    });
    $("autoRunBtn")?.addEventListener("click", async () => {
      if (!syncJsonIfEditing()) return;
      if (state.running || state.baselineBusy || state.verifyBusy) {
        toast(t("toast.busyResume"), "bad");
        return;
      }
      try {
        const wf = currentWorkflow();
        const started = await api("/api/automation/run", { port: requirePort(), ...wf });
        renderState(started);
        $("autoLiveBadge").textContent = t("auto.badge.waitTarget");
        $("autoLiveBadge").className = "badge warn";
        toast(t("auto.toast.started", { name: wf.name, mode: wf.mode }), "ok");
      } catch (err) {
        toast(err.message, "bad");
      }
    });

    // Relabel the automation view's dynamic content when the UI language changes.
    // We re-derive from autoState (inline editors commit edits on input, so typed
    // text is never lost) and skip the step-list rebuild while the JSON editor is
    // open so the user's unsaved JSON is not clobbered.
    if (typeof window !== "undefined" && window.FD21C_I18N) {
      window.FD21C_I18N.onChange(() => {
        if (!$("view-automation")) return;
        renderLibrary();
        if (autoState.jsonMode) {
          const countEl = $("autoStepCount");
          if (countEl) countEl.textContent = t("auto.stepCount", { n: autoState.steps.length });
        } else {
          renderSteps();
        }
      });
    }
  }

  window.FDAuto = {
    onOpen() { loadSavedScripts(); renderCanvas(); },
    onEvent(type, data) {
      const badge = $("autoLiveBadge");
      if (type === "auto_start") {
        if (badge) { badge.textContent = `${t("state.running")} · ${data.name}`; badge.className = "badge ok"; }
      } else if (type === "auto_loop") {
        if (badge) { badge.textContent = t("auto.badge.round", { iter: `${data.iteration}${data.loops ? "/" + data.loops : ""}` }); badge.className = "badge ok"; }
      } else if (type === "auto_step") {
        autoState.activeStepId = String(data.step);
        renderSteps();
      } else if (type === "auto_done") {
        autoState.activeStepId = null;
        if (badge) { badge.textContent = t("auto.badge.done", { n: data.iterations }); badge.className = "badge"; }
        renderSteps();
      }
    },
  };

  if (typeof document !== "undefined") init();
})();
