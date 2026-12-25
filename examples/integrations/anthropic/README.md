# Anthropic Tool-Use Integration (`nex_tool_use.py`)

Minimal Anthropic Messages API tool-use loop that dispatches `nex_sandbox_exec` tool calls to `nex sandbox exec` with `--egress-mode enforce`, repeatable `--binary-rule` constraints, and zero-secret host environment forwarding.

## Prerequisites

- Running `nexd` daemon and `nex` CLI on `PATH` (set `NEX_SOCKET` if using a rootless socket such as `~/.nex/nexd.sock`).
- Python 3.9+ (3.11+ recommended).
- `ANTHROPIC_API_KEY` exported in your host environment. Never hardcode API keys.

## Install

```bash
pip install anthropic
```

## Run

```python
import os
import anthropic
from nex_tool_use import run_tool_loop

client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
response = run_tool_loop(
    client,
    "Use nex_sandbox_exec to compute math.factorial(10).",
    model=os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
    isolation="microvm",
    ttl=30,
    binary_rules=("python3=api.anthropic.com",),
    ro_paths=("/workspace/data:/data",),
    rw_paths=("/workspace/out:/out",),
)
print(response.content)
```

## Security Posture

- **Zero-Secret `CredentialProxy`:** `ANTHROPIC_API_KEY` stays strictly in the host Python process. `_safe_env()` forwards only `PATH`, `HOME`, and `NEX_SOCKET` into the `nex` subprocess. With `CredentialProxy`, sandboxes see only opaque `nex_ephemeral_ref_<32-hex>` placeholders, and any reflected real secret is scrubbed to `[REDACTED]`.
- **Per-Binary L7 Egress:** Always invokes `nex sandbox exec` with `--egress-mode enforce` and explicit `--binary-rule` entries to restrict outbound hosts per executable.
- **Scoped Filesystem & Isolation:** Supports `--isolation microvm|gvisor`, wall-clock `--ttl`, and explicit `--ro-path` / `--rw-path` mounts.
- **No Shell Injection:** Uses `subprocess.run(argv, shell=False)` with `--` separating sandbox flags from the guest command.

> **CLI flag note:** `--image`, `--isolation`, `--ttl`, and `--` are existing `nex sandbox exec` flags. `--egress-mode`, `--binary-rule`, `--ro-path`, and `--rw-path` target the per-binary L7 egress and filesystem-scoping flags added to `nex sandbox exec`.
