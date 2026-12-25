#!/usr/bin/env python3
"""Generate Kitty-style structured project reports (report.md + report.json) from a fuzz run.

Always produces a complete executive summary, coverage breakdown, latency stats,
and per-case evidence regardless of whether any crash was detected.

The Markdown report is bilingual: pass --lang zh (default) or --lang en. The
report.json payload stays language-neutral so the web console can render it in
either language on the fly; only `verdict_label` is localized for the Markdown.

Usage: python scripts/fuzz_report.py [--out fuzz-results/<run>] [--report path.md] [--lang zh|en]
"""

import argparse
import json
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Host-side failure signatures, keyed by the identifier recorded in crashes.json.
SIGNATURES = {
    "zh": {
        "power-loss": "TARGET VBUS 掉电（主机关机 / 断供电）",
        "host-suspended": "目标主机端口休眠 / 疑似息屏（setups=0 且仅收到 usb.suspend，变异包未发出，不计为 Crash）",
        "no-enumeration": "主机全程未发起枚举",
        "reset-loop": "总线复位 >= 4 次（主机重试循环）",
        "silent-after-reset": "复位 / 挂起后 >2s 无总线活动（主机停摆）",
        "probe-dead": "已知良好基线探针无法枚举（主机存活监测失败）",
        "usb2shell-leak": "usb2shell 信息泄露标记（主机侧内存泄露 / 指针回传）",
    },
    "en": {
        "power-loss": "TARGET VBUS lost (host powered off or stopped supplying power)",
        "host-suspended": "Host port suspended / screen likely off (setups=0 with only usb.suspend; no mutated packet was sent, so this is not counted as a crash)",
        "no-enumeration": "Host never started enumeration",
        "reset-loop": "Bus reset >= 4 times (host retry loop)",
        "silent-after-reset": "No bus activity for >2s after reset/suspend (host wedged)",
        "probe-dead": "Known-good baseline probe can no longer enumerate (host liveness check failed)",
        "usb2shell-leak": "usb2shell info-leak marker (host-side memory leak / pointer disclosure)",
    },
}

# Mutation-mode labels for the summary table.
MODE_LABELS = {
    "zh": {
        "stage": "stage（按出现次数精准变异）",
        "model": "字段模型（umap2 / kitty 能力对齐）",
        "legacy": "legacy 15 例",
    },
    "en": {
        "stage": "stage (precise mutation by occurrence)",
        "model": "field model (umap2 / kitty capability-aligned)",
        "legacy": "legacy, 15 cases",
    },
}

