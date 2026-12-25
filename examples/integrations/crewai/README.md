# CrewAI Integration (`NexCodeExecTool`)

Drop-in `crewai.tools.BaseTool` wrapper that runs CrewAI agent code inside an ephemeral NexEngine sandbox via `nex sandbox exec`, scoped with per-binary L7 egress policies and zero-secret host environment forwarding.

## Prerequisites

- Running `nexd` daemon and `nex` CLI on `PATH` (set `NEX_SOCKET` for rootless sockets such as `~/.nex/nexd.sock`).
- Python 3.10+ (CrewAI requirement).
- Provider credentials exported in the host environment (for example, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`).

## Install

```bash
pip install crewai
```

> If `crewai` is not installed yet, `nex_crew_tool.py` provides a lightweight `BaseTool` fallback so the module imports and executes cleanly standalone.

## Run

```python
from crewai import Agent, Crew, Task
from nex_crew_tool import NexCodeExecTool

sandbox_tool = NexCodeExecTool(
    image="python:3.12-alpine",
    isolation="gvisor",
    ttl=45,
    egress_mode="enforce",
    binary_rules=("python3=pypi.org",),
    ro_paths=("/workspace/inputs:/inputs",),
    rw_paths=("/workspace/artifacts:/artifacts",),
)

engineer = Agent(
    role="Data Analyst",
    goal="Analyze datasets safely inside an isolated sandbox",
    backstory="Executes untrusted Python snippets with strict egress limits.",
    tools=[sandbox_tool],
)

task = Task(
    description="Compute the sum of squares from 1 to 10 using nex_code_exec.",
    expected_output="Exact integer result.",
    agent=engineer,
)

result = Crew(agents=[engineer], tasks=[task]).kickoff()
print(result)
```

## Security Posture

- **Zero-Secret `CredentialProxy`:** Host API keys stay in the parent CrewAI process and are never forwarded into the sandbox (`_safe_env()` passes only `PATH`, `HOME`, and `NEX_SOCKET`). With `CredentialProxy`, sandboxes receive only opaque `nex_ephemeral_ref_<32-hex>` placeholders and reflected secrets are replaced with `[REDACTED]`.
- **Per-Binary L7 Egress:** Invokes `nex sandbox exec` with `--egress-mode enforce` and explicit `--binary-rule` entries to restrict outbound traffic per executable and destination host.
- **Least-Privilege Isolation:** Supports `--isolation microvm|gvisor`, strict wall-clock `--ttl`, and separate `--ro-path` / `--rw-path` mounts.
- **No Shell Injection:** Executes `nex` via `subprocess.run(argv, shell=False)` with `--` separating sandbox flags from the guest command.

> **CLI flag note:** `--image`, `--isolation`, `--ttl`, and `--` are existing `nex sandbox exec` flags. `--egress-mode`, `--binary-rule`, `--ro-path`, and `--rw-path` target the per-binary L7 egress and filesystem-scoping flags added to `nex sandbox exec`.
