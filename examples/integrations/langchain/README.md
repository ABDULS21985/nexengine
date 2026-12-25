# LangChain Integration (`NexSandboxTool`)

Drop-in `langchain_core.tools.BaseTool` wrapper that executes agent-generated Python code inside an ephemeral NexEngine sandbox via `nex sandbox exec`, enforcing per-binary L7 egress rules and zero-secret host environment forwarding.

## Prerequisites

- Running `nexd` daemon and `nex` CLI on `PATH` (set `NEX_SOCKET` if using a rootless socket such as `~/.nex/nexd.sock`).
- Python 3.9+ (3.11+ recommended).
- LLM provider API key exported in your host environment (for example, `OPENAI_API_KEY`). Never hardcode keys in tool definitions.

## Install

```bash
pip install langchain-core langchain-openai
```

> `nex_sandbox_tool.py` gracefully falls back to a lightweight `BaseTool` shim when `langchain-core` is not installed, so you can import and test it directly in standalone Python.

## Run

```python
import os
from langchain_openai import ChatOpenAI
from nex_sandbox_tool import NexSandboxTool

tool = NexSandboxTool(
    image="python:3.12-alpine",
    isolation="microvm",
    ttl=30,
    egress_mode="enforce",
    binary_rules=("python3=api.openai.com",),
    ro_paths=("/workspace/data:/data",),
    rw_paths=("/workspace/out:/out",),
)

llm = ChatOpenAI(model="gpt-4o-mini", api_key=os.environ["OPENAI_API_KEY"])
llm_with_tools = llm.bind_tools([tool])

print(tool._run("print(sum(range(1, 101)))"))
```

## Security Posture

- **Zero-Secret `CredentialProxy`:** Real API keys stay exclusively in host memory. Only allowlisted host variables (`PATH`, `HOME`, `NEX_SOCKET`) are forwarded to the `nex` CLI subprocess—host LLM credentials are never leaked into the sandbox. Inside NexEngine sandboxes configured with `CredentialProxy`, code only sees opaque `nex_ephemeral_ref_<32-hex>` placeholders, and reflected secrets are scrubbed to `[REDACTED]`.
- **Per-Binary L7 Egress:** Always invokes `nex sandbox exec` with `--egress-mode enforce` and repeatable `--binary-rule` constraints so only approved binaries can reach approved destination hosts.
- **Scoped Filesystem & TTL:** Supports explicit `--ro-path` and `--rw-path` mounts alongside a strict wall-clock `--ttl` and `microvm` or `gvisor` isolation.
- **No Shell Injection:** Uses `subprocess.run(argv, shell=False)` with an explicit `--` command terminator.

> **CLI flag note:** `--image`, `--isolation`, `--ttl`, and `--` are existing `nex sandbox exec` flags. `--egress-mode`, `--binary-rule`, `--ro-path`, and `--rw-path` target the per-binary L7 egress and filesystem-scoping flags added to `nex sandbox exec`.
