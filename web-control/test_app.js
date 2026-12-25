"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  escapeHtml, formatTrace, traceClass, fuzzCellColor,
  resolveGraphNode, renderMarkdownSafe, parseUsb2ShellLeak, formatLeakHex,
  parseUsb2ShellChain,
} = require("./app.js");

test("escapeHtml neutralizes markup in graph labels", () => {
  assert.equal(escapeHtml('<img src=x onerror="alert(1)">'), "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
});

test("formatTrace includes all SETUP fields", () => {
  const text = formatTrace({ seq: 7, event: "usb.setup", bmRequestType: 0x80, bRequest: 0x06,
    wValue: 0x0100, wIndex: 0, wLength: 18 });
  assert.match(text, /#7 usb\.setup/);
  assert.match(text, /rt=80/);
  assert.match(text, /req=06/);
  assert.match(text, /v=0100/);
  assert.match(text, /l=18/);
});

test("traceClass maps errors and stalls", () => {
  assert.equal(traceClass("usb.setup"), "setup");
  assert.equal(traceClass("usb.stall"), "stall");
  assert.equal(traceClass("session.failure"), "err");
});

test("fuzzCellColor handles JS booleans for configured and host_alive", () => {
  assert.equal(fuzzCellColor(2, true), "var(--ok)");
  assert.equal(fuzzCellColor(2, false), "var(--warn)");
  assert.equal(fuzzCellColor(9, 0), "");
  assert.equal(fuzzCellColor(9, 1), "var(--bad)");
  assert.equal(fuzzCellColor(10, false), "var(--bad)");
  assert.equal(fuzzCellColor(10, true), "var(--ok)");
});

test("resolveGraphNode maps legacy mutations and creates dynamic nodes for unknown stages", () => {
  const treeIds = new Set(["device", "config", "iface0", "ep1", "string0", "string2"]);
  assert.equal(resolveGraphNode({ name: "device.bLength-1" }, treeIds), "device");
  assert.equal(resolveGraphNode({ name: "config.wTotalLength+4" }, treeIds), "config");
  assert.equal(resolveGraphNode({ name: "endpoint.wMaxPacketSize=1024" }, treeIds), "ep1");
  assert.equal(resolveGraphNode({ target: "scsi_inquiry", name: "addl_len" }, treeIds), "dyn:scsi_inquiry");
});

test("renderMarkdownSafe renders code blocks and bold while escaping raw HTML", () => {
  const html = renderMarkdownSafe("### Title\n**ok** `<script>x</script>`\n```bash\nfd21c info\n```");
  assert.match(html, /<h4>Title<\/h4>/);
  assert.match(html, /<strong>ok<\/strong>/);
  assert.match(html, /&lt;script&gt;x&lt;\/script&gt;/);
  assert.match(html, /<pre><code>fd21c info<\/code><\/pre>/);
});

test("parseUsb2ShellLeak understands leak, pointer, canary and lifecycle lines", () => {
  assert.deepEqual(parseUsb2ShellLeak("[USB2SHELL] LEAK64 00112233"),
    { type: "leak", hex: "00112233" });
  assert.deepEqual(parseUsb2ShellLeak("[USB2SHELL] PTR 13 0xFFFF8000800939B0"),
    { type: "ptr", offset: 13, value: "0xffff8000800939b0" });
  assert.deepEqual(parseUsb2ShellLeak("[USB2SHELL] CANARY 5 0x7FBB80CCF1E2F900"),
    { type: "canary", offset: 5, value: "0x7fbb80ccf1e2f900" });
  assert.deepEqual(parseUsb2ShellLeak("[USB2SHELL] device connected: 1209:0001 UAS"),
    { type: "start" });
  assert.deepEqual(parseUsb2ShellLeak("[USB2SHELL] LEAK_DONE"), { type: "done" });
  assert.equal(parseUsb2ShellLeak("[init] insmod uas ok"), null);
});

test("formatLeakHex renders 16-byte rows with ascii column", () => {
  const text = formatLeakHex("000102030405060708090a0b0c0d0e0f" + "20".repeat(0));
  assert.match(text, /^0000  00 01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f/);
  assert.match(text, /\|\.\.\.\.\.\.\.\.\.\.\.\.\.\.\.\.\|/);
  const short = formatLeakHex("4142");
  assert.ok(short.startsWith("0000  41 42"));
  assert.ok(short.endsWith("|AB|"));
});

test("parseUsb2ShellChain parses stages, notes and stack slots", () => {
  assert.deepEqual(parseUsb2ShellChain("[USB2SHELL-CHAIN] STAGE kaslr ok slide=0x200000"),
    { type: "stage", stage: "kaslr", status: "ok", detail: "slide=0x200000" });
  assert.deepEqual(parseUsb2ShellChain("[USB2SHELL-CHAIN] NOTE fill calib.json"),
    { type: "note", text: "fill calib.json" });
  assert.deepEqual(parseUsb2ShellChain("[USB2SHELL-CHAIN] SLOT buf+88 0xfff0000003aae000"),
    { type: "slot", offset: 88, value: "0xfff0000003aae000" });
  assert.deepEqual(parseUsb2ShellChain("[USB2SHELL-CHAIN] TEXT +13 0xffffa2b1e597f510"),
    { type: "text", offset: 13, value: "0xffffa2b1e597f510" });
  assert.equal(parseUsb2ShellChain("[init] insmod uas ok"), null);
});

test("renderMarkdownSafe renders GFM pipe tables as real tables", () => {
  const md = "| Metric | Value |\n|---|---|\n| cases | 3 |\n| `pass` | **1** |";
  const html = renderMarkdownSafe(md);
  assert.match(html, /<table><thead><tr><th>Metric<\/th><th>Value<\/th><\/tr><\/thead>/);
  assert.match(html, /<tbody><tr><td>cases<\/td><td>3<\/td><\/tr>/);
  assert.match(html, /<td><code>pass<\/code><\/td><td><strong>1<\/strong><\/td>/);
  assert.doesNotMatch(html, /\|/, "pipe characters should be consumed into the table");
});

test("no data-i18n element wraps a form control in index.html", () => {
  // i18n.js applies data-i18n via node.textContent = ..., which deletes child
  // nodes. A <label data-i18n="k">文字<select id="x">...</select></label> therefore
  // loses its control at load, so $("x") becomes null and the Fuzz/Automation
  // buttons silently stop working. Keep the translatable text in a child <span>.
  const fs = require("node:fs");
  const path = require("node:path");
  const html = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
  const offenders = [...html.matchAll(/data-i18n="([^"]*)"[^>]*>[^<]*<(input|select|textarea)/g)]
    .map((m) => m[1]);
  assert.deepEqual(offenders, [],
    "data-i18n must not sit on an element that wraps a form control; wrap the text in a <span data-i18n> instead");
});

test("SSE status badge is driven by connection state, not static i18n", () => {
  // DOMContentLoaded calls i18n applyStatic() after EventSource.onopen has set
  // the badge to "connected". A data-i18n on #sseStatus would put it back to
  // "connecting" even though the stream is open. It must stay attribute-free
  // and be repainted by connectEvents()/i18n.onChange instead.
  const fs = require("node:fs");
  const path = require("node:path");
  const html = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
  assert.match(html, /id="sseStatus"[^>]*>连接中…<\/span>/);
  assert.doesNotMatch(html, /id="sseStatus"[^>]*data-i18n=/);
});
