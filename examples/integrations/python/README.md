# Python SDK Integration (`nex_sdk`)

This example uses the official typed Python SDK (`sdk/python/nex_sdk`, Python 3.11+) to:

1. Connect to `nexd` over the local Unix socket (`/run/nex/nexd.sock` or `NEX_SOCKET`) or remote HTTPS/mTLS (`NEX_BASE_URL`).
2. Start a detached, network-isolated (`network_mode="isolated"`), read-only rootfs sandbox (`isolation="microvm"` by default) with strict CPU, memory, and PID limits.
3. Execute untrusted AI-generated Python code via `client.exec_workload(...)` and stream logs via `client.stream_logs(...)`.
4. Guarantee cleanup with `client.stop_workload(...)` and `client.remove_workload(..., force=True)`.

## Quick Start

Install the SDK in editable mode (or run directly from the repo—`agent_sandbox.py` adds `sdk/python` automatically):

```bash
pip install -e ./sdk/python
python3 examples/integrations/python/agent_sandbox.py
```

### Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEX_SOCKET` | `/run/nex/nexd.sock` | Local `nexd` Unix socket path |
| `NEX_BASE_URL` | *(unset)* | Remote `http://` or `https://` `nexd` URL (overrides `NEX_SOCKET`) |
| `NEX_BEARER_TOKEN` | *(unset)* | Optional Bearer token for OIDC / RBAC authentication |
| `NEX_NAMESPACE` | `nex-default` | Tenant isolation namespace |
| `NEX_ISOLATION` | `microvm` | Isolation tier (`standard`, `gvisor`, `microvm`, `firecracker`, `confidential`, `wasm`) |
| `NEX_SANDBOX_IMAGE` | `python:3.12-alpine` | Container image used for the sandbox |

Example using `gvisor` on a local rootless socket:

```bash
NEX_ISOLATION=gvisor NEX_SOCKET="${HOME}/.nex/nexd.sock" \
  python3 examples/integrations/python/agent_sandbox.py
```
