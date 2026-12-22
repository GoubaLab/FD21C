"""Small Tk launcher; all board IO and subprocess reads stay off the UI thread."""

from dataclasses import asdict
import json
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading

from .cli import list_ports, selftest
from .client import Client
from .recovery import recover_link


def script_command(port, baud, script, *, prefill=False, request_log=""):
    if not port.strip() or not Path(script).is_file():
        raise ValueError("请填写 CONTROL 串口并选择一个 Python 脚本")
    command = [sys.executable, "-u", "-m", "fd21c.runner", "--port", port.strip(), "--baud", str(baud)]
    if prefill:
        command.append("--prefill-in")
    if request_log.strip():
        command += ["--log", request_log.strip()]
    command.append(str(script))
    return command


def proxy_command(port, baud, vid, pid, serial_number="", *, dry_run=False, request_log=""):
    """Build an explicit-device command without shell interpolation or device IO."""
    values = []
    for label, value in (("VID", vid), ("PID", pid)):
        try:
            number = int(value.strip(), 16)
        except ValueError as exc:
            raise ValueError(f"{label} 必须是十六进制，例如 1234 或 0x1234") from exc
        if not 0 <= number <= 0xFFFF:
            raise ValueError(f"{label} 必须在 0000..FFFF 范围")
        values.append(f"0x{number:04x}")
    if not dry_run and not port.strip():
        raise ValueError("请先选择 CONTROL 串口")
    command = [sys.executable, "-u", "-m", "fd21c.proxy", "--vid", values[0], "--pid", values[1]]
    if port.strip():
        command += ["--port", port.strip(), "--baud", str(baud)]
    if serial_number.strip():
        command += ["--serial", serial_number.strip()]
    if dry_run:
        command.append("--dry-run")
    elif request_log.strip():
        command += ["--request-log", request_log.strip()]
    return command


