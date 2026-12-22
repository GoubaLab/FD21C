#!/usr/bin/env python3
"""Build a zero-dependency ReadTheDocs-themed static HTML preview from docs-site/*.md."""

import html
import json
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parent
PREVIEW = DOCS / "preview"
PREVIEW.mkdir(parents=True, exist_ok=True)

PAGE_SPECS = [
    ("index", "index.md", "概览", "FD21C RevC4.6 文档首页"),
    ("hardware", "getting_started/hardware.md", "新手入门", "硬件概览与双口接线"),
    ("setup", "getting_started/setup.md", "新手入门", "环境启动与固件更新"),
    ("quickstart", "getting_started/quickstart.md", "新手入门", "5 分钟快速上手"),
    ("web_console", "guides/web_console.md", "使用指南", "Web 控制台全指南"),
    ("device_emulation", "guides/device_emulation.md", "使用指南", "USB 设备仿真与开发"),
    ("usb_fuzzing", "guides/usb_fuzzing.md", "使用指南", "USB 协议 Fuzz 工作台"),
    ("usbproxy", "guides/usbproxy.md", "使用指南", "USBProxy 与旧版兼容"),
    ("writing_scripts", "developer/writing_scripts.md", "开发指南", "编写自定义 USB 设备脚本"),
    ("hid_and_automation", "developer/hid_and_automation.md", "开发指南", "HID 键鼠与自动化编排开发"),
    ("web_and_fuzz_extension", "developer/web_and_fuzz_extension.md", "开发指南", "接入 Web 控制台与扩展 Fuzz"),
    ("cli_and_api", "reference/cli_and_api.md", "技术参考", "CLI 命令与本地 HTTP/SSE API"),
    ("protocol_and_faq", "reference/protocol_and_faq.md", "技术参考", "硬件边界、控制协议与 FAQ"),
]


def md_to_html(md_text: str) -> str:
    text = re.sub(r"```\{toctree\}[\s\S]*?```", "", md_text)
    code_blocks = []

    def stash_code(m):
        lang = m.group(1) or "text"
        code = html.escape(m.group(2).rstrip("\n"))
        idx = len(code_blocks)
        code_blocks.append(
            f'<div class="code-wrap"><div class="code-bar"><span>{html.escape(lang)}</span>'
            f'<button type="button" class="copy-btn" onclick="copyCode(this)">复制</button></div>'
            f"<pre><code>{code}</code></pre></div>"
        )
        return f"@@CODE_{idx}@@"

    text = re.sub(r"```([a-zA-Z0-9_-]*)\n([\s\S]*?)```", stash_code, text)

    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)

        def repl_link(m):
            label, href = m.group(1), m.group(2)
            if href.startswith("http"):
                return f'<a href="{href}" target="_blank" rel="noopener">{label}</a>'
            slug = Path(href).stem
            return f'<a href="#{slug}" onclick="showPage(\'{slug}\');return false;">{label}</a>'

        return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, s)

    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if re.fullmatch(r"@@CODE_\d+@@", stripped):
            out.append(code_blocks[int(stripped[7:-2])])
            i += 1
            continue
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{inline(hm.group(2))}</h{lvl}>")
            i += 1
            continue
        if stripped.startswith(">"):
            bq = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                bq.append(lines[i].strip().lstrip(">").strip())
                i += 1
            body_html = "<br>".join(inline(x) for x in bq)
            kind = "admonition-warn" if ("注意" in bq[0] or "警告" in bq[0]) else "admonition-note"
            title = "注意" if kind == "admonition-warn" else "提示"
            out.append(
                f'<div class="admonition {kind}"><div class="admonition-title">{title}</div>'
                f'<div class="admonition-body">{body_html}</div></div>'
            )
            continue
        if "|" in stripped and i + 1 < len(lines) and re.match(r"^\|?[\s:-]+\|[\s|:-]+$", lines[i + 1].strip()):
            hdr = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            ths = "".join(f"<th>{inline(c)}</th>" for c in hdr)
            trs = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows)
            out.append(f'<div class="tbl-wrap"><table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></div>')
            continue
        if re.match(r"^[-*]\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(it)}</li>" for it in items) + "</ul>")
            continue
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]))
                i += 1
            out.append("<ol>" + "".join(f"<li>{inline(it)}</li>" for it in items) + "</ol>")
            continue
        out.append(f"<p>{inline(stripped)}</p>")
        i += 1
    return "\n".join(out)


def main():
    rendered = []
    for pid, rel, group, title in PAGE_SPECS:
        md_text = (DOCS / rel).read_text(encoding="utf-8")
        rendered.append({
            "id": pid,
            "group": group,
            "title": title,
            "html": md_to_html(md_text),
            "plain": re.sub(r"[#`*>\[\]()|]", " ", md_text).lower(),
        })

    groups = []
    for p in rendered:
        if not groups or groups[-1]["name"] != p["group"]:
            groups.append({"name": p["group"], "items": []})
        groups[-1]["items"].append(p)

    nav_html = []
    for g in groups:
        nav_html.append(f'<div class="nav-caption">{html.escape(g["name"])}</div>')
        for it in g["items"]:
            nav_html.append(
                f'<a href="#{it["id"]}" class="nav-link" data-page="{it["id"]}" '
                f'onclick="showPage(\'{it["id"]}\');return false;">{html.escape(it["title"])}</a>'
            )

    page_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FD21C RevC4.6 Documentation — Read the Docs</title>
