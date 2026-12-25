#!/usr/bin/env python3
"""Drop-in Python example: spin up an isolated NexEngine sandbox, run agent code, and tear down."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import uuid

# Allow running directly from the repository without `pip install -e sdk/python`.
REPO_PYTHON_SDK = Path(__file__).resolve().parents[3] / "sdk" / "python"
if REPO_PYTHON_SDK.exists() and str(REPO_PYTHON_SDK) not in sys.path:
    sys.path.insert(0, str(REPO_PYTHON_SDK))

from nex_sdk import (  # noqa: E402
    DEFAULT_SOCKET_PATH,
    ExecRequest,
    NexAPIError,
    NexClient,
    ResourceLimits,
    WorkloadRequest,
)


def create_client() -> NexClient:
    base_url = os.environ.get("NEX_BASE_URL")
    bearer_token = os.environ.get("NEX_BEARER_TOKEN")
    if base_url:
        return NexClient(base_url=base_url, bearer_token=bearer_token)

    socket_path = os.environ.get("NEX_SOCKET", DEFAULT_SOCKET_PATH)
    return NexClient(socket_path=socket_path, bearer_token=bearer_token)


def run_agent_task() -> int:
    client = create_client()
    namespace = os.environ.get("NEX_NAMESPACE", "nex-default")
    isolation = os.environ.get("NEX_ISOLATION", "microvm")
    image = os.environ.get("NEX_SANDBOX_IMAGE", "python:3.12-alpine")
    sandbox_id = f"py-agent-{uuid.uuid4().hex[:8]}"

    health = client.health()
    print(f"Connected to nexd {health.daemon_version} (status={health.status})")

    created = False
    try:
        # 1. Start a detached, zero-egress, read-only-rootfs sandbox.
        started = client.run_workload(
            WorkloadRequest(
                id=sandbox_id,
                namespace=namespace,
                image=image,
                command=["sleep", "300"],
                isolation=isolation,  # type: ignore[arg-type]
                network_mode="isolated",
                read_only_rootfs=True,
                detach=True,
                resources=ResourceLimits(
                    cpus=1.0,
                    memory_bytes=256 * 1024 * 1024,
                    pids_limit=64,
                ),
                labels={"example": "python-agent-sandbox"},
            )
        )
        created = True
        print(
            f"Started sandbox {started.id} "
            f"(runtime={started.runtime}, status={started.status})"
        )

        # 2. Execute untrusted AI-generated Python code inside the sandbox.
        agent_code = (
            "import json, platform; "
            "print(json.dumps({'python': platform.python_version(), 'result': sum(range(1, 101))}))"
        )
        exec_res = client.exec_workload(
            started.id,
            ExecRequest(
                namespace=namespace,
                command=["python3", "-c", agent_code],
            ),
        )
        print(f"Execution exit_code={exec_res.exit_code}")
        if exec_res.output:
            print(f"Agent output:\n{exec_res.output.strip()}")

        # 3. Inspect recent sandbox logs.
        print("Recent sandbox logs:")
        for line in client.stream_logs(started.id, namespace=namespace, tail=20):
            print(f"  {line}")

        return exec_res.exit_code
    except NexAPIError as exc:
        print(f"nexd API error ({exc.status_code}): {exc.message}", file=sys.stderr)
        return 1
    finally:
        # 4. Always tear down the sandbox cleanly.
        if created:
            try:
                client.stop_workload(sandbox_id, namespace=namespace, timeout="5s")
            except NexAPIError:
                pass
            try:
                client.remove_workload(sandbox_id, namespace=namespace, force=True)
                print(f"Destroyed sandbox {sandbox_id}")
            except NexAPIError as exc:
                print(f"Cleanup warning for {sandbox_id}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(run_agent_task())
