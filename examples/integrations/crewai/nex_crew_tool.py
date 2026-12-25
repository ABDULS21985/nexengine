"""Drop-in CrewAI tool backed by `nex sandbox exec` with per-binary L7 egress scoping."""
from __future__ import annotations

import os
import subprocess
from typing import Optional, Tuple

try:
    from crewai.tools import BaseTool
except ImportError:
    class BaseTool:  # type: ignore[no-redef]
        def __init__(self, **kwargs: object) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)


def _safe_env() -> dict[str, str]:
    return {k: os.environ[k] for k in ("PATH", "HOME", "NEX_SOCKET") if k in os.environ}


class NexCodeExecTool(BaseTool):
    """Run CrewAI agent code in an isolated NexEngine sandbox with scoped L7 egress."""

    name: str = "nex_code_exec"
    description: str = "Execute Python code inside an isolated NexEngine sandbox with scoped egress."
    image: str = "python:3.12-alpine"
    isolation: str = "microvm"
    ttl: int = 30
    egress_mode: str = "enforce"
    binary_rules: Tuple[str, ...] = ("python3=pypi.org",)
    ro_paths: Tuple[str, ...] = ()
    rw_paths: Tuple[str, ...] = ()
    nex_bin: str = "nex"
    timeout: Optional[int] = None

    def _run(self, code: str) -> str:
        cmd = [
            self.nex_bin, "sandbox", "exec",
            "--image", self.image, "--isolation", self.isolation,
            "--ttl", str(self.ttl), "--egress-mode", self.egress_mode,
            *[a for r in self.binary_rules for a in ("--binary-rule", r)],
            *[a for p in self.ro_paths for a in ("--ro-path", p)],
            *[a for p in self.rw_paths for a in ("--rw-path", p)],
            "--", "python3", "-c", code,
        ]
        proc = subprocess.run(cmd, env=_safe_env(), capture_output=True, text=True, timeout=self.timeout or self.ttl + 10, check=False)
        return proc.stdout.strip() if proc.returncode == 0 else f"error ({proc.returncode}): {proc.stderr.strip()}"
