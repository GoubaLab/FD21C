#!/usr/bin/env python3
"""Product-aware AI agent for the FD21C bench console."""

import json
import re
import threading
import urllib.request
from pathlib import Path

import messages

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(__file__).resolve().parent / "agent.json"
DEFAULT_WRITE_DIRS = ["examples", "scripts", "web-control", "docs"]
READ_DATA_DIRS = ["fuzz-results", "web-control-runs", "demos"]
REFERENCE_DIRS = [ROOT.parent / "facedancer-main", ROOT.parent / "umap2-master",
                  ROOT.parent / "raw-gadget-master"]
DEVICE_IDS = ("hello", "keyboard", "composite", "loopback", "mass_storage", "usb2shell",
              "usb2shell_chain", "tesla_isw", "mouse", "gps", "badusb", "ftdi", "hackrf")
DIAG_COMMANDS = ("info", "status", "uid", "selftest", "ping", "leds", "recover")
FUZZ_BASES = ("vendor", "hid", "msc", "cdc", "uas")
FUZZ_MODES = ("legacy", "model", "stage")

KNOWLEDGE = """你是 FD21C RevC4.6 的产品工程 Agent。你的任务是帮助用户完成 USB 设备仿真、主机 fuzz、结果分析和受控代码修改。

【事实基线】
- MCU：CH32V305RBT6，144MHz，USBFS 48MHz，Flash 128KiB，RAM 32KiB。
- USB：TARGET 只有全速 Device 模式；端点 1..7，单包最大 64B；不支持 HS/SS/iso/USB Host/远程唤醒。
- PCB：CONTROL 经 CH341A 串口供电和命令；TARGET 是纯设备口，只检测 VBUS，不输出 5V。
- 协议：INFO/STATE/UID/PING/LEDS/CONFIGURE/EP_WRITE/GET_EVENT；115200 识别，默认协商 921600。
- 看门狗：CONTROL 静默 5 秒摘除 TARGET；异常恢复需要 5.25 秒静默。
- 当前 Fuzz 是设备侧 fuzz：板子模拟畸形 USB 设备，测试目标主机的 USB 栈。
- UMAP2 的核心也是设备侧主机 fuzz；本项目已实现 stage/per-occurrence、字段/结构变异、基线探针、trace 和重放。
- 当前未实现：多 stage 会话图、完整 audio/hub/CCID 类模板、真实 victim 心跳、kitty monitors/RPC。
- CH374/MAX3421E 是可选 Host/MITM 硬件，不属于当前板子；不要假装它已经存在。

【已知修复】
- keyboard GET_INTERFACE 与 HID SET_IDLE 冲突；报告需要 service_proxy 泵。
- 配置描述符不能声明 remote wakeup/500mA；MSC Bulk-Only Reset 是 OUT class 0xFF。
- MSC INQUIRERY additional length、MODE SENSE 头长度和 CSW residue 必须自洽。
- usb2shell（CVE-2026-98232）：examples/usb2shell.py 模拟 UAS 设备，目标内核自动扫描时把 64 字节栈通过 MODE SELECT 回传给设备；必须用 UAS（BOT 的 usb-storage 会禁用 RSOC/VPD）。Web「设备仿真」页可启动并在泄露面板查看 hex/内核地址。
- tesla_isw：examples/tesla_isw.py 模拟带 Intel ISW 元数据的 U 盘（LBA N-2 签名 + E:REMOVE_CMD），复现受影响 Tesla build 的 udev REMOVE_CMD 路径；仅授权测试，见 docs/tesla-isw-remove-cmd.md。
- usb2shell_chain（完整链）：examples/usb2shell_chain.py 是完整 root 链规划/参考实现（KASLR → sdev 重定向 → 伪造结构 → 拔盘回调 → 命令），需按目标内核填 calib.json；方案见 docs/usb2shell-root-chain.md。

【工作流】
1. 先明确用户目标：测目标主机、测真实 USB 设备、分析结果，还是改代码。
2. 硬件任务先调用 get_state/run_diag；不要仅凭脚本存在判断板子 ready。
3. 需要产品细节时先 search_docs/read_file，给出文件依据；禁止编造寄存器、引脚和实测结论。
4. 修改代码前读取原文件，说明要改哪个文件和原因；只做最小必要修改。
5. Fuzz 先确认项目、基设备和模式；stage 模式需要基线。运行前说明目标主机可能卡死，但不要增加确认门禁。
6. 执行后必须验证：诊断命令、trace、报告或测试结果；离线测试不能算作实板成功。
7. 最终用中文给出：做了什么、证据、仍缺什么、下一步。

【工具与权限】
- 读文件限产品目录、结果目录和已配置参考源码；写文件限 write_dirs。
- 不碰 .venv、Binaries、固件二进制；固件 C 源码不在包内。
- run_fuzz 的 mode 是 legacy/model/stage，base 是 vendor/hid/msc/cdc/uas。uas 是 UAS+CDL 专用种子，覆盖 CVE-2026-98232（BOT 的 msc 到不了该路径）。
- 不把工具失败伪装成成功；不确定时明确说不确定。"""


