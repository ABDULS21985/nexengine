# OpenAI Agents SDK Integration (`nex_runner.ts`)

Zero-dependency, strictly typed TypeScript tool handler that executes commands inside an ephemeral NexEngine sandbox using `node:child_process` (`execFile`—never a shell) and enforces per-binary L7 egress scoping.

## Prerequisites

- Running `nexd` daemon and `nex` CLI on `PATH` (set `NEX_SOCKET` if using a rootless socket such as `~/.nex/nexd.sock`).
- Node.js 20+ (Node 22+ supports `--experimental-strip-types`).
- `OPENAI_API_KEY` exported in your host environment. Never hardcode API keys.

## Install

```bash
npm install @openai/agents zod
```

> `nex_runner.ts` itself imports only `node:child_process` and `node:util`, so it type-checks and runs standalone without external dependencies.

## Run

```ts
import { Agent, run, tool } from "@openai/agents";
import { z } from "zod";
import { runInNexSandbox } from "./nex_runner.ts";

const nexExecTool = tool({
  name: "nex_sandbox_exec",
  description: "Run JavaScript safely inside an isolated NexEngine sandbox.",
  parameters: z.object({ code: z.string() }),
  execute: async ({ code }) => {
    const res = await runInNexSandbox(["node", "-e", code], {
      image: "node:22-alpine",
      isolation: "microvm",
      ttl: 30,
      egressMode: "enforce",
      binaryRules: ["node=api.openai.com"],
      roPaths: ["/workspace/input:/input"],
      rwPaths: ["/workspace/out:/out"],
    });
    return res.exitCode === 0 ? res.stdout : `error (${res.exitCode}): ${res.stderr}`;
  },
});

const agent = new Agent({
  name: "SandboxRunner",
  instructions: "Use nex_sandbox_exec to run untrusted code.",
  tools: [nexExecTool],
});

const result = await run(agent, "Evaluate [1, 2, 3, 4].reduce((a, b) => a + b, 0)");
console.log(result.finalOutput);
```

## Security Posture

- **Zero-Secret `CredentialProxy`:** `safeEnv()` forwards only `PATH`, `HOME`, and `NEX_SOCKET` to `nex`, keeping `OPENAI_API_KEY` and all other host secrets out of the sandbox. When paired with `CredentialProxy`, sandboxes only ever observe opaque `nex_ephemeral_ref_<32-hex>` references, and reflected secrets are scrubbed to `[REDACTED]`.
- **Per-Binary L7 Egress:** Defaults to `--egress-mode enforce` and passes repeatable `--binary-rule` entries to constrain outbound destinations per executable.
- **No Shell Injection:** Uses `promisify(execFile)` with an argument array and `--` separator; user/agent input is never interpolated into a shell command string.
- **Bounded Execution:** Enforces both sandbox wall-clock `--ttl` and host-side `execFile` timeout and `maxBuffer` limits (4 MiB).

> **CLI flag note:** `--image`, `--isolation`, `--ttl`, and `--` are existing `nex sandbox exec` flags. `--egress-mode`, `--binary-rule`, `--ro-path`, and `--rw-path` target the per-binary L7 egress and filesystem-scoping flags added to `nex sandbox exec`.
