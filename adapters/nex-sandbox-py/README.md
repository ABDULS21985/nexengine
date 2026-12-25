# nex-sandbox

Zero-dependency Python SDK and AI agent framework adapters (**LangGraph**, **CrewAI**, and **OpenAI Agents SDK**) for the [Nex](https://github.com/veyndnex/nex-engine) ephemeral sandbox engine (`nexd`).

- **Zero required runtime dependencies** — pure Python standard library (`>=3.9`).
- **HTTP/HTTPS & Unix Domain Socket** transport (`NEX_API_URL`, `NEX_SOCKET`, `NEX_API_TOKEN`).
- **Automatic Base64 file round-tripping** — inject `str` or `bytes` files and extract binary artifacts into `dict[str, bytes]`.
- **Zero-Secret-Exposure Credentials** — pass scoped `SandboxCredential` objects that `nexd` substitutes only on authorized hosts/methods/paths via its host-side CredentialProxy.
- **Drop-in Agent Tools** — works out of the box with or without `langchain-core`, `crewai`, or `openai-agents` installed.

## Installation

```bash
pip install nex-sandbox

# Optional framework extras
pip install "nex-sandbox[langgraph]"
pip install "nex-sandbox[crewai]"
pip install "nex-sandbox[openai-agents]"
```

## Core SDK Quickstart

```python
from nex_sandbox import NexSandbox

# Uses NEX_API_URL (default http://127.0.0.1:9090), NEX_SOCKET, and NEX_API_TOKEN
sandbox = NexSandbox(default_isolation="gvisor")

res = sandbox.run_python(
    "import pathlib; pathlib.Path('/tmp/out.txt').write_text('hello from nex'); print(6 * 7)",
    extract_paths=["/tmp/out.txt"],
)
print(res.stdout)                         # 42
print(res.extracted_files["/tmp/out.txt"])  # b'hello from nex'

stats = sandbox.pool_stats()
print(f"Warm pool: {stats.ready}/{stats.target_size} ready, {stats.hits} hits")
```

### Unix Domain Socket

```python
sandbox = NexSandbox(socket_path="/run/nex/nexd.sock")
res = sandbox.run_shell("uname -a")
```

## Zero-Secret-Exposure Credentials

Credentials are never exposed in plaintext inside the sandbox. `nexd` injects an opaque placeholder into `env_var` and substitutes the real secret on-the-fly only for requests targeting `allowed_hosts`:

```python
from nex_sandbox import NexSandbox, SandboxCredential

sandbox = NexSandbox()
res = sandbox.run_python(
    """
import os, urllib.request
req = urllib.request.Request(
    "https://api.github.com/user",
    headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"},
)
print(urllib.request.urlopen(req).status)
""",
    allow_network=True,
    allowed_domains=["api.github.com"],
    scrub_secrets=True,
    credentials=[
        SandboxCredential(
            env_var="GITHUB_TOKEN",
            secret="ghp_real_secret_never_seen_by_sandbox",
            allowed_hosts=["api.github.com"],
            allowed_methods=["GET"],
            allowed_paths=["/user"],
            max_uses=5,
            ttl_seconds=30,
        )
    ],
)
print("Secrets redacted:", res.secrets_redacted)
```

## Framework Adapters

### LangGraph / LangChain

```python
from nex_sandbox import NexSandbox, create_langgraph_sandbox_tool

sandbox = NexSandbox(default_isolation="gvisor")
tool = create_langgraph_sandbox_tool(sandbox, allow_network=False)

# Returns a langchain_core.tools.StructuredTool when langchain-core is installed,
# or a duck-typed NexLangGraphTool with .invoke() / .ainvoke() otherwise.
output = tool.invoke({"code": "print(sum(range(101)))"})
```

### CrewAI

```python
from nex_sandbox import NexSandbox, create_crewai_sandbox_tool

sandbox = NexSandbox(default_isolation="firecracker")
tool = create_crewai_sandbox_tool(sandbox, ttl_seconds=30)

# Subclasses crewai.tools.BaseTool when crewai is installed,
# or returns NexCrewSandboxTool with ._run() / .run() otherwise.
output = tool.run(code="echo 'crew ready'", language="shell")
```

### OpenAI Agents SDK & Function Calling

```python
from nex_sandbox import NexSandbox, create_openai_sandbox_tool

sandbox = NexSandbox(default_isolation="gvisor")
tool = create_openai_sandbox_tool(sandbox)

# When openai-agents is installed, returns an agents.FunctionTool ready for Agent(tools=[tool]).
# Otherwise returns NexOpenAISandboxTool for raw OpenAI function calling:
spec = tool.to_openai_tool_spec()
output = tool.handle_tool_call('{"code": "print(2 ** 16)"}')
```

## License

Apache-2.0
