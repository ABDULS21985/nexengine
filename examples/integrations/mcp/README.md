# NexEngine MCP Server Integration (< 5 Minutes)

NexEngine ships a built-in **Model Context Protocol (MCP)** JSON-RPC 2.0 server (`nex mcp serve`) with per-tool Role-Based Access Control (RBAC), bearer token authentication for HTTP transport, and SHA-256 hash-chained audit logging for every tool call.

## 1. Per-Tool RBAC Matrix

`nex mcp serve` enforces least-privilege access on all five built-in tools via `--role`:

| MCP Tool | Required Permission | `readonly` | `auditor` | `namespace-operator` | `cluster-admin` |
| --- | --- | :---: | :---: | :---: | :---: |
| `compose_status` | `list` `workloads` | Allowed | Allowed | Allowed | Allowed |
| `logs_query` | `get` `workloads` | Allowed | Allowed | Allowed | Allowed |
| `cve_inspect` | `get` `images` | Allowed | Allowed | Allowed | Allowed |
| `sandbox_run` | `exec` `workloads` | Denied | Denied | Allowed | Allowed |
| `chaos_test` | `update` `workloads` | Denied | Denied | Allowed | Allowed |

- `readonly` and `auditor` agents can inspect Compose status, query logs, and scan images for CVEs, but cannot execute arbitrary sandboxes (`sandbox_run`) or inject faults (`chaos_test`).
- `namespace-operator` is scoped strictly to the `--namespace` tenant (default: `nex-default`).
- `cluster-admin` grants cluster-wide access (`*` namespace).

## 2. Claude Desktop Setup (`stdio` Transport)

1. Ensure `nexd` is running and `nex` is on your `PATH`.
2. Copy the server entry from [claude-desktop-config.json](./claude-desktop-config.json) into your Claude Desktop configuration file:
   - **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
   - **Linux**: `~/.config/Claude/claude_desktop_config.json`
   - **Note for macOS / Lima**: Set `NEX_SOCKET` to `~/.nex/nexd.sock` if `nexd` listens in your home directory.
3. Restart Claude Desktop. Enable `nex-readonly` for safe observability or `nex-operator` when the assistant needs `sandbox_run`.

## 3. Remote / Agent HTTP Mode with Bearer Auth

Start `nex mcp serve` over HTTP with an explicit bearer token and a scoped RBAC role:

```bash
export NEX_MCP_AUTH_TOKEN="$(openssl rand -hex 32)"

nex mcp serve \
  --transport http \
  --listen 127.0.0.1:8787 \
  --namespace nex-default \
  --role namespace-operator \
  --subject ci-agent \
  --auth-token "${NEX_MCP_AUTH_TOKEN}"
```

> **Security defaults:**
> - On loopback (`127.0.0.1:8787`), if `--auth-token` and `NEX_MCP_AUTH_TOKEN` are omitted, `nex` automatically generates a `0600` token file at `~/.nex/mcp-http.token` (override with `--token-file`).
> - On non-loopback addresses (such as `0.0.0.0:8787`), `nex mcp serve` refuses to start unless `--auth-token` or `NEX_MCP_AUTH_TOKEN` is set.

## 4. Verify in 30 Seconds (`curl`)

Initialize the MCP session and run a sandboxed Python snippet:

```bash
curl -sS http://127.0.0.1:8787/ \
  -H "Authorization: Bearer ${NEX_MCP_AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {
      "name": "sandbox_run",
      "arguments": {
        "image": "python:3.12-alpine",
        "isolation": "gvisor",
        "ttl_seconds": 30,
        "allow_network": false,
        "command": ["python3", "-c", "print(6 * 7)"]
      }
    }
  }'
```

If you restart `nex mcp serve` with `--role readonly` and send the same request, `nex` returns JSON-RPC error `-32003` (Forbidden) because `readonly` lacks `exec` permission on `workloads`.
