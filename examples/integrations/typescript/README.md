# TypeScript SDK Integration (`@nex-engine/sdk`)

This example uses the official zero-dependency TypeScript SDK (`sdk/typescript`, Node.js >= 20) to:

1. Connect to `nexd` over the local Unix socket (`/run/nex/nexd.sock` or `NEX_SOCKET`) or remote HTTP/HTTPS (`NEX_BASE_URL`).
2. Start a detached, network-isolated (`network_mode: "isolated"`), read-only rootfs sandbox (`isolation: "microvm"` by default) with strict CPU, memory, and PID limits.
3. Execute untrusted AI-generated code via `client.execWorkload(...)` and stream logs via `client.streamLogs(...)`.
4. Guarantee cleanup with `client.stopWorkload(...)` and `client.removeWorkload(..., { force: true })`.

## Quick Start

Build the local TypeScript SDK (or run directly with Node 22+ `--experimental-strip-types` / `tsx`):

```bash
cd sdk/typescript && npm run build && cd ../..
node --experimental-strip-types examples/integrations/typescript/agent_sandbox.ts
```

> If your app installs `@nex-engine/sdk` from a package registry or workspace link, replace the relative import in [agent_sandbox.ts](./agent_sandbox.ts) with `from "@nex-engine/sdk"`.

### Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEX_SOCKET` | `/run/nex/nexd.sock` | Local `nexd` Unix socket path |
| `NEX_BASE_URL` | *(unset)* | Remote `http://` or `https://` `nexd` URL (overrides `NEX_SOCKET`) |
| `NEX_BEARER_TOKEN` | *(unset)* | Optional Bearer token for OIDC / RBAC authentication |
| `NEX_NAMESPACE` | `nex-default` | Tenant isolation namespace |
| `NEX_ISOLATION` | `microvm` | Isolation tier (`standard`, `gvisor`, `microvm`, `firecracker`, `confidential`, `wasm`) |
| `NEX_SANDBOX_IMAGE` | `node:22-alpine` | Container image used for the sandbox |

Example using `gvisor` on a local rootless socket:

```bash
NEX_ISOLATION=gvisor NEX_SOCKET="${HOME}/.nex/nexd.sock" \
  node --experimental-strip-types examples/integrations/typescript/agent_sandbox.ts
```
