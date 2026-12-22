#!/usr/bin/env python3
"""Offline OpenAI-compatible mock provider for verifying the agent tool loop.

Returns: call 1 -> read_file tool call, call 2 -> run_diag tool call,
call 3+ -> final answer. No network needed. Test artifact only.

Run: python scripts/mock_llm_provider.py [--port 8899]
"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

COUNT = 0


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        global COUNT
        json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        COUNT += 1
        if COUNT == 1:
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {
                    "name": "read_file",
                    "arguments": json.dumps({"path": "examples/hid_hello_world.py"})}}]}
        elif COUNT == 2:
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c2", "type": "function", "function": {
                    "name": "run_diag",
                    "arguments": json.dumps({"port": "COM5", "command": "info"})}}]}
        else:
            message = {"role": "assistant",
                       "content": "mock 完成：读取了 hid_hello_world.py 并执行了 info。"}
        out = json.dumps({"choices": [{"message": message}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8899)
    args = parser.parse_args()
    print(f"mock provider on 127.0.0.1:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
