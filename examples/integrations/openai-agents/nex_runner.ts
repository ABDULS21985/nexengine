import { execFile } from "node:child_process";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

export interface NexSandboxOptions {
  image?: string;
  isolation?: "microvm" | "gvisor";
  ttl?: number;
  egressMode?: "enforce" | "audit" | "off";
  binaryRules?: readonly string[];
  roPaths?: readonly string[];
  rwPaths?: readonly string[];
  nexBin?: string;
  timeoutMs?: number;
}

export interface NexSandboxResult { stdout: string; stderr: string; exitCode: number; }

function safeEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const k of ["PATH", "HOME", "NEX_SOCKET"] as const) if (process.env[k]) env[k] = process.env[k];
  return env;
}

export async function runInNexSandbox(
  command: readonly string[],
  opts: NexSandboxOptions = {},
): Promise<NexSandboxResult> {
  const ttl = opts.ttl ?? 30;
  const args = [
    "sandbox", "exec", "--image", opts.image ?? "node:22-alpine",
    "--isolation", opts.isolation ?? "microvm", "--ttl", String(ttl),
    "--egress-mode", opts.egressMode ?? "enforce",
    ...(opts.binaryRules ?? []).flatMap((r) => ["--binary-rule", r]),
    ...(opts.roPaths ?? []).flatMap((p) => ["--ro-path", p]),
    ...(opts.rwPaths ?? []).flatMap((p) => ["--rw-path", p]),
    "--", ...command,
  ];
  try {
    const { stdout, stderr } = await execFileAsync(opts.nexBin ?? "nex", args, {
      env: safeEnv(), timeout: opts.timeoutMs ?? (ttl + 10) * 1000, maxBuffer: 4 * 1024 * 1024,
    });
    return { stdout: stdout.trim(), stderr: stderr.trim(), exitCode: 0 };
  } catch (err) {
    const e = err as { stdout?: string; stderr?: string; code?: number };
    return { stdout: (e.stdout ?? "").trim(), stderr: (e.stderr ?? String(err)).trim(), exitCode: typeof e.code === "number" ? e.code : 1 };
  }
}
