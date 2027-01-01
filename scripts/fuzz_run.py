#!/usr/bin/env python3
"""Run the FD21C descriptor fuzzer one mutation per process and summarise.

Each trial gets a fresh CONTROL session and its own JSONL trace, so a
malformed descriptor that kills the backend can only end that one trial.
The summary reports how far the host got and how it behaved on the way:
control request counts, SET_CONFIGURATION latency, bus resets, stalls,
suspends and firmware/session errors. A rejection and a host that keeps
re-enumerating after being wedged are different outcomes.

Usage:
    python3 scripts/fuzz_run.py --port COM4
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))


def write_run_error(out_dir, reason, phase):
    """Persist why a run stopped early so it survives the in-memory job log."""
    (out_dir / "run_error.json").write_text(json.dumps({
        "schema": "fd21c-run-error-v1",
        "kind": "run_aborted",
        "phase": phase,
        "reason": reason,
        "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def mutation_names():
    """Read the case list without opening CONTROL or touching TARGET."""

    import fuzz_descriptors

    device = fuzz_descriptors.FuzzBase()
    return [name for name, _, _ in fuzz_descriptors.build_mutations(
        device.get_descriptor(), device.configurations[1].get_descriptor())]


def parse_trace(path):
    stats = {"setups": 0, "descriptor_requests": 0, "set_configuration": 0,
             "resets": 0, "stalls": 0, "suspends": 0, "errors": 0, "failures": 0,
             "config_latency_ms": None, "vbus_loss": False, "bot_started": False,
             "ep_in_count": 0, "ep_out_count": 0, "unique_setup_requests": 0,
             "bot_opcodes": [], "max_stage_reached": "NO_ENUM",
             "last_event": None, "last_event_utc": None, "silent_tail_ms": None}
    if not path.exists():
        return stats

    bus_start = None
    last_ts = None
    setup_sigs = set()
    bot_ops = set()
    stage_rank = 0
    stage_names = ["NO_ENUM", "RESET", "GET_DEVICE", "SET_ADDR", "GET_CONFIG",
                   "SET_CONFIG", "CLASS_REQ", "BULK_IO"]
    for line in path.open(encoding="utf-8"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        event = record.get("event")
        stamp = record.get("time_monotonic")
        if event and event not in ("session_start", "script_start", "session.connect"):
            stats["last_event"] = event
            stats["last_event_utc"] = record.get("time_utc")
            last_ts = stamp
        if event == "usb.vbus" and record.get("present") is False:
            stats["vbus_loss"] = True
        if event == "usb.out":
            stats["bot_started"] = True
            stats["ep_out_count"] += 1
            stage_rank = max(stage_rank, 7)
            raw = (record.get("data") or {}).get("hex", "")
            if len(raw) >= 32 and raw[:8] == "55534243":
                bot_ops.add(f"0x{raw[30:32]}")
        if event == "usb.in_submit" and record.get("endpoint", 0) != 0:
            stats["ep_in_count"] += 1
            stage_rank = max(stage_rank, 7)
        if bus_start is None and event in ("usb.reset", "usb.setup") and stamp is not None:
            bus_start = stamp
        if event == "usb.reset":
            stats["resets"] += 1
            stage_rank = max(stage_rank, 1)
        elif event == "usb.stall":
            stats["stalls"] += 1
        elif event == "usb.suspend":
            stats["suspends"] += 1
        elif event == "usb.error":
            stats["errors"] += 1
        elif event in ("session.failure", "session.failed_closed"):
            stats["failures"] += 1
        elif event == "usb.setup":
            stats["setups"] += 1
            raw = (record.get("data") or {}).get("hex", "")
            if len(raw) >= 6:
                setup_sigs.add(raw[:6])
            if raw[:4] == "0009":
                stats["set_configuration"] += 1
                stage_rank = max(stage_rank, 5)
                if stats["config_latency_ms"] is None and bus_start is not None and stamp is not None:
                    stats["config_latency_ms"] = int((stamp - bus_start) * 1000)
            elif raw[:4] == "0005":
                stage_rank = max(stage_rank, 3)
            elif raw[:4] == "8006" and len(raw) >= 8:
                stats["descriptor_requests"] += 1
                dtype = raw[6:8]
                if dtype == "01":
                    stage_rank = max(stage_rank, 2)
                elif dtype == "02":
                    stage_rank = max(stage_rank, 4)
            elif raw[:2] in ("21", "a1", "81"):
                stage_rank = max(stage_rank, 6)
    stats["unique_setup_requests"] = len(setup_sigs)
    stats["bot_opcodes"] = sorted(bot_ops)
    stats["max_stage_reached"] = stage_names[stage_rank]
    if last_ts is not None:
        stats["silent_tail_ms"] = int((time.monotonic() - last_ts) * 1000)
    return stats


def wedge_signature(stats):
    """Host-side failure signatures, in severity order."""

    if stats["vbus_loss"]:
        return "power-loss"
    if stats["setups"] == 0:
        if stats["resets"] == 0 and stats["suspends"] > 0:
            return "host-suspended"
        return "no-enumeration"
    if stats["resets"] >= 4:
        return "reset-loop"
    if stats["last_event"] in ("usb.suspend", "usb.reset") and (stats["silent_tail_ms"] or 0) > 2000:
        return "silent-after-reset"
    # A host that hangs mid-BOT may leave no reset/suspend tail at all.
    if stats["bot_started"] and (stats["silent_tail_ms"] or 0) > 5000:
        return "bot-silent"
    return None


def run_trial(args, env, trace, extra):
    trial_env = dict(env)
    trial_env.update(extra)
    trace.unlink(missing_ok=True)
    command = [args.python, "-m", "fd21c.runner", "--port", args.port,
               "--log", str(trace), str(ROOT / "examples/fuzz_descriptors.py")]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=trial_env, timeout=args.timeout)
        return proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", "replace")
        errors = exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", "replace")
        return -1, output, errors, True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True)
    parser.add_argument("--cases", type=int, default=15)
    parser.add_argument("--timeout", type=float, default=40.0)
    parser.add_argument("--out", type=Path, default=ROOT / "fuzz-results")
    parser.add_argument("--project", default=None, help="project id to bind this run to")
    parser.add_argument("--run-id", default=None,
                        help="project directory name under --out; each run keeps its own traces/report")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--model", action="store_true",
                        help="field-level mutation model (umap2/kitty capability parity)")
    parser.add_argument("--stage-mode", action="store_true",
                        help="umap2 per-occurrence stage mutation; requires --stages trace")
    parser.add_argument("--count-cap", type=int, default=2,
                        help="max occurrences per stage to mutate (umap2 --count)")
    parser.add_argument("--stage-filter", default=None,
                        help="only fuzz stages whose name contains this substring (e.g. scsi)")
    parser.add_argument("--base", choices=("vendor", "hid", "msc", "cdc", "uas", "fs"), default="vendor")
    parser.add_argument("--fs-type", choices=("fat12", "fat16"), default="fat16",
                        help="filesystem for --base fs (FAT32/exFAT are a later phase)")
    parser.add_argument("--fs-size-mib", type=int, default=16, help="--base fs image size (FAT16 needs >=16)")
    parser.add_argument("--fs-mbr", dest="fs_mbr", action="store_true", default=None, help="--base fs: use an MBR")
    parser.add_argument("--no-fs-mbr", dest="fs_mbr", action="store_false", help="--base fs: superfloppy (no MBR)")
    parser.add_argument("--fs-layers", default=None,
                        help="comma list of fs layers to fuzz: mbr,bpb,fat,dir,lfn,chain,content")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--stages", type=Path,
                        help="recorded enumeration trace; restricts/order cases by requested descriptors")
    parser.add_argument("--max-cases", type=int, default=400)
    parser.add_argument("--probe-every", type=int, default=1,
                        help="run a known-good liveness probe every N cases (default 1 = every case)")
    parser.add_argument("--resume", action="store_true",
                        help="resume an interrupted run directory from the next unfinished case")
    args = parser.parse_args()
    if args.run_id:
        args.out = args.out / args.run_id
    if args.fs_mbr is None:
        args.fs_mbr = (args.fs_type == "fat16")
    fs_layers = [s.strip() for s in args.fs_layers.split(",")] if args.fs_layers else None
    if args.base == "fs":
        args.model = True  # filesystem fuzzing uses the field-model path (stage is N/A)

    if args.stage_mode:
        import fuzz_model

        if not args.stages:
            parser.error("--stage-mode 需要 --stages <录制的枚举 trace>")
        specs = fuzz_model.build_stage_cases(
            args.stages, base=args.base, seed=args.seed, count_cap=args.count_cap,
            max_cases=100000 if args.stage_filter else args.max_cases)
        if args.stage_filter:
            specs = [c for c in specs if args.stage_filter in c["target"]]
        names = [fuzz_model.case_name(c) for c in specs]
        mode = "stage"
    elif args.model:
        import fuzz_model

        stages = fuzz_model.stage_counts(args.stages) if args.stages else None
        specs = fuzz_model.build_cases(base=args.base, seed=args.seed, stages=stages,
                                       max_cases=args.max_cases, fs_layers=fs_layers,
                                       fs_type=args.fs_type, fs_use_mbr=args.fs_mbr)
        names = [fuzz_model.case_name(c) for c in specs]
        mode = "model"
    else:
        specs = None
        names = mutation_names()
        mode = "legacy"
    cases = min(args.cases, len(names))
    if cases < args.cases:
        print(f"only {len(names)} mutations exist; running {cases}")

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "run_error.json").unlink(missing_ok=True)
    summary = []
    crashes = []
    hits = []
    start_case = 0
    if args.resume:
        sum_path = args.out / "summary.json"
        cr_path = args.out / "crashes.json"
        if sum_path.is_file():
            try:
                summary = json.loads(sum_path.read_text(encoding="utf-8"))
                if summary:
                    start_case = max(int(r.get("case", -1)) for r in summary) + 1
            except (OSError, json.JSONDecodeError):
                summary = []
        if cr_path.is_file():
            try:
                crashes = json.loads(cr_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                crashes = []
        if start_case >= cases:
            print(f"resume: all {cases} cases already completed.")
            return 0

    (args.out / "run.json").write_text(json.dumps({
        "run": args.out.name, "project": args.project, "port": args.port,
        "model": args.model, "mode": mode,
        "base": args.base, "seed": args.seed, "count_cap": args.count_cap,
        "stages": str(args.stages) if args.stages else None, "cases": cases,
        "probe_every": args.probe_every,
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "host")
    # Children print JSONL/tracebacks that may contain non-ASCII; force UTF-8 so
    # the parent's text=True/encoding="utf-8" decode matches on every OS (Windows
    # consoles default to GBK). Mirrors host_scan.py / web-control server.
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib")
    if args.base == "fs":
        # Children rebuild the identical deterministic seed image to align offsets.
        env["FD21C_FUZZ_FS"] = args.fs_type
        env["FD21C_FUZZ_FS_MIB"] = str(args.fs_size_mib)
        env["FD21C_FUZZ_FS_MBR"] = "1" if args.fs_mbr else "0"

    preflight = args.out / "preflight.jsonl"
    preflight.unlink(missing_ok=True)
    preflight_extra = {"FD21C_FUZZ_CASE": "0", "FD21C_FUZZ_BASE": args.base}
    if args.base == "uas":
        # Enumerate with the benign seed; the crash cases are per-case specs.
        preflight_extra["FD21C_FUZZ_SPEC"] = json.dumps(
            {"target": "uas_scsi", "field": "safe", "offset": 0, "width": 0,
             "strategy": "protocol", "mode": "safe"})
    run_trial(args, env, preflight, preflight_extra)
    if parse_trace(preflight)["set_configuration"] < 1:
        message = ("预检失败：TARGET 主机当前不枚举（锁屏/休眠/停摆/未插）。"
                   "先恢复主机再跑；本轮中止，不记录 crash。")
        write_run_error(args.out, message, "preflight")
        print(json.dumps({"event": "run_aborted", "run": args.out.name, "reason": message},
                         ensure_ascii=False), flush=True)
        if not args.resume:
            (args.out / "summary.json").write_text("[]" + chr(10), encoding="utf-8")
        print(message)
        return 3

    header = (f"{'case':>4}  {'mutation':<38} {'configured':<10} {'setups':>6} "
              f"{'setcfg':>6} {'reset':>5} {'stall':>5} {'err':>4} {'cfg_ms':>7} {'rc':>4} {'alive':>6}")
    print(header)
    for case in range(start_case, cases):
        trace = args.out / f"case-{case:02d}.jsonl"
        if specs is not None:
            spec_key = "FD21C_FUZZ_STAGE_SPEC" if mode == "stage" else "FD21C_FUZZ_SPEC"
            extra = {spec_key: json.dumps(specs[case]), "FD21C_FUZZ_BASE": args.base}
        else:
            spec_key = "FD21C_FUZZ_CASE"
            extra = {spec_key: str(case), "FD21C_FUZZ_BASE": args.base}
        start_meta = {"event": "case_start", "run": args.out.name, "case": case,
                      "total": cases, "mutation": names[case]}
        if specs is not None:
            start_meta.update({k: specs[case].get(k) for k in
                               ("target", "field", "strategy", "stage_count", "occ")})
        print(json.dumps(start_meta, ensure_ascii=False), flush=True)
        rc, output, errors, timed_out = run_trial(args, env, trace, extra)

        configured = settle_ms = None
        for line in output.splitlines():
            if line.startswith("{"):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                configured = record.get("configured", configured)
                settle_ms = record.get("settle_ms", settle_ms)

        # A crashed trial is exactly the case whose traceback matters most.
        for suffix, text in (("stdout", output), ("stderr", errors)):
            if text:
                (args.out / f"case-{case:02d}.{suffix}.txt").write_text(text, encoding="utf-8")

        stats = parse_trace(trace)
        wedge = wedge_signature(stats)
        # umap2 watches a victim heartbeat; our equivalent is asking the host to
        # enumerate a known-good device again after a case that looks wedged.
        suspicious = wedge is not None
        periodic = args.probe_every and (case + 1) % args.probe_every == 0
        host_alive = None
        if suspicious or periodic:
            probe_trace = args.out / f"case-{case:02d}-probe.jsonl"
            _, probe_out, _, _ = run_trial(args, env, probe_trace,
                                           {"FD21C_FUZZ_CASE": "0", "FD21C_FUZZ_BASE": args.base})
            host_alive = parse_trace(probe_trace)["set_configuration"] >= 1

        row = {"case": case, "mutation": names[case], "configured": configured,
               "settle_ms": settle_ms, "returncode": rc, "timed_out": timed_out,
               "host_alive": host_alive, "wedge": wedge, **stats}
        if specs is not None:
            row.update({k: specs[case].get(k) for k in ("target", "field", "strategy", "stage_count", "occ")})
            row["spec_key"] = spec_key
            row["spec"] = specs[case]
        else:
            row["spec_key"] = "FD21C_FUZZ_CASE"
            row["spec"] = case
        summary.append(row)
        (args.out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if "[UAS-FUZZ] LEAK" in output:
            hit = {"case": case, "mutation": names[case],
                   "signature": "usb2shell-leak", "trace": str(trace),
                   "host_alive": host_alive,
                   "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            hits.append(hit)
            (args.out / "hits.json").write_text(
                json.dumps(hits, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"event": "hit", "run": args.out.name, **hit},
                             ensure_ascii=False), flush=True)

        host_suspended = (wedge == "host-suspended")
        if (wedge or host_alive is False) and not host_suspended:
            # Bus signatures alone are advisory: a host resetting/retrying a bad
            # descriptor is normal rejection, not a crash. Ground truth is the
            # liveness probe (victim-heartbeat equivalent) or VBUS loss.
            if host_alive is False or stats["vbus_loss"]:
                crash = {"case": case, "mutation": names[case],
                         "signature": "power-loss" if stats["vbus_loss"] else "probe-dead",
                         "detected_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                         "host_alive": host_alive, "trace": str(trace),
                         "last_event": stats["last_event"], "last_event_utc": stats["last_event_utc"],
                         "replay": (f"{spec_key}='{json.dumps(specs[case])}' "
                                    f"FD21C_FUZZ_BASE={args.base} fd21c-run --port PORT examples/fuzz_descriptors.py")
                         if specs is not None else
                         f"FD21C_FUZZ_CASE={case} fd21c-run --port PORT examples/fuzz_descriptors.py"}
                crashes.append(crash)
                (args.out / "crashes.json").write_text(
                    json.dumps(crashes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(json.dumps({"event": "crash", "run": args.out.name, **crash}, ensure_ascii=False), flush=True)

        print(json.dumps({"event": "case_end", "run": args.out.name, **row}, ensure_ascii=False), flush=True)
        if host_alive is False:
            if host_suspended:
                reason = (f"case {case} 开始前目标主机已进入端口休眠/疑似息屏（setups=0，仅收到 usb.suspend，变异包未发出），"
                          "不计为 Crash。请亮屏或重新插拔 TARGET 后点“断点续跑”。")
            else:
                reason = (f"case {case} 之后基线探针判死：主机已被打停摆。"
                          "中止剩余用例；拔插 TARGET 恢复后再继续。crash 归因于本例。")
            write_run_error(args.out, reason, "liveness")
            print(json.dumps({"event": "run_aborted", "run": args.out.name, "reason": reason},
                             ensure_ascii=False), flush=True)
            print(reason)
            break
        print(f"{case:>4}  {names[case]:<38} {str(configured):<10} {stats['setups']:>6} "
              f"{stats['set_configuration']:>6} {stats['resets']:>5} {stats['stalls']:>5} "
              f"{stats['errors'] + stats['failures']:>4} "
              f"{str(stats['config_latency_ms']):>7} {rc:>4} {str(host_alive):>6}", flush=True)

    print(f"\nsummary -> {args.out / 'summary.json'}")


if __name__ == "__main__":
    main()
