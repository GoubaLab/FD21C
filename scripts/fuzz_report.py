#!/usr/bin/env python3
"""Generate Kitty-style structured project reports (report.md + report.json) from a fuzz run.

Always produces a complete executive summary, coverage breakdown, latency stats,
and per-case evidence regardless of whether any crash was detected.

Usage: python scripts/fuzz_report.py [--out fuzz-results/<run>] [--report path.md]
"""

import argparse
import json
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SIGNATURES = {
    "power-loss": "TARGET VBUS 掉电（主机关机/断供电）",
    "host-suspended": "目标主机端口休眠/疑似息屏（setups=0 且仅收到 usb.suspend，变异包未发出，不计为 Crash）",
    "no-enumeration": "主机全程未发起枚举",
    "reset-loop": "总线复位 >= 4 次（主机重试循环）",
    "silent-after-reset": "复位/挂起后 >2s 无总线活动（主机停摆）",
    "probe-dead": "已知良好基线探针无法枚举（主机存活监测失败）",
}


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


def build_structured_report(out_dir: Path, run: dict, summary: list, crashes: list) -> dict:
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
    verdict_label = (
        f"发现 {len(crashes)} 个主机异常 / Crash"
        if crashes else (
            "无执行记录" if total == 0 else f"全部 {total} 例通过（未触发主机停摆或 Crash）"
        )
    )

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
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "fuzz-results")
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()

    run = load(args.out / "run.json", {})
    summary = load(args.out / "summary.json", [])
    crashes = load(args.out / "crashes.json", [])
    target = args.report or args.out / "report.md"

    structured = build_structured_report(args.out, run, summary, crashes)
    (args.out / "report.json").write_text(
        json.dumps(structured, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    st = structured["stats"]
    mode_label = {
        "stage": "stage (按出现次数精准变异)",
        "model": "字段模型 (umap2/kitty 能力对齐)",
        "legacy": "legacy 15 例",
    }.get(structured["mode"], structured["mode"])

    lines = [
        f"# FD21C USB Fuzz 项目报告 · {structured['run']}",
        "",
        f"> **测试结论：{structured['verdict']}** — {structured['verdict_label']}",
        "",
        "## 执行摘要",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 生成时间 (UTC) | `{structured['generated_utc']}` |",
        f"| 开始时间 (UTC) | `{structured['started_utc']}` |",
        f"| 项目 / 端口 | `{structured['project'] or '-'}` · `{structured['port']}` |",
        f"| 测试模式 / 基设备 | {mode_label} · `{structured['base']}` (seed={structured['seed']}) |",
        f"| Stage 来源 | `{structured['stages'] or '默认基线'}` |",
        f"| 用例统计 | 共 **{st['total_cases']}** 例 · 正常枚举 **{st['configured']}** ({st['pass_rate_pct']}%) · 拒绝 **{st['rejected']}** · Crash/停摆 **{st['crashes']}** |",
        f"| 覆盖广度 | 覆盖 **{st['targets_covered']}** 个协议目标 · **{st['fields_covered']}** 个独立字段 |",
        f"| 枚举耗时 (ms) | 最小 `{st['latency_min_ms']}` / 平均 `{st['latency_avg_ms']}` / 最大 `{st['latency_max_ms']}` |",
        "",
        "## 覆盖率统计（按协议目标 / Stage）",
        "",
    ]

    if structured["coverage_by_target"]:
        lines += [
            "| 目标 / Stage | 用例数 | 覆盖字段数 | 正常枚举 | 拒绝/未配置 | Crash | 覆盖字段 |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        for row in structured["coverage_by_target"]:
            fld_str = ", ".join(row["fields"][:8]) + (" …" if len(row["fields"]) > 8 else "")
            lines.append(
                f"| `{row['target']}` | {row['total']} | {row['field_count']} | {row['configured']} | "
                f"{row['rejected']} | {row['crashes']} | {fld_str or '-'} |"
            )
    else:
        lines.append("尚无覆盖数据。")

    lines += ["", "## Crash / 停摆 Finding", ""]
    if not crashes:
        lines += ["本轮未记录到 Crash 或主机停摆签名；所有用例运行后主机基线探针均保持存活。", ""]
    for crash in crashes:
        stimulus = last_stimulus(Path(crash.get("trace", "")))
        lines += [
            f"### case {crash['case']} · {crash['mutation']}",
            "",
            f"- 签名: `{crash['signature']}` — {SIGNATURES.get(crash['signature'], '未知')}",
            f"- 检测时间 (UTC): {crash.get('detected_utc')}",
            f"- 主机最后事件: {crash.get('last_event')} @ {crash.get('last_event_utc')}",
            f"- 基线探针存活: {crash.get('host_alive')}",
            f"- trace: `{crash.get('trace')}`",
        ]
        if stimulus:
            lines.append(f"- 静默前最后上线字节: {stimulus[0]} ep{stimulus[1]} `{stimulus[2][:96]}`")
        lines += [
            f"- 重放: `{crash.get('replay')}`",
            "- 归因状态: **待主机 panic 日志对齐**（签名只证明主机侧失败，不证明因果）",
            "",
        ]

    lines += ["## 逐例结果", "",
              "| case | mutation | configured | max_stage | uniq_req | setups | setcfg | resets | stalls | cfg_ms | alive | wedge |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in summary:
        lines.append(
            f"| {row['case']} | {row['mutation']} | {row.get('configured')} | {row.get('max_stage_reached', '-')} | "
            f"{row.get('unique_setup_requests', '-')} | {row.get('setups')} | "
            f"{row.get('set_configuration')} | {row.get('resets')} | {row.get('stalls')} | "
            f"{row.get('config_latency_ms')} | {row.get('host_alive')} | {row.get('wedge') or '-'} |")

    bisect = load(ROOT / "research" / "bisect.json", [])
    if bisect:
        lines += ["", "## MSC 单变量二分（msc_repro）", "",
                  "| variant | 开始 (UTC) | wedge 签名 | 之后基线存活 | setups | resets |",
                  "|---|---|---|---|---|---|"]
        for row in bisect:
            lines.append(f"| {row['variant']} | {row.get('started_utc')} | {row.get('wedge') or '-'} | "
                         f"{row.get('host_alive_after')} | {row.get('setups')} | {row.get('resets')} |")
        triggers = [r["variant"] for r in bisect if r.get("wedge") and r.get("host_alive_after") is False]
        lines += ["", f"- 单独即可致停摆的 variant: {', '.join(triggers) if triggers else '无（需组合或另有触发）'}"]

    lines += ["", "## 数据包附录（逐例实际上线字节）", ""]
    for row in summary:
        trace = args.out / f"case-{row['case']:02d}.jsonl"
        packets = packets_from_trace(trace)
        lines += [f"### case {row['case']} · {row['mutation']}", "", "```"]
        lines += packets or ["(无控制传输记录)"]
        lines += ["```", ""]

    lines += [
        "",
        "## 方法与边界",
        "",
        "- 设备侧 fuzz：板子作为 USB 设备向 TARGET 主机呈现变异描述符/响应；每例独立进程+独立 trace。",
        "- 存活监测为 umap2 victim-heartbeat 的等价物：可疑例后重放已知良好基线，能否枚举即存活信号。",
        "- 停摆签名定义: " + "; ".join(f"`{k}`={v}" for k, v in SIGNATURES.items()),
        "- 硬件边界: 全速、bulk/interrupt、7 端点、CONTROL 921600 串口；不含 HS/SS/iso。",
        "- 本报告不构成因果结论；因果需主机 panic 日志栈帧与发送序列时间对齐。",
        "",
    ]
    target.write_text("\n".join(lines), encoding="utf-8")
    print(str(target))


if __name__ == "__main__":
    main()