<style>
  :root {{ --rtd-blue:#2980B9; --rtd-sidebar:#343131; --rtd-hover:#4E4A4A; --rtd-text:#404040; --rtd-muted:#777; --rtd-bg:#FCFCFC; --rtd-border:#E1E4E5; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font:15px/1.65 "Lato","Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; color:var(--rtd-text); background:var(--rtd-bg); display:flex; min-height:100vh; }}
  .rtd-sidebar {{ width:300px; flex-shrink:0; background:var(--rtd-sidebar); color:#D9D9D9; position:fixed; top:0; bottom:0; left:0; overflow-y:auto; display:flex; flex-direction:column; }}
  .rtd-brand {{ background:var(--rtd-blue); padding:18px 20px 16px; text-align:center; }}
  .rtd-brand h1 {{ margin:0; font-size:18px; color:#fff; font-weight:700; }}
  .rtd-brand .ver {{ font-size:12px; color:rgba(255,255,255,.85); margin:4px 0 12px; }}
  .rtd-search {{ width:100%; border:0; border-radius:50px; padding:7px 14px; font-size:13px; color:#333; outline:none; }}
  .rtd-nav {{ padding:12px 0 24px; flex:1; }}
  .nav-caption {{ padding:14px 20px 6px; font-size:11px; font-weight:700; letter-spacing:.08em; color:#55A5D9; }}
  .nav-link {{ display:block; padding:7px 20px; color:#D9D9D9; text-decoration:none; font-size:14px; border-left:3px solid transparent; }}
  .nav-link:hover {{ background:var(--rtd-hover); color:#fff; }}
  .nav-link.active {{ background:#FCFCFC; color:#222; font-weight:700; border-left-color:var(--rtd-blue); }}
  .rtd-main {{ margin-left:300px; flex:1; min-width:0; padding:28px 48px 56px; max-width:980px; }}
  .crumbs {{ font-size:13px; color:var(--rtd-muted); padding-bottom:14px; border-bottom:1px solid var(--rtd-border); margin-bottom:24px; display:flex; justify-content:space-between; }}
  .crumbs a {{ color:var(--rtd-blue); text-decoration:none; }}
  .rtd-content h1 {{ font-size:28px; margin:0 0 18px; color:#222; }}
  .rtd-content h2 {{ font-size:21px; margin:28px 0 12px; padding-bottom:6px; border-bottom:1px solid var(--rtd-border); color:#222; }}
  .rtd-content h3 {{ font-size:17px; margin:22px 0 8px; color:#222; }}
  .rtd-content p {{ margin:0 0 14px; }}
  .rtd-content a {{ color:var(--rtd-blue); text-decoration:none; }}
  .rtd-content a:hover {{ text-decoration:underline; }}
  .rtd-content ul,.rtd-content ol {{ margin:0 0 16px; padding-left:24px; }}
  .rtd-content li {{ margin:5px 0; }}
  .rtd-content code {{ background:#F0F2F4; border:1px solid #E1E4E5; border-radius:3px; padding:1px 5px; font:13px/1.4 Consolas,Menlo,monospace; color:#C7254E; }}
  .code-wrap {{ margin:14px 0 18px; border:1px solid #E1E4E5; border-radius:4px; overflow:hidden; background:#F8F8F8; }}
  .code-bar {{ display:flex; justify-content:space-between; align-items:center; padding:4px 12px; background:#ECEFF1; border-bottom:1px solid #E1E4E5; font:11px Consolas,monospace; color:#555; }}
  .copy-btn {{ border:1px solid #CBD2D9; background:#fff; color:#333; border-radius:3px; padding:2px 8px; font-size:11px; cursor:pointer; }}
  .code-wrap pre {{ margin:0; padding:12px 14px; overflow-x:auto; font:13px/1.55 Consolas,Menlo,monospace; color:#24292E; }}
  .code-wrap pre code {{ background:none; border:0; padding:0; color:inherit; }}
  .admonition {{ margin:16px 0 18px; border-radius:3px; overflow:hidden; }}
  .admonition-title {{ padding:6px 12px; font-weight:700; font-size:14px; color:#fff; }}
  .admonition-body {{ padding:11px 14px; font-size:14px; }}
  .admonition-note {{ background:#E7F2FA; }} .admonition-note .admonition-title {{ background:#6AB0DE; }}
  .admonition-warn {{ background:#FFEDCC; }} .admonition-warn .admonition-title {{ background:#F0B37E; }}
  .tbl-wrap {{ overflow-x:auto; margin:14px 0 20px; }}
  table {{ width:100%; border-collapse:collapse; font-size:14px; }}
  th,td {{ border:1px solid var(--rtd-border); padding:8px 11px; text-align:left; vertical-align:top; }}
  th {{ background:#F3F6F6; font-weight:700; }} tr:nth-child(even) td {{ background:#FAFAFA; }}
  .pager {{ display:flex; justify-content:space-between; margin-top:40px; padding-top:20px; border-top:1px solid var(--rtd-border); }}
  .pager button {{ border:1px solid #CCC; background:#F3F6F6; color:#333; padding:8px 16px; border-radius:3px; font-size:13px; cursor:pointer; }}
  .pager button:disabled {{ opacity:.4; cursor:default; }}
  .search-results {{ background:#fff; border:1px solid var(--rtd-border); border-radius:4px; padding:16px 20px; margin-bottom:20px; }}
  .search-hit {{ padding:8px 0; border-bottom:1px solid #EEE; }} .search-hit:last-child {{ border-bottom:0; }}
  .rtd-foot {{ margin-top:28px; font-size:12px; color:#888; }}
  @media (max-width:860px) {{ body {{ flex-direction:column; }} .rtd-sidebar {{ position:static; width:100%; height:auto; }} .rtd-main {{ margin-left:0; padding:20px 18px 40px; }} }}
</style>
</head>
<body>
  <aside class="rtd-sidebar">
    <div class="rtd-brand">
      <h1>FD21C RevC4.6</h1>
      <div class="ver">FW 0.6.0 · ReadTheDocs</div>
      <input id="searchBox" class="rtd-search" type="search" placeholder="搜索文档…" aria-label="搜索文档">
    </div>
    <nav class="rtd-nav">{"".join(nav_html)}</nav>
  </aside>
  <main class="rtd-main">
    <div class="crumbs"><div><a href="#index" onclick="showPage('index');return false;">Docs</a> » <span id="crumbTitle">首页</span></div><span>FD21C RevC4.6</span></div>
    <div id="searchBoxResults" class="search-results" hidden></div>
    <article id="docContent" class="rtd-content"></article>
    <div class="pager"><button id="prevBtn" type="button">← 上一页</button><button id="nextBtn" type="button">下一页 →</button></div>
    <footer class="rtd-foot">© 2026 FD21C RevC4.6 · Sphinx / ReadTheDocs Ready (.readthedocs.yaml + docs-site/)</footer>
  </main>
<script>
const PAGES = {json.dumps(rendered, ensure_ascii=False)};
let currentIdx = 0;
function showPage(id) {{
  const idx = PAGES.findIndex((p) => p.id === id);
  currentIdx = idx >= 0 ? idx : 0;
  const page = PAGES[currentIdx];
  document.getElementById("searchBoxResults").hidden = true;
  document.getElementById("docContent").innerHTML = page.html;
  document.getElementById("crumbTitle").textContent = page.title;
  document.querySelectorAll(".nav-link").forEach((a) => a.classList.toggle("active", a.dataset.page === page.id));
  const prev = document.getElementById("prevBtn"), next = document.getElementById("nextBtn");
  prev.disabled = currentIdx === 0; next.disabled = currentIdx === PAGES.length - 1;
  prev.textContent = currentIdx > 0 ? `← ${{PAGES[currentIdx - 1].title}}` : "← 上一页";
  next.textContent = currentIdx < PAGES.length - 1 ? `${{PAGES[currentIdx + 1].title}} →` : "下一页 →";
  if (location.hash !== `#${{page.id}}`) history.replaceState(null, "", `#${{page.id}}`);
  window.scrollTo(0, 0);
}}
document.getElementById("prevBtn").onclick = () => {{ if (currentIdx > 0) showPage(PAGES[currentIdx - 1].id); }};
document.getElementById("nextBtn").onclick = () => {{ if (currentIdx < PAGES.length - 1) showPage(PAGES[currentIdx + 1].id); }};
document.getElementById("searchBox").addEventListener("input", (e) => {{
  const q = e.target.value.trim().toLowerCase();
  const box = document.getElementById("searchBoxResults");
  if (!q) {{ box.hidden = true; return; }}
  const hits = PAGES.filter((p) => p.title.toLowerCase().includes(q) || p.plain.includes(q));
  box.hidden = false;
  box.innerHTML = hits.length
    ? `<strong>找到 ${{hits.length}} 篇相关文档：</strong>` + hits.map((p) => `<div class="search-hit"><a href="#${{p.id}}" onclick="showPage('${{p.id}}');return false;"><strong>${{p.title}}</strong></a> <span style="color:#888;font-size:12px;">(${{p.group}})</span></div>`).join("")
    : `<strong>未找到包含 “${{q}}” 的文档。</strong>`;
}});
function copyCode(btn) {{
  const code = btn.closest(".code-wrap").querySelector("code").textContent;
  navigator.clipboard?.writeText(code).then(() => {{ btn.textContent = "已复制"; setTimeout(() => btn.textContent = "复制", 1500); }});
}}
window.addEventListener("hashchange", () => showPage(location.hash.slice(1) || "index"));
showPage(location.hash.slice(1) || "index");
</script>
</body>
</html>
"""
    (PREVIEW / "index.html").write_text(page_html, encoding="utf-8")
    print("PREVIEW_BUILT:", PREVIEW / "index.html", len(page_html), "bytes")


if __name__ == "__main__":
    main()