def main():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    root = tk.Tk()
    root.title("FD21C RevC4.6 — Facedancer / USBProxy")
    root.geometry("960x720")
    messages = queue.Queue(maxsize=1000)
    process = None
    busy = False
    port = tk.StringVar()
    baud = tk.StringVar(value="921600")
    script = tk.StringVar()
    prefill = tk.BooleanVar(value=False)
    proxy_mode = tk.BooleanVar(value=False)
    proxy_vid = tk.StringVar()
    proxy_pid = tk.StringVar()
    proxy_serial = tk.StringVar()
    request_log = tk.StringVar()

    def emit(message):
        try:
            messages.put_nowait(message)
        except queue.Full:
            # Bound GUI log memory. CLI --log is the durable transaction log.
            try:
                messages.get_nowait()
            except queue.Empty:
                pass
            try:
                messages.put_nowait(message)
            except queue.Full:
                pass
    default_example = Path(__file__).resolve().parents[2] / "examples/bulk_loopback.py"
    if default_example.is_file():
        script.set(str(default_example))
    form = ttk.Frame(root, padding=12)
    form.pack(fill="x")
    ttk.Label(form, text="CONTROL 串口（须手动选择）").grid(row=0, column=0, sticky="w")
    ports = ttk.Combobox(form, textvariable=port, width=45)
    ports.grid(row=0, column=1, sticky="ew")

    def refresh():
        ports["values"] = [entry["port"] for entry in list_ports()]

    ttk.Button(form, text="刷新列表", command=refresh).grid(row=0, column=2, padx=6)
    ttk.Combobox(form, textvariable=baud, values=("921600", "1500000", "2000000", "115200"), width=9,
                 state="readonly").grid(row=0, column=3)
    ttk.Label(form, text="Facedancer 脚本").grid(row=1, column=0, sticky="w", pady=10)
    ttk.Entry(form, textvariable=script, width=45).grid(row=1, column=1, sticky="ew")

    def choose():
        path = filedialog.askopenfilename(filetypes=[("Python", "*.py")])
        if path:
            script.set(path)

    ttk.Button(form, text="选择脚本", command=choose).grid(row=1, column=2)
    ttk.Checkbutton(form, text="旧 IN handler 预填充（非 NAK 检测）", variable=prefill).grid(row=2, column=1, sticky="w")
    ttk.Label(form, text="默认 921600；1.5M / 2M 需先在本机测速验证；旧协议自动保持 115200。", foreground="#555555").grid(row=3, column=1, sticky="w", pady=6)
    ttk.Checkbutton(form, text="USBProxy 模式（全速 HID / 低数据量设备）", variable=proxy_mode).grid(row=4, column=1, sticky="w")
    proxy_fields = ttk.Frame(form)
    proxy_fields.grid(row=5, column=0, columnspan=4, sticky="ew", pady=8)
    for label, value, width in (("VID（十六进制）", proxy_vid, 10), ("PID", proxy_pid, 10),
                                ("序列号（可选）", proxy_serial, 24)):
        ttk.Label(proxy_fields, text=label).pack(side="left", padx=(0, 5))
        ttk.Entry(proxy_fields, textvariable=value, width=width).pack(side="left", padx=(0, 12))
    ttk.Label(form, text="代理接线：真实 USB 设备 → 控制电脑；本板 CONTROL → 控制电脑；TARGET → 目标主机。",
              foreground="#555555").grid(row=6, column=0, columnspan=4, sticky="w")
    ttk.Label(form, text="请求日志（可选 JSONL）").grid(row=7, column=0, sticky="w", pady=8)
    ttk.Entry(form, textvariable=request_log).grid(row=7, column=1, sticky="ew")

    def choose_log():
        path = filedialog.asksaveasfilename(defaultextension=".jsonl", filetypes=[("JSONL", "*.jsonl")])
        if path:
            request_log.set(path)

    ttk.Button(form, text="选择新文件", command=choose_log).grid(row=7, column=2)
    ttk.Label(form, text="日志默认最多 16 MiB，不覆盖已有文件；恢复会等待 5.25 秒并让 TARGET 断开。",
              foreground="#555555").grid(row=8, column=0, columnspan=4, sticky="w", pady=(0, 8))
    form.columnconfigure(1, weight=1)
    actions = ttk.Frame(root, padding=(12, 0))
    actions.pack(fill="x")
    output = tk.Text(root, wrap="word", height=22, state="disabled")
    output.pack(fill="both", expand=True, padx=12, pady=12)

    def worker(action, selected, speed):
        nonlocal busy
        try:
            if action == "recover":
                emit("正在恢复：保持 CONTROL 静默 5.25 秒，随后验证新会话；不会重放旧请求。")
                result = recover_link(selected, baud=speed)
                emit(json.dumps(result, indent=2, ensure_ascii=False))
                return
            with Client.open(selected, baud=speed) as client:
                result = asdict(client.info()) if action == "info" else client.state().as_dict() if action == "status" else selftest(client)
                result["session_baud"] = client.transport.baud
                emit(json.dumps(result, indent=2, ensure_ascii=False))
        except Exception as exc:
            emit(f"错误：{exc}")
        finally:
            busy = False

    def inspect(action):
        nonlocal busy
        if process and process.poll() is None or busy:
            messagebox.showinfo("串口占用", "请先停止当前脚本/等待检查完成。")
            return
        if not port.get().strip():
            messagebox.showinfo("选择串口", "请先选择 CONTROL 串口；不会自动试探其他设备。")
            return
        busy = True
        threading.Thread(target=worker, args=(action, port.get().strip(), int(baud.get())), daemon=True).start()

    def launch(command):
        nonlocal process
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {}
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kwargs)
        active = process

        def read_output():
            for line in active.stdout:
                emit(line.rstrip())
            emit(f"进程退出，状态 {active.wait()}")

        threading.Thread(target=read_output, daemon=True).start()

    def start(dry_run=False):
        if (process and process.poll() is None) or busy:
            return
        try:
            if proxy_mode.get() or dry_run:
                command = proxy_command(port.get(), baud.get(), proxy_vid.get(), proxy_pid.get(),
                                        proxy_serial.get(), dry_run=dry_run, request_log=request_log.get())
            else:
                command = script_command(port.get(), baud.get(), script.get(),
                                         prefill=prefill.get(), request_log=request_log.get())
            launch(command)
        except (ValueError, OSError) as exc:
            messagebox.showerror("无法启动", str(exc))

    def stop():
        if process and process.poll() is None:
            process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)

    for text, callback in (("INFO", lambda: inspect("info")), ("状态", lambda: inspect("status")),
                           ("链路自检", lambda: inspect("selftest")), ("恢复链路", lambda: inspect("recover")),
                           ("检查代理设备", lambda: start(True)),
                           ("启动", start), ("停止", stop)):
        ttk.Button(actions, text=text, command=callback).pack(side="left", padx=(0, 8))

    def drain():
        while not messages.empty():
            output.configure(state="normal")
            output.insert("end", messages.get_nowait() + "\n")
            if int(output.index("end-1c").split(".")[0]) > 2000:
                output.delete("1.0", "500.0")
            output.see("end")
            output.configure(state="disabled")
        root.after(100, drain)

    def close():
        stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    emit("先连接 CONTROL 供电并查看 INFO。TARGET 接待测 USB 主机；链路自检不代表 TARGET 已实测通过。")
    refresh()
    drain()
    root.mainloop()


if __name__ == "__main__":
    main()
