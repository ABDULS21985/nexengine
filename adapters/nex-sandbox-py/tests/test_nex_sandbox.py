"""Comprehensive unit & live HTTP/Unix-socket mock tests for `nex-sandbox`."""

from __future__ import annotations

import asyncio
import base64
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import types
import unittest
from typing import Any, Optional

from nex_sandbox import (
    NexCrewSandboxTool,
    NexLangGraphTool,
    NexOpenAISandboxTool,
    NexSandbox,
    NexSandboxError,
    PoolStats,
    SandboxCredential,
    SandboxRequest,
    SandboxResult,
    create_crewai_sandbox_tool,
    create_langgraph_sandbox_tool,
    create_openai_sandbox_tool,
)


class _MockNexState:
    """Shared state for mock `nexd` HTTP and Unix-socket servers."""

    def __init__(self) -> None:
        self.last_request: Optional[dict[str, Any]] = None
        self.last_headers: dict[str, str] = {}
        self.last_path: Optional[str] = None
        self.next_status: int = 200
        self.next_response: Optional[dict[str, Any]] = None
        self.pool_payload: dict[str, Any] = {
            "ready": 4,
            "target_size": 8,
            "active": 2,
            "hits": 42,
            "misses": 3,
            "reaped": 1,
            "default_image": "python:3.12-slim",
            "default_isolation": "gvisor",
            "namespace": "default",
        }


def _make_handler(state: _MockNexState) -> type[http.server.BaseHTTPRequestHandler]:
    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            state.last_path = self.path
            state.last_headers = {k.lower(): v for k, v in self.headers.items()}
            if state.next_status != 200:
                status = state.next_status
                resp = state.next_response or {"error": "mock error"}
                state.next_status = 200
                state.next_response = None
                self._send_json(status, resp)
                return
            if self.path == "/v1/sandboxes/pool":
                self._send_json(200, state.pool_payload)
                return
            self._send_json(404, {"error": f"not found: {self.path}"})

        def do_POST(self) -> None:  # noqa: N802
            state.last_path = self.path
            state.last_headers = {k.lower(): v for k, v in self.headers.items()}
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            req_json = json.loads(body) if body else {}
            state.last_request = req_json

            if state.next_status != 200:
                status = state.next_status
                resp = state.next_response or {"error": "bad request"}
                state.next_status = 200
                state.next_response = None
                self._send_json(status, resp)
                return

            if self.path != "/v1/sandboxes":
                self._send_json(404, {"error": f"not found: {self.path}"})
                return

            if state.next_response is not None:
                resp = state.next_response
                state.next_response = None
                self._send_json(200, resp)
                return

            # Default echo response: reflects command & echoes any injected files
            extracted: dict[str, str] = {}
            if req_json.get("extract_paths"):
                for p in req_json["extract_paths"]:
                    if req_json.get("files") and p in req_json["files"]:
                        extracted[p] = req_json["files"][p]
                    else:
                        extracted[p] = base64.b64encode(f"extracted:{p}".encode("utf-8")).decode("ascii")

            cmd = req_json.get("command", [])
            stdout = f"ran:{' '.join(cmd)}\n"
            creds = req_json.get("credentials") or []
            cred_events = [
                {"env_var": c["env_var"], "host": c["allowed_hosts"][0], "allowed": True}
                for c in creds
                if c.get("allowed_hosts")
            ]

            self._send_json(
                200,
                {
                    "sandbox_id": "sbx-test-1234",
                    "pool_hit": True,
                    "isolation": req_json.get("isolation") or "gvisor",
                    "exit_code": 0,
                    "stdout": stdout,
                    "duration_ms": 17,
                    "extracted_files": extracted or None,
                    "secrets_redacted": 1 if req_json.get("scrub_secrets") else 0,
                    "egress_events": [],
                    "credential_events": cred_events,
                    "workspace_snapshot_id": "snap-001",
                    "destroyed_at": "2026-12-21T12:00:00Z",
                },
            )

    return _Handler