# Every human-readable Markdown fragment, parameterized with str.format().
STR = {
    "zh": {
        "doc_title": "# FD21C USB Fuzz 项目报告 · {run}",
        "verdict_line": "> **测试结论：{verdict}** — {label}",
        "h_summary": "## 执行摘要",
        "tbl_metric_head": "| 指标 | 数值 |\n|---|---|",
        "m_generated": "| 生成时间 (UTC) | `{v}` |",
        "m_started": "| 开始时间 (UTC) | `{v}` |",
        "m_project_port": "| 项目 / 端口 | `{proj}` · `{port}` |",
        "m_mode_base": "| 测试模式 / 基设备 | {mode} · `{base}` (seed={seed}) |",
        "m_stage_src": "| Stage 来源 | `{v}` |",
        "m_cases": "| 用例统计 | 共 **{total}** 例 · 正常枚举 **{cfg}** ({pct}%) · 拒绝 **{rej}** · Crash/停摆 **{crash}** |",
        "m_breadth": "| 覆盖广度 | 覆盖 **{targets}** 个协议目标 · **{fields}** 个独立字段 |",
        "m_latency": "| 枚举耗时 (ms) | 最小 `{mn}` / 平均 `{avg}` / 最大 `{mx}` |",
        "stage_src_default": "默认基线",
        "h_coverage": "## 覆盖率统计（按协议目标 / Stage）",
        "cov_head": "| 目标 / Stage | 用例数 | 覆盖字段数 | 正常枚举 | 拒绝/未配置 | Crash | 覆盖字段 |\n|---|---:|---:|---:|---:|---:|---|",
        "cov_empty": "尚无覆盖数据。",
        "h_crash": "## Crash / 停摆 Finding",
        "crash_none": "本轮未记录到 Crash 或主机停摆签名；所有用例运行后主机基线探针均保持存活。",
        "crash_case": "### case {case} · {mutation}",
        "crash_sig": "- 签名: `{sig}` — {desc}",
        "crash_detected": "- 检测时间 (UTC): {v}",
        "crash_last_event": "- 主机最后事件: {evt} @ {utc}",
        "crash_alive": "- 基线探针存活: {v}",
        "crash_trace": "- trace: `{v}`",
        "crash_stimulus": "- 静默前最后上线字节: {evt} ep{ep} `{hex}`",
        "crash_replay": "- 重放: `{v}`",
        "crash_attribution": "- 归因状态: **待主机 panic 日志对齐**（签名只证明主机侧失败，不证明因果）",
        "sig_unknown": "未知",
        "h_percase": "## 逐例结果",
        "percase_head": "| case | mutation | configured | max_stage | uniq_req | setups | setcfg | resets | stalls | cfg_ms | alive | wedge |\n|---|---|---|---|---|---|---|---|---|---|---|---|",
        "h_bisect": "## MSC 单变量二分（msc_repro）",
        "bisect_head": "| variant | 开始 (UTC) | wedge 签名 | 之后基线存活 | setups | resets |\n|---|---|---|---|---|---|",
        "bisect_triggers": "- 单独即可致停摆的 variant: {v}",
        "bisect_none": "无（需组合或另有触发）",
        "h_packets": "## 数据包附录（逐例实际上线字节）",
        "packets_empty": "(无控制传输记录)",
        "h_method": "## 方法与边界",
        "method_1": "- 设备侧 fuzz：板子作为 USB 设备向 TARGET 主机呈现变异描述符 / 响应；每例独立进程 + 独立 trace。",
        "method_2": "- 存活监测为 umap2 victim-heartbeat 的等价物：可疑例后重放已知良好基线，能否枚举即存活信号。",
        "method_3": "- 停摆签名定义: {defs}",
        "method_4": "- 硬件边界: 全速、bulk/interrupt、7 端点、CONTROL 921600 串口；不含 HS/SS/iso。",
        "method_5": "- 本报告不构成因果结论；因果需主机 panic 日志栈帧与发送序列时间对齐。",
        "verdict_fail": "发现 {n} 个主机异常 / Crash",
        "verdict_empty": "无执行记录",
        "verdict_pass": "全部 {n} 例通过（未触发主机停摆或 Crash）",
        "h_run_error": "## 中止原因",
        "run_error_line": "- {reason}",
    },
    "en": {
        "doc_title": "# FD21C USB Fuzz Project Report · {run}",
        "verdict_line": "> **Verdict: {verdict}** — {label}",
        "h_summary": "## Executive summary",
        "tbl_metric_head": "| Metric | Value |\n|---|---|",
        "m_generated": "| Generated (UTC) | `{v}` |",
        "m_started": "| Started (UTC) | `{v}` |",
        "m_project_port": "| Project / port | `{proj}` · `{port}` |",
        "m_mode_base": "| Mutation mode / base device | {mode} · `{base}` (seed={seed}) |",
        "m_stage_src": "| Stage source | `{v}` |",
        "m_cases": "| Case tally | **{total}** total · **{cfg}** enumerated normally ({pct}%) · **{rej}** rejected · **{crash}** crash/hang |",
        "m_breadth": "| Coverage breadth | **{targets}** protocol targets · **{fields}** distinct fields |",
        "m_latency": "| Enumeration time (ms) | min `{mn}` / avg `{avg}` / max `{mx}` |",
        "stage_src_default": "default baseline",
        "h_coverage": "## Coverage (by protocol target / Stage)",
        "cov_head": "| Target / Stage | Cases | Fields | Enumerated | Rejected/unconfigured | Crash | Covered fields |\n|---|---:|---:|---:|---:|---:|---|",
        "cov_empty": "No coverage data yet.",
        "h_crash": "## Crash / hang findings",
        "crash_none": "No crash or host-hang signature was recorded this run; the baseline probe stayed alive after every case.",
        "crash_case": "### case {case} · {mutation}",
        "crash_sig": "- Signature: `{sig}` — {desc}",
        "crash_detected": "- Detected (UTC): {v}",
        "crash_last_event": "- Host last event: {evt} @ {utc}",
        "crash_alive": "- Baseline probe alive: {v}",
        "crash_trace": "- trace: `{v}`",
        "crash_stimulus": "- Last bytes on the wire before silence: {evt} ep{ep} `{hex}`",
        "crash_replay": "- Replay: `{v}`",
        "crash_attribution": "- Attribution: **pending host panic-log correlation** (the signature only shows a host-side failure, not causation)",
        "sig_unknown": "unknown",
        "h_percase": "## Per-case results",
        "percase_head": "| case | mutation | configured | max_stage | uniq_req | setups | setcfg | resets | stalls | cfg_ms | alive | wedge |\n|---|---|---|---|---|---|---|---|---|---|---|---|",
        "h_bisect": "## MSC single-variable bisect (msc_repro)",
        "bisect_head": "| variant | started (UTC) | wedge signature | baseline alive after | setups | resets |\n|---|---|---|---|---|---|",
        "bisect_triggers": "- Variants that wedge on their own: {v}",
        "bisect_none": "none (needs a combination or another trigger)",
        "h_packets": "## Packet appendix (actual on-wire bytes, per case)",
        "packets_empty": "(no control-transfer records)",
        "h_method": "## Method & boundaries",
        "method_1": "- Device-side fuzzing: the board presents mutated descriptors/responses to the TARGET host as a USB device; each case runs in its own process with its own trace.",
        "method_2": "- Liveness monitoring is the equivalent of the umap2 victim heartbeat: after a suspect case, a known-good baseline is replayed, and whether it enumerates is the liveness signal.",
        "method_3": "- Hang signature definitions: {defs}",
        "method_4": "- Hardware boundary: full-speed, bulk/interrupt, 7 endpoints, CONTROL serial at 921600; HS/SS/iso are out of scope.",
        "method_5": "- This report is not a causal conclusion; causation requires correlating host panic-log stack frames with the send-sequence timing.",
        "verdict_fail": "Host crashes/anomalies found: {n}",
        "verdict_empty": "no execution records",
        "verdict_pass": "all {n} cases passed (no host hang or crash triggered)",
        "h_run_error": "## Abort reason",
        "run_error_line": "- {reason}",
    },
}


