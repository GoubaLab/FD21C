"""Small Tk launcher; all board IO and subprocess reads stay off the UI thread."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading

from .cli import list_ports, selftest
from .client import Client
from .recovery import recover_link
from .messages import t, normalize_lang


def script_command(port, baud, script, *, prefill=False, request_log="", lang="zh"):
    if not port.strip() or not Path(script).is_file():
        raise ValueError(t("gui.need_port_and_script", lang))
    command = [sys.executable, "-u", "-m", "fd21c.runner", "--port", port.strip(), "--baud", str(baud)]
    if prefill:
        command.append("--prefill-in")
    if request_log.strip():
        command += ["--log", request_log.strip()]
    command.append(str(script))
    return command


def proxy_command(port, baud, vid, pid, serial_number="", *, dry_run=False, request_log="", lang="zh"):
    """Build an explicit-device command without shell interpolation or device IO."""
    values = []
    for label, value in (("VID", vid), ("PID", pid)):
        try:
            number = int(value.strip(), 16)
        except ValueError as exc:
            raise ValueError(t("gui.hex_required", lang, label=label)) from exc
        if not 0 <= number <= 0xFFFF:
            raise ValueError(t("gui.hex_range", lang, label=label))
        values.append(f"0x{number:04x}")
    if not dry_run and not port.strip():
        raise ValueError(t("gui.need_port", lang))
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

    # Desktop GUI has no browser localStorage; pick language from the environment.
    lang = normalize_lang(os.environ.get("FD21C_LANG", "zh"))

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
    ttk.Label(form, text=t("gui.label_control_port", lang)).grid(row=0, column=0, sticky="w")
    ports = ttk.Combobox(form, textvariable=port, width=45)
    ports.grid(row=0, column=1, sticky="ew")

    def refresh():
        ports["values"] = [entry["port"] for entry in list_ports()]

    ttk.Button(form, text=t("gui.btn_refresh", lang), command=refresh).grid(row=0, column=2, padx=6)
    ttk.Combobox(form, textvariable=baud, values=("921600", "1500000", "2000000", "115200"), width=9,
                 state="readonly").grid(row=0, column=3)
    ttk.Label(form, text=t("gui.label_script", lang)).grid(row=1, column=0, sticky="w", pady=10)
    ttk.Entry(form, textvariable=script, width=45).grid(row=1, column=1, sticky="ew")

    def choose():
        path = filedialog.askopenfilename(filetypes=[("Python", "*.py")])
        if path:
            script.set(path)

    ttk.Button(form, text=t("gui.btn_choose_script", lang), command=choose).grid(row=1, column=2)
    ttk.Checkbutton(form, text=t("gui.chk_prefill", lang), variable=prefill).grid(row=2, column=1, sticky="w")
    ttk.Label(form, text=t("gui.note_baud", lang), foreground="#555555").grid(row=3, column=1, sticky="w", pady=6)
    ttk.Checkbutton(form, text=t("gui.chk_proxy", lang), variable=proxy_mode).grid(row=4, column=1, sticky="w")
    proxy_fields = ttk.Frame(form)
    proxy_fields.grid(row=5, column=0, columnspan=4, sticky="ew", pady=8)
    for label, value, width in ((t("gui.label_vid", lang), proxy_vid, 10), ("PID", proxy_pid, 10),
                                (t("gui.label_serial_opt", lang), proxy_serial, 24)):
        ttk.Label(proxy_fields, text=label).pack(side="left", padx=(0, 5))
        ttk.Entry(proxy_fields, textvariable=value, width=width).pack(side="left", padx=(0, 12))
    ttk.Label(form, text=t("gui.note_proxy_wiring", lang),
              foreground="#555555").grid(row=6, column=0, columnspan=4, sticky="w")
    ttk.Label(form, text=t("gui.label_request_log", lang)).grid(row=7, column=0, sticky="w", pady=8)
    ttk.Entry(form, textvariable=request_log).grid(row=7, column=1, sticky="ew")

    def choose_log():
        path = filedialog.asksaveasfilename(defaultextension=".jsonl", filetypes=[("JSONL", "*.jsonl")])
        if path:
            request_log.set(path)

    ttk.Button(form, text=t("gui.btn_choose_new_file", lang), command=choose_log).grid(row=7, column=2)
    ttk.Label(form, text=t("gui.note_log", lang),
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
                emit(t("gui.recovering", lang))
                result = recover_link(selected, baud=speed)
                emit(json.dumps(result, indent=2, ensure_ascii=False))
                return
            with Client.open(selected, baud=speed) as client:
                result = asdict(client.info()) if action == "info" else client.state().as_dict() if action == "status" else selftest(client)
                result["session_baud"] = client.transport.baud
                emit(json.dumps(result, indent=2, ensure_ascii=False))
        except Exception as exc:
            emit(t("gui.error_prefix", lang, exc=exc))
        finally:
            busy = False

    def inspect(action):
        nonlocal busy
        if process and process.poll() is None or busy:
            messagebox.showinfo(t("gui.dlg_busy_title", lang), t("gui.dlg_busy_body", lang))
            return
        if not port.get().strip():
            messagebox.showinfo(t("gui.dlg_pick_title", lang), t("gui.dlg_pick_body", lang))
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
            emit(t("gui.proc_exit", lang, code=active.wait()))

        threading.Thread(target=read_output, daemon=True).start()

    def start(dry_run=False):
        nonlocal process
        if (process and process.poll() is None) or busy:
            return
        try:
            if proxy_mode.get() or dry_run:
                command = proxy_command(port.get(), baud.get(), proxy_vid.get(), proxy_pid.get(),
                                        proxy_serial.get(), dry_run=dry_run, request_log=request_log.get(), lang=lang)
            else:
                command = script_command(port.get(), baud.get(), script.get(),
                                         prefill=prefill.get(), request_log=request_log.get(), lang=lang)
            launch(command)
        except (ValueError, OSError) as exc:
            messagebox.showerror(t("gui.dlg_launch_fail_title", lang), str(exc))

    def stop():
        if process and process.poll() is None:
            process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)

    for text_label, callback in (("INFO", lambda: inspect("info")), (t("gui.btn_status", lang), lambda: inspect("status")),
                                 (t("gui.btn_selftest", lang), lambda: inspect("selftest")), (t("gui.btn_recover", lang), lambda: inspect("recover")),
                                 (t("gui.btn_check_proxy", lang), lambda: start(True)),
                                 (t("gui.btn_start", lang), start), (t("gui.btn_stop", lang), stop)):
        ttk.Button(actions, text=text_label, command=callback).pack(side="left", padx=(0, 8))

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
    emit(t("gui.hint_bottom", lang))
    refresh()
    drain()
    root.mainloop()


if __name__ == "__main__":
    main()