class _ThreadingUnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class NexSandboxHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _MockNexState()
        handler = _make_handler(self.state)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.api_url = f"http://127.0.0.1:{self.port}"
        self.client = NexSandbox(api_url=self.api_url, token="test-secret-token")

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_execute_full_request_and_auth_header(self) -> None:
        req = SandboxRequest(
            image="python:3.12-slim",
            namespace="agents",
            isolation="firecracker",
            command=["python3", "-c", "print('hi')"],
            env=["FOO=bar"],
            working_dir="/workspace",
            ttl_seconds=45,
            allow_network=True,
            allowed_domains=["api.example.com"],
            scrub_secrets=True,
            cpus=1.5,
            memory_bytes=512 * 1024 * 1024,
        )
        res = self.client.execute(req)

        self.assertIsInstance(res, SandboxResult)
        self.assertTrue(res.ok)
        self.assertEqual(res.sandbox_id, "sbx-test-1234")
        self.assertTrue(res.pool_hit)
        self.assertEqual(res.isolation, "firecracker")
        self.assertEqual(res.exit_code, 0)
        self.assertEqual(res.duration_ms, 17)
        self.assertEqual(res.secrets_redacted, 1)
        self.assertEqual(res.workspace_snapshot_id, "snap-001")
        self.assertEqual(res.destroyed_at, "2026-12-21T12:00:00Z")

        self.assertEqual(self.state.last_headers.get("authorization"), "Bearer test-secret-token")
        assert self.state.last_request is not None
        self.assertEqual(self.state.last_request["namespace"], "agents")
        self.assertEqual(self.state.last_request["isolation"], "firecracker")
        self.assertEqual(self.state.last_request["cpus"], 1.5)
        self.assertEqual(self.state.last_request["memory_bytes"], 512 * 1024 * 1024)
        self.assertEqual(self.state.last_request["allowed_domains"], ["api.example.com"])

    def test_run_python_and_run_shell(self) -> None:
        py_res = self.client.run_python("print(1 + 1)", isolation="gvisor")
        self.assertIn("python3 -c print(1 + 1)", py_res.stdout)
        assert self.state.last_request is not None
        self.assertEqual(self.state.last_request["command"], ["python3", "-c", "print(1 + 1)"])

        sh_res = self.client.run_shell("echo hello", isolation="standard")
        self.assertIn("/bin/sh -c echo hello", sh_res.stdout)
        self.assertEqual(self.state.last_request["command"], ["/bin/sh", "-c", "echo hello"])

    def test_files_base64_roundtrip(self) -> None:
        binary_blob = bytes([0, 1, 2, 254, 255])
        text_content = "hello, world!\n"

        res = self.client.run_python(
            "pass",
            files={
                "/workspace/data.bin": binary_blob,
                "/workspace/note.txt": text_content,
            },
            extract_paths=["/workspace/data.bin", "/workspace/note.txt", "/workspace/out.txt"],
        )

        assert self.state.last_request is not None
        sent_files = self.state.last_request["files"]
        self.assertEqual(
            base64.b64decode(sent_files["/workspace/data.bin"]),
            binary_blob,
        )
        self.assertEqual(
            base64.b64decode(sent_files["/workspace/note.txt"]),
            text_content.encode("utf-8"),
        )

        self.assertEqual(res.extracted_files["/workspace/data.bin"], binary_blob)
        self.assertEqual(res.extracted_files["/workspace/note.txt"], text_content.encode("utf-8"))
        self.assertEqual(res.extracted_files["/workspace/out.txt"], b"extracted:/workspace/out.txt")

    def test_credentials_serialization_and_events(self) -> None:
        cred = SandboxCredential(
            env_var="OPENAI_API_KEY",
            secret="sk-top-secret",
            allowed_hosts=["api.openai.com"],
            allowed_methods=["POST"],
            allowed_paths=["/v1/responses"],
            max_uses=3,
            ttl_seconds=30,
        )
        res = self.client.run_python(
            "print('calling api')",
            allow_network=True,
            allowed_domains=["api.openai.com"],
            credentials=[cred],
            scrub_secrets=True,
        )

        assert self.state.last_request is not None
        sent_creds = self.state.last_request["credentials"]
        self.assertEqual(len(sent_creds), 1)
        self.assertEqual(sent_creds[0]["env_var"], "OPENAI_API_KEY")
        self.assertEqual(sent_creds[0]["secret"], "sk-top-secret")
        self.assertEqual(sent_creds[0]["allowed_hosts"], ["api.openai.com"])
        self.assertEqual(sent_creds[0]["allowed_methods"], ["POST"])
        self.assertEqual(sent_creds[0]["allowed_paths"], ["/v1/responses"])
        self.assertEqual(sent_creds[0]["max_uses"], 3)
        self.assertEqual(sent_creds[0]["ttl_seconds"], 30)

        self.assertEqual(len(res.credential_events), 1)
        self.assertEqual(res.credential_events[0]["env_var"], "OPENAI_API_KEY")
        self.assertEqual(res.secrets_redacted, 1)

    def test_pool_stats(self) -> None:
        stats = self.client.pool_stats()
        self.assertIsInstance(stats, PoolStats)
        self.assertEqual(stats.ready, 4)
        self.assertEqual(stats.target_size, 8)
        self.assertEqual(stats.active, 2)
        self.assertEqual(stats.hits, 42)
        self.assertEqual(stats.misses, 3)
        self.assertEqual(stats.reaped, 1)
        self.assertEqual(stats.default_image, "python:3.12-slim")
        self.assertEqual(stats.default_isolation, "gvisor")
        self.assertEqual(stats.namespace, "default")

    def test_http_error_raises_nex_sandbox_error(self) -> None:
        self.state.next_status = 503
        self.state.next_response = {"error": "sandbox manager is not initialized"}
        with self.assertRaises(NexSandboxError) as ctx:
            self.client.pool_stats()
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("sandbox manager is not initialized", str(ctx.exception))

    def test_env_var_configuration(self) -> None:
        old_url = os.environ.get("NEX_API_URL")
        old_tok = os.environ.get("NEX_API_TOKEN")
        old_sock = os.environ.get("NEX_SOCKET")
        try:
            os.environ["NEX_API_URL"] = self.api_url
            os.environ["NEX_API_TOKEN"] = "env-token-xyz"
            os.environ.pop("NEX_SOCKET", None)

            env_client = NexSandbox()
            stats = env_client.pool_stats()
            self.assertEqual(stats.ready, 4)
            self.assertEqual(self.state.last_headers.get("authorization"), "Bearer env-token-xyz")
        finally:
            if old_url is None:
                os.environ.pop("NEX_API_URL", None)
            else:
                os.environ["NEX_API_URL"] = old_url
            if old_tok is None:
                os.environ.pop("NEX_API_TOKEN", None)
            else:
                os.environ["NEX_API_TOKEN"] = old_tok
            if old_sock is not None:
                os.environ["NEX_SOCKET"] = old_sock


class NexSandboxUnixSocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _MockNexState()
        self.tmpdir = tempfile.TemporaryDirectory(prefix="nex_")
        self.socket_path = os.path.join(self.tmpdir.name, "nexd.sock")
        handler = _make_handler(self.state)
        self.server = _ThreadingUnixHTTPServer(self.socket_path, handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmpdir.cleanup()

    def test_unix_socket_execute_and_pool_stats(self) -> None:
        client = NexSandbox(socket_path=self.socket_path, token="unix-tok")
        res = client.run_python("print('over unix socket')")
        self.assertTrue(res.ok)
        self.assertIn("over unix socket", res.stdout)
        self.assertEqual(self.state.last_headers.get("authorization"), "Bearer unix-tok")

        stats = client.pool_stats()
        self.assertEqual(stats.hits, 42)

    def test_unix_socket_via_env_var(self) -> None:
        old_sock = os.environ.get("NEX_SOCKET")
        try:
            os.environ["NEX_SOCKET"] = self.socket_path
            client = NexSandbox()
            self.assertEqual(client.socket_path, self.socket_path)
            stats = client.pool_stats()
            self.assertEqual(stats.target_size, 8)
        finally:
            if old_sock is None:
                os.environ.pop("NEX_SOCKET", None)
            else:
                os.environ["NEX_SOCKET"] = old_sock


class FrameworkAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _MockNexState()
        handler = _make_handler(self.state)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = NexSandbox(api_url=f"http://127.0.0.1:{self.port}")

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_langgraph_fallback_adapter(self) -> None:
        tool = create_langgraph_sandbox_tool(
            self.client,
            name="run_code",
            isolation="gvisor",
            scrub_secrets=True,
        )
        self.assertIsInstance(tool, NexLangGraphTool)
        self.assertEqual(tool.name, "run_code")
        self.assertIn("code", tool.args_schema["properties"])

        # invoke with dict
        out = tool.invoke({"code": "print('lg')", "language": "python"})
        self.assertIn("python3 -c print('lg')", out)
        self.assertIn("[secrets_redacted=1]", out)

        # invoke with string shorthand
        out_str = tool.invoke("print('shorthand')")
        self.assertIn("print('shorthand')", out_str)

        # direct __call__ with shell
        out_sh = tool("echo hi", language="shell")
        self.assertIn("/bin/sh -c echo hi", out_sh)

        # async ainvoke
        out_async = asyncio.run(tool.ainvoke({"code": "print('async')"}))
        self.assertIn("print('async')", out_async)

    def test_langgraph_nonzero_exit_formatting(self) -> None:
        self.state.next_response = {
            "sandbox_id": "sbx-err",
            "pool_hit": False,
            "isolation": "gvisor",
            "exit_code": 2,
            "stdout": "SyntaxError: invalid syntax\n",
            "duration_ms": 5,
            "destroyed_at": "2026-12-21T12:00:00Z",
        }
        tool = create_langgraph_sandbox_tool(self.client)
        out = tool.invoke({"code": "def ("})
        self.assertIn("SyntaxError", out)
        self.assertIn("[exit_code=2]", out)

    def test_crewai_fallback_adapter(self) -> None:
        tool = create_crewai_sandbox_tool(
            self.client,
            name="crew_exec",
            isolation="firecracker",
            ttl_seconds=25,
        )
        self.assertIsInstance(tool, NexCrewSandboxTool)
        self.assertEqual(tool.name, "crew_exec")
        self.assertTrue(tool.description)

        out1 = tool._run(code="print('crew1')")
        self.assertIn("python3 -c print('crew1')", out1)
        assert self.state.last_request is not None
        self.assertEqual(self.state.last_request["isolation"], "firecracker")
        self.assertEqual(self.state.last_request["ttl_seconds"], 25)

        out2 = tool.run({"code": "echo crew2", "language": "shell"})
        self.assertIn("/bin/sh -c echo crew2", out2)

        out3 = tool.run("print('positional')")
        self.assertIn("print('positional')", out3)

    def test_openai_agents_fallback_adapter(self) -> None:
        tool = create_openai_sandbox_tool(
            self.client,
            name="openai_sandbox",
            isolation="gvisor",
        )
        self.assertIsInstance(tool, NexOpenAISandboxTool)

        spec = tool.to_openai_tool_spec()
        self.assertEqual(spec["type"], "function")
        fn = spec["function"]
        self.assertEqual(fn["name"], "openai_sandbox")
        self.assertEqual(fn["parameters"]["type"], "object")
        self.assertEqual(fn["parameters"]["required"], ["code"])
        self.assertFalse(fn["parameters"]["additionalProperties"])

        out = tool.handle_tool_call(
            json.dumps({"code": "print('from openai')", "extract_paths": ["/tmp/res.txt"]})
        )
        self.assertIn("python3 -c print('from openai')", out)
        self.assertIn("[extracted_files: /tmp/res.txt", out)

        out_call = tool("ls -la", language="shell")
        self.assertIn("/bin/sh -c ls -la", out_call)

    def test_openai_agents_native_function_tool_path(self) -> None:
        """Verify create_openai_sandbox_tool delegates to agents.function_tool when present."""
        fake_agents = types.ModuleType("agents")

        class _FakeFunctionTool:
            def __init__(self, fn: Any, name: str, description: str) -> None:
                self.fn = fn
                self.name = name
                self.description = description

        def _fake_function_tool(
            fn: Any,
            *,
            name_override: str = "",
            description_override: str = "",
        ) -> _FakeFunctionTool:
            return _FakeFunctionTool(fn, name_override, description_override)

        fake_agents.function_tool = _fake_function_tool  # type: ignore[attr-defined]
        old_mod = sys.modules.get("agents")
        sys.modules["agents"] = fake_agents
        try:
            tool = create_openai_sandbox_tool(self.client, name="native_oa")
            self.assertIsInstance(tool, _FakeFunctionTool)
            self.assertEqual(tool.name, "native_oa")
            res = tool.fn(code="print('native')")
            self.assertIn("print('native')", res)
        finally:
            if old_mod is None:
                sys.modules.pop("agents", None)
            else:
                sys.modules["agents"] = old_mod


if __name__ == "__main__":
    unittest.main()
