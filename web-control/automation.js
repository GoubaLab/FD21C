"use strict";

(() => {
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

  const OP_META = {
    click: { label: "单击", color: "#58a6ff" },
    double_click: { label: "双击", color: "#58a6ff" },
    hold_click: { label: "长按", color: "#d29922" },
    mouse_down: { label: "按下", color: "#d29922" },
    mouse_up: { label: "松开", color: "#8b98a9" },
    move: { label: "定点移", color: "#3fb950" },
    move_rel: { label: "相对移", color: "#3fb950" },
    drag: { label: "两点拖", color: "#a371f7" },
    drag_rel: { label: "拖拽", color: "#a371f7" },
    scroll: { label: "滚轮", color: "#39c5cf" },
    type: { label: "输入", color: "#f778ba" },
    key: { label: "按键", color: "#f778ba" },
    wait: { label: "等待", color: "#8b98a9" },
    loop: { label: "循环", color: "#f0883e" },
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
    const btnOpts = [["left", "左键"], ["right", "右键"], ["middle", "中键"]];

    if (step.op === "click" || step.op === "double_click") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText(step.op === "double_click" ? "双击" : "单击"),
      );
      if (step.x != null && step.y != null) {
        wrap.append(makeText("@ X"), makeNumInput(step.x, 1, 60, (v) => { step.x = v; }), makeText("Y"), makeNumInput(step.y, 1, 60, (v) => { step.y = v; }));
      }
    } else if (step.op === "hold_click") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText("按住"),
        makeNumInput(step.duration ?? 2.0, 0.1, 58, (v) => { step.duration = Math.max(0.05, v); }),
        makeText("秒后松开"),
      );
    } else if (step.op === "mouse_down") {
      wrap.append(makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }), makeText("按下不放"));
    } else if (step.op === "mouse_up") {
      wrap.append(makeText("松开"), makeSelect([["all", "全部按键"], ...btnOpts], step.button || "all", (v) => { step.button = v; }));
    } else if (step.op === "move_rel") {
      wrap.append(
        makeText("偏移 dx"), makeNumInput(step.dx ?? 0, 10, 62, (v) => { step.dx = v; }),
        makeText("dy"), makeNumInput(step.dy ?? 200, 10, 62, (v) => { step.dy = v; }),
        makeText("耗时"), makeNumInput(step.duration ?? 0.25, 0.05, 54, (v) => { step.duration = Math.max(0, v); }), makeText("s"),
      );
    } else if (step.op === "drag_rel") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText("拖 dx"), makeNumInput(step.dx ?? 0, 10, 60, (v) => { step.dx = v; }),
        makeText("dy"), makeNumInput(step.dy ?? 260, 10, 60, (v) => { step.dy = v; }),
        makeText("耗时"), makeNumInput(step.duration ?? 0.5, 0.1, 52, (v) => { step.duration = Math.max(0.1, v); }), makeText("s"),
      );
    } else if (step.op === "move") {
      wrap.append(
        makeText("移到 X"), makeNumInput(step.x ?? 0, 10, 62, (v) => { step.x = v; }),
        makeText("Y"), makeNumInput(step.y ?? 0, 10, 62, (v) => { step.y = v; }),
        makeText("耗时"), makeNumInput(step.duration ?? 0.3, 0.05, 52, (v) => { step.duration = Math.max(0, v); }), makeText("s"),
      );
    } else if (step.op === "drag") {
      wrap.append(
        makeSelect(btnOpts, step.button || "left", (v) => { step.button = v; }),
        makeText("从"), makeNumInput(step.x1 ?? 0, 10, 56, (v) => { step.x1 = v; }), makeNumInput(step.y1 ?? 0, 10, 56, (v) => { step.y1 = v; }),
        makeText("→"), makeNumInput(step.x2 ?? 0, 10, 56, (v) => { step.x2 = v; }), makeNumInput(step.y2 ?? 0, 10, 56, (v) => { step.y2 = v; }),
      );
    } else if (step.op === "scroll") {
      const dir = (step.delta ?? -5) < 0 ? "-1" : "1";
      const ticks = Math.abs(step.delta ?? 5) || 1;
      const syncScroll = (d, t) => { step.delta = Number(d) * Math.max(1, Number(t)); step.steps = Math.max(1, Number(t)); };
      wrap.append(
        makeText("滚轮"),
        makeSelect([["-1", "向下"], ["1", "向上"]], dir, (d) => syncScroll(d, Math.abs(step.delta || 5))),
        makeNumInput(ticks, 1, 52, (t) => syncScroll((step.delta ?? -5) < 0 ? -1 : 1, t)),
        makeText("格"),
      );
    } else if (step.op === "type") {
      const inp = document.createElement("input");
      inp.type = "text"; inp.className = "inline-text"; inp.value = step.text || "";
      inp.addEventListener("input", () => { step.text = inp.value; });
      wrap.append(makeText("输入"), inp);
    } else if (step.op === "key") {
      const inp = document.createElement("input");
      inp.type = "text"; inp.className = "inline-text"; inp.style.width = "110px"; inp.value = step.combo || "enter";
      inp.addEventListener("input", () => { step.combo = inp.value; });
      wrap.append(makeText("按键"), inp);
    } else if (step.op === "wait") {
      if (step.min != null && step.max != null) {
        wrap.append(
          makeText("随机停"),
          makeNumInput(step.min, 0.1, 54, (v) => { step.min = Math.max(0.05, v); }),
          makeText("~"),
          makeNumInput(step.max, 0.1, 54, (v) => { step.max = Math.max(0.05, v); }),
          makeText("秒"),
        );
      } else {
        wrap.append(
          makeText("停"),
          makeNumInput(step.seconds ?? 1.0, 0.1, 58, (v) => { step.seconds = Math.max(0.05, v); }),
          makeText("秒"),
        );
      }
    } else if (step.op === "loop") {
      wrap.append(
        makeText("循环"),
        makeNumInput(step.count ?? 3, 1, 54, (v) => { step.count = Math.max(0, v); }),
        makeText(`次（含 ${(step.steps || []).length} 步，0=无限）`),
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
    if (countEl) countEl.textContent = `共 ${autoState.steps.length} 步 · 直接改数字即可实时生效`;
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
      list.innerHTML = '<div class="empty">点左侧任意积木按钮，或在手势画板划一下，步骤会立刻出现在这里。</div>';
      renderCanvas();
      return;
    }
    autoState.steps.forEach((step, idx) => {
      const meta = OP_META[step.op] || { label: step.op, color: "#8b98a9" };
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
      tagEl.textContent = meta.label;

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
        mkBtn("↑", "上移", idx === 0, () => { [autoState.steps[idx - 1], autoState.steps[idx]] = [autoState.steps[idx], autoState.steps[idx - 1]]; renderSteps(); }),
        mkBtn("↓", "下移", idx === autoState.steps.length - 1, () => { [autoState.steps[idx + 1], autoState.steps[idx]] = [autoState.steps[idx], autoState.steps[idx + 1]]; renderSteps(); }),
        mkBtn("⧉", "复制", false, () => { autoState.steps.splice(idx + 1, 0, JSON.parse(JSON.stringify(step))); renderSteps(); }),
        mkBtn("×", "删除", false, () => { autoState.steps.splice(idx, 1); renderSteps(); }),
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
      sel.innerHTML = '<option value="">— 选择已保存方案 —</option>';
      for (const sc of autoState.savedScripts) {
        const opt = document.createElement("option");
        opt.value = sc.id;
        opt.textContent = `${sc.name} (${(sc.steps || []).length} 步 · ${sc.mode || "rel"})`;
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
      batchBtn.textContent = `删除选中 (${autoState.selectedIds.size})`;
    }
    const selAllBtn = $("autoSelectAll");
    if (selAllBtn) {
      const allChecked = visible.length > 0 && visible.every((s) => autoState.selectedIds.has(s.id));
      selAllBtn.textContent = allChecked ? "取消全选" : "全选";
    }
    const grid = $("autoLibraryGrid");
    if (!grid) return;
    grid.innerHTML = "";
    if (!visible.length) {
      grid.innerHTML = `<div class="empty">${q ? "没有匹配的方案。" : "还没有保存的方案；编排好步骤后点上方「保存方案」即可加入方案库。"}</div>`;
      return;
    }
    for (const sc of visible) {
      const card = document.createElement("article");
      const isChecked = autoState.selectedIds.has(sc.id);
      card.className = `auto-lib-card${autoState.currentId === sc.id ? " active" : ""}${isChecked ? " selected" : ""}`;
      const loopsTxt = sc.loops === 0 ? "无限循环" : `${sc.loops ?? 1} 轮`;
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
      meta.textContent = `${(sc.steps || []).length} 步 · ${loopsTxt}${sc.updated_utc ? ` · ${sc.updated_utc}` : ""}`;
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
        mk("载入编辑", "small", () => {
          autoState.currentId = sc.id;
          autoState.jsonMode = false;
          $("autoToggleJson").textContent = "JSON 源码";
          applyWorkflow(sc);
          renderLibrary();
          toast(`已载入：${sc.name}`, "ok");
        }),
        mk("直接运行", "small primary", async () => {
          if (state.running || state.baselineBusy || state.verifyBusy) {
            toast("当前有任务占用 CONTROL，请先停止任务", "bad");
            return;
          }
          try {
            autoState.currentId = sc.id;
            applyWorkflow(sc);
            renderLibrary();
            const started = await api("/api/automation/run", { port: requirePort(), ...sc });
            renderState(started);
            $("autoLiveBadge").textContent = "等待 TARGET 枚举…";
            $("autoLiveBadge").className = "badge warn";
            toast(`已启动方案：${sc.name}`, "ok");
          } catch (err) { toast(err.message, "bad"); }
        }),
        mk("复制", "small ghost", async () => {
          try {
            const res = await api("/api/automation/scripts/duplicate", { id: sc.id });
            autoState.savedScripts = res.scripts || [];
            renderLibrary();
            toast(`已复制：${res.workflow.name}`, "ok");
          } catch (err) { toast(err.message, "bad"); }
        }),
        mk("导出", "small ghost", () => {
          const blob = new Blob([JSON.stringify(sc, null, 2)], { type: "application/json;charset=utf-8" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url; a.download = `${sc.id || "workflow"}.json`; a.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        }),
        mk("删除", "small danger", async () => {
          try {
            const res = await api("/api/automation/scripts/delete", { id: sc.id });
            if (autoState.currentId === sc.id) autoState.currentId = null;
            autoState.savedScripts = res.scripts || [];
            renderLibrary();
            toast(`已删除方案：${sc.name}`, "ok");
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
      toast(`JSON 格式错误：${e.message}`, "bad");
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
          toast(`已加入：${drawAct === "drag" ? "左键拖拽" : "相对移动"} (dx=${dx}, dy=${dy})`, "ok");
        } else {
          const step = drawAct === "drag"
            ? { op: "drag", button: "left", x1: downPt.x, y1: downPt.y, x2: upPt.x, y2: upPt.y, duration: 0.5, hold_before: 0.1, hold_after: 0.1 }
            : { op: "move", x: upPt.x, y: upPt.y, duration: 0.3 };
          autoState.steps.push(step);
          toast(`已加入：${drawAct === "drag" ? "两点拖拽" : "定点移动"}`, "ok");
        }
      } else {
        const step = mode === "rel"
          ? { op: "click", button: "left", hold: 0.06 }
          : { op: "click", button: "left", x: upPt.x, y: upPt.y, hold: 0.06 };
        autoState.steps.push(step);
        toast("已加入：左键单击", "ok");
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
          if (!autoState.steps.length) { toast("先点几个动作积木，再打包循环", "bad"); return; }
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
        toast(`分辨率已切换：${nw} × ${nh}`, "ok");
      });
    });
    $("autoWidth")?.addEventListener("change", renderCanvas);
    $("autoHeight")?.addEventListener("change", renderCanvas);

    document.querySelectorAll(".auto-tpl").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tpl = TEMPLATES[btn.dataset.tpl];
        if (!tpl) return;
        autoState.jsonMode = false;
        $("autoToggleJson").textContent = "JSON 源码";
        applyWorkflow(tpl);
        toast(`已加载模板：${tpl.name}`, "ok");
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
      $("autoToggleJson").textContent = autoState.jsonMode ? "可视化步骤" : "JSON 源码";
      renderSteps();
    });
    $("autoSavedSelect")?.addEventListener("change", (ev) => {
      const hit = autoState.savedScripts.find((s) => s.id === ev.target.value);
      if (hit) {
        autoState.currentId = hit.id;
        autoState.jsonMode = false;
        $("autoToggleJson").textContent = "JSON 源码";
        applyWorkflow(hit);
        renderLibrary();
        toast(`已载入方案：${hit.name}`, "ok");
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
        toast(`方案已保存：${res.workflow.name}`, "ok");
      } catch (err) {
        toast(err.message, "bad");
      }
    });
    $("autoNewBlank")?.addEventListener("click", () => {
      autoState.currentId = null;
      autoState.jsonMode = false;
      $("autoToggleJson").textContent = "JSON 源码";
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
      if (!window.confirm(`确定删除选中的 ${ids.length} 个方案吗？此操作不可撤销。`)) return;
      try {
        const res = await api("/api/automation/scripts/batch_delete", { ids });
        for (const id of ids) {
          autoState.selectedIds.delete(id);
          if (autoState.currentId === id) autoState.currentId = null;
        }
        autoState.savedScripts = res.scripts || [];
        renderLibrary();
        toast(`已批量删除 ${(res.deleted || ids).length} 个方案`, "ok");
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
        toast(`已导入并保存方案：${res.workflow.name}`, "ok");
      } catch (err) {
        toast(`导入失败：${err.message}`, "bad");
      }
    });
    $("autoRunBtn")?.addEventListener("click", async () => {
      if (!syncJsonIfEditing()) return;
      if (state.running || state.baselineBusy || state.verifyBusy) {
        toast("当前有任务占用 CONTROL，请先停止任务", "bad");
        return;
      }
      try {
        const wf = currentWorkflow();
        const started = await api("/api/automation/run", { port: requirePort(), ...wf });
        renderState(started);
        $("autoLiveBadge").textContent = "等待 TARGET 枚举…";
        $("autoLiveBadge").className = "badge warn";
        toast(`已启动：${wf.name}（${wf.mode} 模式）`, "ok");
      } catch (err) {
        toast(err.message, "bad");
      }
    });
  }

  window.FDAuto = {
    onOpen() { loadSavedScripts(); renderCanvas(); },
    onEvent(type, data) {
      const badge = $("autoLiveBadge");
      if (type === "auto_start") {
        if (badge) { badge.textContent = `运行中 · ${data.name}`; badge.className = "badge ok"; }
      } else if (type === "auto_loop") {
        if (badge) { badge.textContent = `第 ${data.iteration}${data.loops ? "/" + data.loops : ""} 轮`; badge.className = "badge ok"; }
      } else if (type === "auto_step") {
        autoState.activeStepId = String(data.step);
        renderSteps();
      } else if (type === "auto_done") {
        autoState.activeStepId = null;
        if (badge) { badge.textContent = `已完成 (${data.iterations} 轮)`; badge.className = "badge"; }
        renderSteps();
      }
    },
  };

  if (typeof document !== "undefined") init();
})();