def verdict_label_for(verdict, total, crashes, lang):
    L = STR[lang]
    if verdict == "FAIL":
        return L["verdict_fail"].format(n=len(crashes))
    if verdict == "EMPTY":
        return L["verdict_empty"]
    return L["verdict_pass"].format(n=total)


def load(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def last_stimulus(trace_path):
    """Last bytes we put on the wire before the host went quiet."""

    last = None
    if not trace_path.exists():
        return None
    for line in trace_path.open(encoding="utf-8"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("event") in ("usb.in_submit", "usb.out"):
            last = (record.get("event"), record.get("endpoint"),
                    (record.get("data") or {}).get("hex", ""))
    return last


def packets_from_trace(trace_path):
    """SETUP -> actual on-wire response bytes, plus host OUT / interrupt IN."""

    out = []
    pending = None
    if not trace_path.exists():
        return out
    for line in trace_path.open(encoding="utf-8", errors="replace"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        event = record.get("event")
        if event == "usb.setup":
            pending = (f"SETUP rt={record['bmRequestType']:02x} req={record['bRequest']:02x} "
                       f"v={record['wValue']:04x} i={record['wIndex']:04x} l={record['wLength']} "
                       f"raw={(record.get('data') or {}).get('hex', '')}")
        elif event == "usb.in_submit":
            data = (record.get("data") or {})
            hexs = data.get("hex", "")
            shown = hexs if len(hexs) <= 128 else hexs[:128] + f"...({data.get('length')}B)"
            out.append(f"{pending or 'IN(non-control)'} ep{record.get('endpoint')} -> {shown}")
            pending = None
        elif event == "usb.out":
            data = (record.get("data") or {})
            out.append(f"HOST OUT ep{record.get('endpoint')} <- {data.get('hex', '')}")
    return out


def build_structured_report(out_dir: Path, run: dict, summary: list, crashes: list, lang: str = "zh") -> dict:
    generated_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    total = len(summary)
    configured = sum(1 for r in summary if r.get("configured") is True)
    rejected = sum(1 for r in summary if r.get("configured") is False)
    wedged = sum(1 for r in summary if r.get("wedge"))
    errors = sum((r.get("errors") or 0) + (r.get("failures") or 0) for r in summary)
    latencies = [r["config_latency_ms"] for r in summary if isinstance(r.get("config_latency_ms"), (int, float))]

    by_target = {}
    fields_hit = set()
    strategies = Counter()
    max_stages = Counter()
    crash_case_ids = {c.get("case") for c in crashes}

    for r in summary:
        tgt = r.get("target") or "legacy"
        fld = r.get("field") or (r.get("mutation") or "").split("=")[0]
        if fld:
            fields_hit.add(f"{tgt}.{fld}")
        if r.get("strategy"):
            strategies[r["strategy"]] += 1
        if r.get("max_stage_reached"):
            max_stages[r["max_stage_reached"]] += 1
        entry = by_target.setdefault(tgt, {"target": tgt, "total": 0, "configured": 0, "rejected": 0, "crashes": 0, "fields": set()})
        entry["total"] += 1
        if fld:
            entry["fields"].add(fld)
        if r.get("case") in crash_case_ids or (r.get("host_alive") is False and r.get("wedge") != "host-suspended"):
            entry["crashes"] += 1
        elif r.get("configured") is True:
            entry["configured"] += 1
        else:
            entry["rejected"] += 1

    coverage_by_target = [
        {
            "target": e["target"],
            "total": e["total"],
            "configured": e["configured"],
            "rejected": e["rejected"],
            "crashes": e["crashes"],
            "field_count": len(e["fields"]),
            "fields": sorted(e["fields"]),
        }
        for e in sorted(by_target.values(), key=lambda x: -x["total"])
    ]

    verdict = "FAIL" if crashes else ("EMPTY" if total == 0 else "PASS")
    verdict_label = verdict_label_for(verdict, total, crashes, lang)
    run_error = load(out_dir / "run_error.json", None)

    return {
        "schema": "fd21c-kitty-report-v1",
        "generated_utc": generated_utc,
        "run": run.get("run") or out_dir.name,
        "project": run.get("project"),
        "port": run.get("port", "unknown"),
        "mode": run.get("mode") or ("model" if run.get("model") else "legacy"),
        "base": run.get("base", "vendor"),
        "seed": run.get("seed", 0),
        "stages": run.get("stages"),
        "started_utc": run.get("started_utc", "unknown"),
        "verdict": verdict,
        "verdict_label": verdict_label,
        "stats": {
            "total_cases": total,
            "configured": configured,
            "rejected": rejected,
            "wedged": wedged,
            "crashes": len(crashes),
            "firmware_errors": errors,
            "pass_rate_pct": round(configured / total * 100, 1) if total else 0.0,
            "targets_covered": len(by_target),
            "fields_covered": len(fields_hit),
            "latency_min_ms": min(latencies) if latencies else None,
            "latency_avg_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
            "latency_max_ms": max(latencies) if latencies else None,
        },
        "coverage_by_target": coverage_by_target,
        "strategy_breakdown": dict(strategies),
        "max_stage_breakdown": dict(max_stages),
        "crashes": crashes,
        "run_error": run_error,
    }


def build_markdown(structured: dict, summary: list, crashes: list, out_dir: Path, lang: str) -> str:
    L = STR[lang]
    SIG = SIGNATURES[lang]
    st = structured["stats"]
    mode_label = MODE_LABELS[lang].get(structured["mode"], structured["mode"])

    lines = [
        L["doc_title"].format(run=structured["run"]),
        "",
        L["verdict_line"].format(verdict=structured["verdict"], label=structured["verdict_label"]),
        "",
    ]
    if structured.get("run_error"):
        err = structured["run_error"] or {}
        lines += [L["h_run_error"], "", L["run_error_line"].format(reason=err.get("reason", "")), ""]
    lines += [
        L["h_summary"],
        "",
        L["tbl_metric_head"],
        L["m_generated"].format(v=structured["generated_utc"]),
        L["m_started"].format(v=structured["started_utc"]),
        L["m_project_port"].format(proj=structured["project"] or "-", port=structured["port"]),
        L["m_mode_base"].format(mode=mode_label, base=structured["base"], seed=structured["seed"]),
        L["m_stage_src"].format(v=structured["stages"] or L["stage_src_default"]),
        L["m_cases"].format(total=st["total_cases"], cfg=st["configured"], pct=st["pass_rate_pct"],
                            rej=st["rejected"], crash=st["crashes"]),
        L["m_breadth"].format(targets=st["targets_covered"], fields=st["fields_covered"]),
        L["m_latency"].format(mn=st["latency_min_ms"], avg=st["latency_avg_ms"], mx=st["latency_max_ms"]),
        "",
        L["h_coverage"],
        "",
    ]

    if structured["coverage_by_target"]:
        lines.append(L["cov_head"])
        for row in structured["coverage_by_target"]:
            fld_str = ", ".join(row["fields"][:8]) + (" …" if len(row["fields"]) > 8 else "")
            lines.append(
                f"| `{row['target']}` | {row['total']} | {row['field_count']} | {row['configured']} | "
                f"{row['rejected']} | {row['crashes']} | {fld_str or '-'} |"
            )
    else:
        lines.append(L["cov_empty"])

    lines += ["", L["h_crash"], ""]
    if not crashes:
        lines += [L["crash_none"], ""]
    for crash in crashes:
        stimulus = last_stimulus(Path(crash.get("trace", "")))
        lines += [
            L["crash_case"].format(case=crash["case"], mutation=crash["mutation"]),
            "",
            L["crash_sig"].format(sig=crash["signature"], desc=SIG.get(crash["signature"], L["sig_unknown"])),
            L["crash_detected"].format(v=crash.get("detected_utc")),
            L["crash_last_event"].format(evt=crash.get("last_event"), utc=crash.get("last_event_utc")),
            L["crash_alive"].format(v=crash.get("host_alive")),
            L["crash_trace"].format(v=crash.get("trace")),
        ]
        if stimulus:
            lines.append(L["crash_stimulus"].format(evt=stimulus[0], ep=stimulus[1], hex=stimulus[2][:96]))
        lines += [
            L["crash_replay"].format(v=crash.get("replay")),
            L["crash_attribution"],
            "",
        ]

    lines += [L["h_percase"], "", L["percase_head"]]
    for row in summary:
        lines.append(
            f"| {row['case']} | {row['mutation']} | {row.get('configured')} | {row.get('max_stage_reached', '-')} | "
            f"{row.get('unique_setup_requests', '-')} | {row.get('setups')} | "
            f"{row.get('set_configuration')} | {row.get('resets')} | {row.get('stalls')} | "
            f"{row.get('config_latency_ms')} | {row.get('host_alive')} | {row.get('wedge') or '-'} |")

    bisect = load(ROOT / "research" / "bisect.json", [])
    if bisect:
        lines += ["", L["h_bisect"], "", L["bisect_head"]]
        for row in bisect:
            lines.append(f"| {row['variant']} | {row.get('started_utc')} | {row.get('wedge') or '-'} | "
                         f"{row.get('host_alive_after')} | {row.get('setups')} | {row.get('resets')} |")
        triggers = [r["variant"] for r in bisect if r.get("wedge") and r.get("host_alive_after") is False]
        lines += ["", L["bisect_triggers"].format(v=", ".join(triggers) if triggers else L["bisect_none"])]

    lines += ["", L["h_packets"], ""]
    for row in summary:
        trace = out_dir / f"case-{row['case']:02d}.jsonl"
        packets = packets_from_trace(trace)
        lines += [L["crash_case"].format(case=row["case"], mutation=row["mutation"]), "", "```"]
        lines += packets or [L["packets_empty"]]
        lines += ["```", ""]

    lines += [
        "",
        L["h_method"],
        "",
        L["method_1"],
        L["method_2"],
        L["method_3"].format(defs="; ".join(f"`{k}`={v}" for k, v in SIG.items())),
        L["method_4"],
        L["method_5"],
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "fuzz-results")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--lang", choices=("zh", "en"), default="zh",
                        help="Markdown report language (report.json stays neutral).")
    args = parser.parse_args()

    run = load(args.out / "run.json", {})
    summary = load(args.out / "summary.json", [])
    crashes = load(args.out / "crashes.json", [])
    target = args.report or args.out / "report.md"

    structured = build_structured_report(args.out, run, summary, crashes, args.lang)
    (args.out / "report.json").write_text(
        json.dumps(structured, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    markdown = build_markdown(structured, summary, crashes, args.out, args.lang)
    target.write_text(markdown, encoding="utf-8")
    print(str(target))


if __name__ == "__main__":
    main()