def _function(name, description, properties, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)}}}


TOOLS = [
    _function("search_docs", "按关键词搜索产品文档、示例和报告，返回路径、行号和片段。",
              {"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}},
              ("query",)),
    _function("read_file", "按行读取允许目录内的文本文件。",
              {"path": {"type": "string"}, "offset": {"type": "integer", "minimum": 0},
               "limit": {"type": "integer", "minimum": 1, "maximum": 300}}, ("path",)),
    _function("list_dir", "列出允许目录内的文件和子目录。",
              {"path": {"type": "string"}}, ("path",)),
    _function("edit_file", "精确替换文件中的唯一文本；old 必须存在且仅出现一次。",
              {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
              ("path", "old", "new")),
    _function("write_file", "在 write_dirs 内新建或覆盖文本文件。",
              {"path": {"type": "string"}, "content": {"type": "string"}}, ("path", "content")),
    _function("run_diag", "执行 info/status/uid/selftest/ping/leds/recover 诊断。",
              {"port": {"type": "string"}, "command": {"type": "string", "enum": list(DIAG_COMMANDS)},
               "mask": {"type": "integer", "minimum": 0, "maximum": 3},
               "payload": {"type": "string"}}, ("port", "command")),
    _function("start_device", "启动一个设备仿真任务，占用 CONTROL。",
              {"port": {"type": "string"}, "device": {"type": "string", "enum": list(DEVICE_IDS)},
               "params": {"type": "object"}}, ("port", "device")),
    _function("stop_job", "停止当前仿真或 Fuzz 任务。", {}),
    _function("run_fuzz", "运行设备侧 Fuzz；会向 TARGET 上的目标主机注入畸形 USB 行为。",
              {"port": {"type": "string"}, "base": {"type": "string", "enum": list(FUZZ_BASES)},
               "mode": {"type": "string", "enum": list(FUZZ_MODES)},
               "cases": {"type": "integer", "minimum": 1, "maximum": 5000},
               "timeout": {"type": "integer", "minimum": 5, "maximum": 120},
               "seed": {"type": "integer", "minimum": 0}, "count_cap": {"type": "integer", "minimum": 1, "maximum": 10},
               "probe_every": {"type": "integer", "minimum": 0, "maximum": 100},
               "project": {"type": "string"}}, ("port", "base", "mode")),
    _function("read_trace", "读取 JSONL trace 尾部事件。",
              {"path": {"type": "string"}, "tail": {"type": "integer", "minimum": 1, "maximum": 500}},
              ("path",)),
    _function("get_state", "读取当前任务、串口和运行状态。", {}),
]

DEFAULT_CONFIG = {
    "base_url": "", "model": "", "api_key": "", "write_dirs": DEFAULT_WRITE_DIRS,
    "temperature": 0.2, "timeout": 120, "max_tool_rounds": 16,
}


def load_config():
    config = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                config.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return config


def save_config(config):
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Agent:
    def __init__(self, hub, ops):
        self.hub = hub
        self.ops = ops
        self.history = []
        self.stop = threading.Event()
        self.thread = None

    def emit(self, role, text):
        self.hub.publish("agent", {"role": role, "text": str(text)})

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, message):
        if self.busy():
            raise RuntimeError(messages.t("ag.agent_busy"))
        config = load_config()
        if not config.get("base_url") or not config.get("model"):
            raise RuntimeError(messages.t("ag.no_provider"))
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, args=(message, config), daemon=True)
        self.thread.start()

    def _read_roots(self):
        config = load_config()
        roots = [ROOT / name for name in config.get("write_dirs", DEFAULT_WRITE_DIRS)]
        roots.extend(ROOT / name for name in READ_DATA_DIRS)
        roots.extend(path.resolve() for path in REFERENCE_DIRS if path.exists())
        return roots

    def _resolve(self, raw, write=False):
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(messages.t("ag.path_required"))
        path = Path(raw)
        if not path.is_absolute():
            path = ROOT / path
        path = path.resolve()
        config = load_config()
        allowed = [ROOT / name for name in config.get("write_dirs", DEFAULT_WRITE_DIRS)]
        roots = allowed if write else self._read_roots()
        if not any(path == root or root in path.parents for root in roots):
            raise PermissionError(messages.t("ag.path_not_allowed", path=path))
        return path

    def _search_sources(self):
        paths = [ROOT / "README.md", ROOT / "使用说明书.md"]
        paths.extend(sorted((ROOT / "docs").glob("*.md")))
        paths.extend(sorted((ROOT / "examples").glob("*.py")))
        paths.extend(sorted((ROOT / "host" / "fd21c").glob("*.py")))
        paths.extend(sorted((ROOT / "fuzz-results").glob("*/report.md"))[:80])
        return [path for path in paths if path.is_file()]

    def _search_docs(self, query, limit=6):
        terms = [term.lower() for term in re.findall(r"[A-Za-z0-9_./-]{2,}|[\u4e00-\u9fff]{2,}", query)]
        if not terms:
            raise ValueError(messages.t("ag.query_too_short"))
        scored = []
        for path in self._search_sources():
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            lowered = [line.lower() for line in lines]
            best = None
            for index, line in enumerate(lowered):
                score = sum(3 if term in line else 0 for term in terms)
                if score:
                    context = sum(term in "\n".join(lowered[max(0, index - 3):index + 4]) for term in terms)
                    candidate = (score + context, index)
                    if best is None or candidate > best:
                        best = candidate
            if best:
                scored.append((best[0], path, best[1], lines))
        scored.sort(key=lambda item: (-item[0], str(item[1])))
        results = []
        for score, path, index, lines in scored[:limit]:
            start = max(0, index - 2)
            end = min(len(lines), index + 5)
            snippet = "\n".join(f"{number + 1}: {lines[number]}" for number in range(start, end))
            results.append(f"{path.relative_to(ROOT)} (score={score})\n{snippet[:1200]}")
        return "\n\n".join(results) if results else messages.t("ag.no_docs_found")

    def _validate_args(self, name, args):
        if not isinstance(args, dict):
            raise ValueError(messages.t("ag.args_must_be_object"))
        schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in TOOLS}
        schema = schemas[name]
        for key in schema.get("required", []):
            if key not in args:
                raise ValueError(messages.t("ag.missing_required", arg=key))
        for key, value in args.items():
            spec = schema.get("properties", {}).get(key)
            if not spec:
                continue
            kind = spec.get("type")
            if kind == "string" and not isinstance(value, str):
                raise ValueError(messages.t("ag.must_be_string", arg=key))
            if kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
                raise ValueError(messages.t("ag.must_be_integer", arg=key))
            if kind == "object" and not isinstance(value, dict):
                raise ValueError(messages.t("ag.must_be_object", arg=key))
            if "enum" in spec and value not in spec["enum"]:
                raise ValueError(messages.t("ag.must_be_enum", arg=key, enum=spec["enum"]))
            if "minimum" in spec and value < spec["minimum"]:
                raise ValueError(messages.t("ag.must_be_min", arg=key, minimum=spec["minimum"]))
            if "maximum" in spec and value > spec["maximum"]:
                raise ValueError(messages.t("ag.must_be_max", arg=key, maximum=spec["maximum"]))

    def _tool(self, name, args):
        if name not in {tool["function"]["name"] for tool in TOOLS}:
            raise ValueError(messages.t("ag.unknown_tool", name=name))
        self._validate_args(name, args)
        if name == "search_docs":
            return self._search_docs(args["query"], args.get("limit", 6))
        if name == "read_file":
            path = self._resolve(args["path"])
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            offset = args.get("offset", 0)
            limit = args.get("limit", 160)
            end = min(len(lines), offset + limit)
            body = "\n".join(f"{index + 1}: {lines[index]}" for index in range(offset, end))
            return f"{path.relative_to(ROOT)} · lines {offset + 1}-{end}\n{body[:20000]}"
        if name == "list_dir":
            path = self._resolve(args["path"])
            entries = sorted(path.iterdir(), key=lambda item: item.name.lower())
            return "\n".join(f"{item.name}{'/' if item.is_dir() else ''}" for item in entries[:300])
        if name == "edit_file":
            path = self._resolve(args["path"], write=True)
            text = path.read_text(encoding="utf-8")
            if text.count(args["old"]) != 1:
                raise ValueError(messages.t("ag.edit_old_not_unique"))
            path.write_text(text.replace(args["old"], args["new"]), encoding="utf-8")
            return f"edited {path.relative_to(ROOT)}"
        if name == "write_file":
            if len(args["content"]) > 200000:
                raise ValueError(messages.t("ag.content_too_large"))
            path = self._resolve(args["path"], write=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(args["content"], encoding="utf-8")
            return f"wrote {path.relative_to(ROOT)} ({len(args['content'])} chars)"
        if name == "read_trace":
            lines = self._resolve(args["path"]).read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(lines[-args.get("tail", 40):])
        if name == "run_diag":
            return json.dumps(self.ops["diag"](args), ensure_ascii=False)[:8000]
        if name == "start_device":
            payload = dict(args)
            params = payload.pop("params", {})
            payload.update(params)
            return json.dumps(self.ops["run"](payload), ensure_ascii=False)[:3000]
        if name == "stop_job":
            return json.dumps(self.ops["stop"](), ensure_ascii=False)[:2000]
        if name == "run_fuzz":
            payload = dict(args)
            payload["model"] = payload.pop("mode")
            return json.dumps(self.ops["fuzz"](payload), ensure_ascii=False)[:3000]
        if name == "get_state":
            return json.dumps(self.ops["state"](), ensure_ascii=False)[:5000]
        raise ValueError(messages.t("ag.unknown_tool", name=name))

    def _runtime_context(self):
        try:
            snapshot = self.ops["state"]()
            return json.dumps(snapshot, ensure_ascii=False)[:5000]
        except Exception as exc:
            return f"状态读取失败：{type(exc).__name__}: {exc}"

    def _chat(self, config, convo):
        base = config["base_url"].rstrip("/")
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        body = json.dumps({"model": config["model"], "messages": convo,
                           "tools": TOOLS, "temperature": config.get("temperature", 0.2)}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if config.get("api_key"):
            headers["Authorization"] = "Bearer " + config["api_key"]
        request = urllib.request.Request(url, data=body, headers=headers)
        with urllib.request.urlopen(request, timeout=config.get("timeout", 120)) as response:
            reply = json.loads(response.read().decode("utf-8"))
        if not reply.get("choices"):
            raise ValueError(messages.t("ag.provider_no_choices"))
        return reply

    @staticmethod
    def _tool_summary(name, args):
        summary = dict(args)
        if "content" in summary:
            summary["content"] = f"<{len(summary['content'])} chars>"
        if "old" in summary:
            summary["old"] = summary["old"][:120]
        if "new" in summary:
            summary["new"] = summary["new"][:120]
        return f"{name} {json.dumps(summary, ensure_ascii=False)[:500]}"

    def _run(self, message, config):
        self.emit("user", message)
        self.history.append({"role": "user", "content": message})
        runtime = self._runtime_context()
        system = KNOWLEDGE + "\n\n【当前台架实时状态】\n" + runtime
        convo = [{"role": "system", "content": system}] + self.history[-20:]
        max_rounds = max(1, min(int(config.get("max_tool_rounds", 16)), 40))
        try:
            for _ in range(max_rounds):
                if self.stop.is_set():
                    raise RuntimeError(messages.t("ag.stopped"))
                reply = self._chat(config, convo)
                choice = reply["choices"][0].get("message") or {}
                calls = choice.get("tool_calls") or []
                if choice.get("content"):
                    self.emit("plan" if calls else "assistant", choice["content"])
                convo.append(choice)
                if not calls:
                    text = choice.get("content") or messages.t("ag.provider_no_text")
                    self.history.append({"role": "assistant", "content": text})
                    if not choice.get("content"):
                        self.emit("assistant", text)
                    return
                for call in calls:
                    if self.stop.is_set():
                        raise RuntimeError(messages.t("ag.stopped"))
                    name = call.get("function", {}).get("name", "")
                    try:
                        args = json.loads(call.get("function", {}).get("arguments") or "{}")
                    except json.JSONDecodeError as exc:
                        args = {}
                        result = f"ERROR JSONDecodeError: {exc}"
                    else:
                        self.emit("tool", self._tool_summary(name, args))
                        try:
                            result = self._tool(name, args)
                        except Exception as exc:
                            result = f"ERROR {type(exc).__name__}: {exc}"
                    shown = str(result)
                    self.emit("toolresult", shown[:1800])
                    convo.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": shown[:12000]})
            raise RuntimeError(messages.t("ag.tool_loop_limit", n=max_rounds))
        except Exception as exc:
            self.emit("error", f"{type(exc).__name__}: {exc}")
        finally:
            self.emit("done", "")
