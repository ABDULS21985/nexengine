# `@veyndnex/sandbox`

Zero-dependency TypeScript client and **Vercel AI SDK** (`ai` v3.4+, v4, and v5+) tool adapter for **Nex** ephemeral sandboxes (`nexd`).

Execute untrusted LLM-generated Python, Node.js, and shell code in isolated **gVisor**, **Firecracker**, **Kata**, **Wasm**, or **Confidential Computing** sandboxes with sub-second warm-pool claims, zero-egress default networking, and **Zero-Secret-Exposure** credential proxying.

## Installation

```bash
npm install @veyndnex/sandbox
```

Requires **Node.js 20+** (uses native `fetch`, `Buffer`, and `node:http` Unix socket transport with zero runtime dependencies).

## Quick Start — Vercel AI SDK (`generateText`)

Spread `createNexSandboxTools()` directly into `generateText` or `streamText`:

```ts
import { generateText } from "ai";
import { openai } from "@ai-sdk/openai";
import { createNexSandboxTools } from "@veyndnex/sandbox";

const { text } = await generateText({
  model: openai("gpt-4o"),
  maxSteps: 5,
  tools: createNexSandboxTools({
    isolation: "firecracker", // or "gvisor" | "kata" | "wasm" | "confidential" | "standard"
    ttlSeconds: 30,
  }),
  prompt: "Write and run a Python script to calculate the 30th Fibonacci number.",
});

console.log(text);
```

## Streaming with a Unified Tool (`streamText`)

Use `nexSandboxTool()` when you prefer a single multi-language tool (`python`, `node`, `shell`):

```ts
import { streamText } from "ai";
import { anthropic } from "@ai-sdk/anthropic";
import { nexSandboxTool } from "@veyndnex/sandbox";

const result = streamText({
  model: anthropic("claude-3-7-sonnet-latest"),
  maxSteps: 5,
  tools: {
    sandbox: nexSandboxTool({
      isolation: "gvisor",
      baseUrl: process.env.NEX_API_URL ?? "http://127.0.0.1:9090",
      apiToken: process.env.NEX_API_TOKEN,
    }),
  },
  prompt: "Run a quick Node.js benchmark of JSON.stringify on 10,000 objects.",
});

for await (const delta of result.textStream) {
  process.stdout.write(delta);
}
```

## Zero-Secret-Exposure Credential Proxy

Never pass real API keys into sandboxed LLM code. Configure `credentials` so `nexd` injects an opaque placeholder into the sandbox environment and substitutes the real secret on-the-fly in the host-side `CredentialProxy` only for authorized hosts, HTTP methods, and path prefixes:

```ts
import { generateText } from "ai";
import { openai } from "@ai-sdk/openai";
import { createNexSandboxTools } from "@veyndnex/sandbox";

const result = await generateText({
  model: openai("gpt-4o"),
  maxSteps: 5,
  tools: createNexSandboxTools({
    isolation: "firecracker",
    allowNetwork: true,
    allowedDomains: ["api.github.com"],
    scrubSecrets: true,
    credentials: [
      {
        env_var: "GITHUB_TOKEN",
        secret: process.env.GITHUB_TOKEN!,
        allowed_hosts: ["api.github.com"],
        allowed_methods: ["GET"],
        allowed_paths: ["/repos/"],
        max_uses: 5,
        ttl_seconds: 60,
      },
    ],
  }),
  prompt: "Fetch the latest release tag of veyndnex/nex using GITHUB_TOKEN in Python.",
});
```

## Direct Client Usage (`NexSandbox`)

```ts
import { NexSandbox } from "@veyndnex/sandbox";

const sandbox = new NexSandbox({
  // Connect over HTTP (or set NEX_API_URL / NEX_API_TOKEN)
  baseUrl: "http://127.0.0.1:9090",
  apiToken: process.env.NEX_API_TOKEN,
  // Or connect directly to a local nexd Unix domain socket (or set NEX_SOCKET):
  // socketPath: "/var/run/nex/nexd.sock",
  isolation: "gvisor",
});

// Inject files (UTF-8 strings or Uint8Array) and extract artifacts
const res = await sandbox.runPython(
  `
with open("/workspace/input.txt") as f:
    data = f.read().upper()
with open("/workspace/output.txt", "w") as out:
    out.write(data)
print("done:", len(data))
`,
  {
    files: { "/workspace/input.txt": "hello nex" },
    extract_paths: ["/workspace/output.txt"],
    ttl_seconds: 15,
  },
);

console.log(res.stdout); // "done: 9\n"
console.log(new TextDecoder().decode(res.extracted_files?.["/workspace/output.txt"])); // "HELLO NEX"

// Inspect warm-pool telemetry
const stats = await sandbox.poolStats();
console.log(`Warm pool ready: ${stats.ready}/${stats.target_size} (${stats.default_isolation})`);
```

## Configuration & Environment Variables

| Option | Env Variable | Default | Description |
| --- | --- | --- | --- |
| `baseUrl` | `NEX_API_URL` | `http://127.0.0.1:9090` | `nexd` HTTP API base URL |
| `apiToken` | `NEX_API_TOKEN` | — | Optional Bearer token for `nexd` |
| `socketPath` | `NEX_SOCKET` | — | Optional Unix domain socket path for `nexd` |
| `isolation` | — | Daemon default | `"standard" \| "gvisor" \| "firecracker" \| "kata" \| "wasm" \| "confidential"` |
| `namespace` | — | Daemon default | Sandbox namespace |
| `ttlSeconds` | — | Daemon default | Default wall-clock TTL in seconds |

## License

Apache-2.0
