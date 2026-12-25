"""Anthropic tool-use loop backed by `nex sandbox exec` with per-binary L7 egress."""
from __future__ import annotations

import os
import subprocess
from typing import Any, List, Tuple

SANDBOX_TOOL: dict[str, Any] = {
    "name": "nex_sandbox_exec",
    "description": "Execute Python code inside an isolated NexEngine sandbox with scoped egress.",
    "input_schema": {
        "type": "object",
        "properties": {"code": {"type": "string", "description": "Python snippet to execute."}},
        "required": ["code"],
    },
}

def _safe_env() -> dict[str, str]:
    return {k: os.environ[k] for k in ("PATH", "HOME", "NEX_SOCKET") if k in os.environ}

def run_nex_sandbox(
    code: str, *, image: str = "python:3.12-alpine", isolation: str = "microvm", ttl: int = 30,
    binary_rules: Tuple[str, ...] = ("python3=api.anthropic.com",),
    ro_paths: Tuple[str, ...] = (), rw_paths: Tuple[str, ...] = (), nex_bin: str = "nex",
) -> str:
    cmd = [
        nex_bin, "sandbox", "exec", "--image", image, "--isolation", isolation,
        "--ttl", str(ttl), "--egress-mode", "enforce",
        *[a for r in binary_rules for a in ("--binary-rule", r)],
        *[a for p in ro_paths for a in ("--ro-path", p)],
        *[a for p in rw_paths for a in ("--rw-path", p)],
        "--", "python3", "-c", code,
    ]
    proc = subprocess.run(cmd, env=_safe_env(), capture_output=True, text=True, timeout=ttl + 10, check=False)
    return proc.stdout.strip() if proc.returncode == 0 else f"error ({proc.returncode}): {proc.stderr.strip()}"

def run_tool_loop(client: Any, prompt: str, model: str = "claude-sonnet-4-20250514", **sbx_opts: Any) -> Any:
    messages: List[dict[str, Any]] = [{"role": "user", "content": prompt}]
    while True:
        resp = client.messages.create(model=model, max_tokens=1024, tools=[SANDBOX_TOOL], messages=messages)
        if resp.stop_reason != "tool_use":
            return resp
        messages.append({"role": "assistant", "content": resp.content})
        results = [{"type": "tool_result", "tool_use_id": b.id, "content": run_nex_sandbox(str(b.input.get("code", "")), **sbx_opts)} for b in resp.content if b.type == "tool_use"]
        messages.append({"role": "user", "content": results})
