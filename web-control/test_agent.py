import json
import sys
import unittest
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(WEB_DIR))
import agent  # noqa: E402


class FakeHub:
    def __init__(self):
        self.events = []

    def publish(self, channel, payload):
        self.events.append((channel, payload))


class FakeOps:
    def __init__(self):
        self.calls = []

    def __getitem__(self, name):
        return getattr(self, name)

    def state(self):
        self.calls.append(("state", {}))
        return {"running": False, "job": None, "ports": []}

    def diag(self, args):
        self.calls.append(("diag", args))
        return {"command": args["command"], "returncode": 0}

    def run(self, args):
        self.calls.append(("run", args))
        return {"started": True}

    def stop(self):
        self.calls.append(("stop", {}))
        return {"stopped": True}

    def fuzz(self, args):
        self.calls.append(("fuzz", args))
        return {"run_id": "test-run"}


class ScriptedAgent(agent.Agent):
    def __init__(self, hub, ops, replies):
        super().__init__(hub, ops)
        self.replies = list(replies)

    def _chat(self, config, messages):
        return self.replies.pop(0)


def tool_call(name, args, call_id="call-1"):
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    ]}}]}


def final(text="done"):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


class AgentTests(unittest.TestCase):
    def test_run_fuzz_maps_mode_without_confirmation_gate(self):
        ops = FakeOps()
        subject = agent.Agent(FakeHub(), ops)
        result = subject._tool("run_fuzz", {"port": "COM5", "base": "hid", "mode": "stage"})
        self.assertIn("test-run", result)
        payload = ops.calls[-1][1]
        self.assertEqual(payload["model"], "stage")
        self.assertNotIn("confirm_test_host", payload)

    def test_invalid_fuzz_args_are_rejected(self):
        subject = agent.Agent(FakeHub(), FakeOps())
        with self.assertRaisesRegex(ValueError, "mode"):
            subject._tool("run_fuzz", {"port": "COM5", "base": "hid"})

    def test_start_device_flattens_params(self):
        ops = FakeOps()
        subject = agent.Agent(FakeHub(), ops)
        subject._tool("start_device", {"port": "COM5", "device": "hello", "params": {"text": "hi"}})
        self.assertEqual(ops.calls[-1][1]["text"], "hi")
        self.assertNotIn("params", ops.calls[-1][1])

    def test_write_path_traversal_is_rejected(self):
        subject = agent.Agent(FakeHub(), FakeOps())
        with self.assertRaises(PermissionError):
            subject._resolve("../outside.txt", write=True)

    def test_search_docs_returns_product_evidence(self):
        subject = agent.Agent(FakeHub(), FakeOps())
        result = subject._search_docs("HID SET_IDLE", limit=3)
        self.assertIn("SET_IDLE", result)
        self.assertIn(":", result)

    def test_usb2shell_device_is_offered(self):
        self.assertIn("usb2shell", agent.DEVICE_IDS)
        self.assertIn("usb2shell_chain", agent.DEVICE_IDS)
        self.assertIn("CVE-2026-98232", agent.KNOWLEDGE)
        ops = FakeOps()
        subject = agent.Agent(FakeHub(), ops)
        subject._tool("start_device", {"port": "COM5", "device": "usb2shell",
                                       "params": {"bd6": 55, "offset": -1}})
        payload = ops.calls[-1][1]
        self.assertEqual(payload["device"], "usb2shell")
        self.assertEqual(payload["bd6"], 55)
        self.assertEqual(payload["offset"], -1)

    def test_server_registry_exposes_usb2shell_chain(self):
        import server
        spec = server.DEVICES["usb2shell_chain"]
        self.assertEqual(spec["script"], "usb2shell_chain.py")
        fields = {field["name"]: field for field in spec["fields"]}
        self.assertEqual(set(fields), {"mode", "target", "cmd", "calib"})
        for field in fields.values():
            server.validate_field(field, field["default"])

    def test_server_registry_exposes_usb2shell(self):
        import server
        spec = server.DEVICES["usb2shell"]
        self.assertEqual(spec["script"], "usb2shell.py")
        self.assertTrue(spec["detail"])
        fields = {field["name"]: field for field in spec["fields"]}
        self.assertEqual(set(fields), {"bd6", "bd10", "offset"})
        for field in fields.values():
            server.validate_field(field, field["default"])

    def test_tool_loop_runs_state_then_final_answer(self):
        hub = FakeHub()
        ops = FakeOps()
        subject = ScriptedAgent(hub, ops, [tool_call("get_state", {}), final("台架空闲")])
        subject._run("检查台架", {"base_url": "mock", "model": "mock", "max_tool_rounds": 4})
        roles = [payload["role"] for _, payload in hub.events]
        self.assertIn("tool", roles)
        self.assertIn("toolresult", roles)
        self.assertIn("assistant", roles)
        self.assertEqual(roles[-1], "done")
        self.assertEqual(subject.history[-1]["content"], "台架空闲")

    def test_tool_error_is_fed_back_to_model(self):
        hub = FakeHub()
        subject = ScriptedAgent(hub, FakeOps(), [
            tool_call("run_fuzz", {"port": "COM5", "base": "hid"}),
            final("缺少 mode，已停止"),
        ])
        subject._run("运行 fuzz", {"base_url": "mock", "model": "mock", "max_tool_rounds": 4})
        tool_results = [payload["text"] for _, payload in hub.events if payload["role"] == "toolresult"]
        self.assertTrue(any("ERROR" in item and "mode" in item for item in tool_results))

    def test_tool_loop_limit_is_reported(self):
        hub = FakeHub()
        subject = ScriptedAgent(hub, FakeOps(), [tool_call("get_state", {})])
        subject._run("检查台架", {"base_url": "mock", "model": "mock", "max_tool_rounds": 1})
        errors = [payload["text"] for _, payload in hub.events if payload["role"] == "error"]
        self.assertTrue(any("超过 1 轮" in item for item in errors))


if __name__ == "__main__":
    unittest.main()
