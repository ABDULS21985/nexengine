import {
  NexSandbox,
  type NexSandboxOptions,
  type RunCodeOptions,
  type SandboxCredential,
  type SandboxResult,
} from "./client.js";

/** Symbol recognized by Vercel AI SDK (`ai` v3.4+, v4, and v5) for JSON Schema tools. */
const VERCEL_AI_SCHEMA_SYMBOL = Symbol.for("vercel.ai.schema");

/** Standard JSON Schema object describing tool parameters. */
export interface JsonSchemaObject {
  type: "object";
  properties: Record<string, unknown>;
  required?: string[];
  additionalProperties?: boolean;
}

/**
 * Vercel AI SDK compatible schema wrapper (`jsonSchema(...)` shape).
 * Works with `ai` v3.4+, v4 (`parameters`), and v5 (`inputSchema`) with zero runtime dependencies.
 */
export interface VercelAISchema<T = unknown> {
  readonly [VERCEL_AI_SCHEMA_SYMBOL]: true;
  readonly _type?: T;
  readonly jsonSchema: JsonSchemaObject;
}

/** Supported languages for the unified `nexSandboxTool`. */
export type SandboxLanguage = "python" | "node" | "shell";

/** Input arguments accepted by {@link nexSandboxTool}. */
export interface NexSandboxToolInput {
  language: SandboxLanguage;
  code: string;
  files?: Record<string, string>;
  allowedDomains?: string[];
  ttlSeconds?: number;
  extractPaths?: string[];
}

/** Input arguments accepted by each language-specific tool in {@link createNexSandboxTools}. */
export interface LanguageSandboxToolInput {
  code: string;
  files?: Record<string, string>;
  allowedDomains?: string[];
  ttlSeconds?: number;
  extractPaths?: string[];
}

/** Normalized execution result returned to Vercel AI SDK models. */
export interface NexSandboxToolOutput {
  sandboxId: string;
  exitCode: number;
  stdout: string;
  durationMs: number;
  poolHit: boolean;
  isolation: string;
  secretsRedacted: number;
  /** Extracted files decoded as UTF-8 strings for direct model inspection. */
  extractedFiles: Record<string, string>;
}

/** Vercel AI SDK compatible tool object (supports both v3/v4 `parameters` and v5 `inputSchema`). */
export interface VercelSandboxTool<TInput, TOutput = NexSandboxToolOutput> {
  description: string;
  parameters: VercelAISchema<TInput>;
  /** Alias of `parameters` for Vercel AI SDK v5+ compatibility. */
  inputSchema: VercelAISchema<TInput>;
  execute: (input: TInput, options?: { abortSignal?: AbortSignal }) => Promise<TOutput>;
}

/** Configuration options for {@link nexSandboxTool} and {@link createNexSandboxTools}. */
export interface NexSandboxToolOptions extends NexSandboxOptions {
  /** Optional pre-configured NexSandbox client instance. */
  client?: NexSandbox;
  /** Custom tool description override (used by `nexSandboxTool`). */
  description?: string;
  /** Default `allow_network` flag when `allowedDomains` is not specified. */
  allowNetwork?: boolean;
  /** Default domain allowlist merged with per-call `allowedDomains`. */
  allowedDomains?: string[];
  /** Zero-Secret-Exposure credential rules injected via nexd's host-side CredentialProxy. */
  credentials?: SandboxCredential[];
  /** Enable automatic secret scrubbing on stdout and egress responses. */
  scrubSecrets?: boolean;
  /** Default container paths to extract after execution. */
  extractPaths?: string[];
  /** Extra environment variables (`KEY=VALUE`) passed to the sandbox. */
  env?: string[];
  /** Working directory inside the sandbox. */
  workingDir?: string;
  /** CPU limit for the sandbox. */
  cpus?: number;
  /** Memory limit in bytes for the sandbox. */
  memoryBytes?: number;
}

/** Collection of language-specific tools returned by {@link createNexSandboxTools}. */
export interface NexSandboxToolSet {
  runPython: VercelSandboxTool<LanguageSandboxToolInput>;
  runNode: VercelSandboxTool<LanguageSandboxToolInput>;
  runShell: VercelSandboxTool<LanguageSandboxToolInput>;
}

function createVercelSchema<T>(jsonSchema: JsonSchemaObject): VercelAISchema<T> {
  return {
    [VERCEL_AI_SCHEMA_SYMBOL]: true,
    jsonSchema,
  };
}

function formatToolOutput(result: SandboxResult): NexSandboxToolOutput {
  const extractedFiles: Record<string, string> = {};
  if (result.extracted_files) {
    for (const [path, bytes] of Object.entries(result.extracted_files)) {
      extractedFiles[path] = Buffer.from(
        bytes.buffer,
        bytes.byteOffset,
        bytes.byteLength,
      ).toString("utf8");
    }
  }

  return {
    sandboxId: result.sandbox_id,
    exitCode: result.exit_code,
    stdout: result.stdout,
    durationMs: result.duration_ms,
    poolHit: result.pool_hit,
    isolation: result.isolation,
    secretsRedacted: result.secrets_redacted ?? 0,
    extractedFiles,
  };
}

function buildRunOptions(
  toolOptions: NexSandboxToolOptions,
  input: {
    files?: Record<string, string>;
    allowedDomains?: string[];
    ttlSeconds?: number;
    extractPaths?: string[];
  },
  abortSignal?: AbortSignal,
): RunCodeOptions {
  const mergedDomains =
    input.allowedDomains !== undefined
      ? input.allowedDomains
      : toolOptions.allowedDomains;

  const allowNetwork =
    toolOptions.allowNetwork ??
    (mergedDomains !== undefined && mergedDomains.length > 0 ? true : undefined);

  const extractPaths =
    input.extractPaths !== undefined ? input.extractPaths : toolOptions.extractPaths;

  return {
    files: input.files,
    ttl_seconds: input.ttlSeconds,
    allow_network: allowNetwork,
    allowed_domains: mergedDomains,
    credentials: toolOptions.credentials,
    scrub_secrets: toolOptions.scrubSecrets,
    extract_paths: extractPaths,
    env: toolOptions.env,
    working_dir: toolOptions.workingDir,
    cpus: toolOptions.cpus,
    memory_bytes: toolOptions.memoryBytes,
    signal: abortSignal,
  };
}

const SHARED_OPTIONAL_PROPERTIES: Record<string, unknown> = {
  files: {
    type: "object",
    additionalProperties: { type: "string" },
    description: "Optional map of container file paths to UTF-8 file contents to inject before execution.",
  },
  allowedDomains: {
    type: "array",
    items: { type: "string" },
    description: "Optional egress domain allowlist (network egress is disabled by default).",
  },
  ttlSeconds: {
    type: "integer",
    minimum: 1,
    maximum: 3600,
    description: "Optional wall-clock timeout for the ephemeral sandbox in seconds.",
  },
  extractPaths: {
    type: "array",
    items: { type: "string" },
    description: "Optional file paths inside the sandbox to extract and return after execution.",
  },
};

const UNIFIED_TOOL_SCHEMA = createVercelSchema<NexSandboxToolInput>({
  type: "object",
  properties: {
    language: {
      type: "string",
      enum: ["python", "node", "shell"],
      description: "Runtime language to execute inside the ephemeral Nex sandbox.",
    },
    code: {
      type: "string",
      description: "Source code or shell script to execute.",
    },
    ...SHARED_OPTIONAL_PROPERTIES,
  },
  required: ["language", "code"],
  additionalProperties: false,
});

const LANGUAGE_TOOL_SCHEMA = createVercelSchema<LanguageSandboxToolInput>({
  type: "object",
  properties: {
    code: {
      type: "string",
      description: "Source code or script to execute inside the ephemeral Nex sandbox.",
    },
    ...SHARED_OPTIONAL_PROPERTIES,
  },
  required: ["code"],
  additionalProperties: false,
});

/**
 * Create a single Vercel AI SDK compatible tool that executes Python, Node.js, or Shell
 * code inside an isolated, ephemeral Nex sandbox.
 */
export function nexSandboxTool(
  options: NexSandboxToolOptions = {},
): VercelSandboxTool<NexSandboxToolInput> {
  const client = options.client ?? new NexSandbox(options);
  const description =
    options.description ??
    "Execute Python, Node.js, or POSIX shell code inside an isolated, ephemeral Nex sandbox with zero-egress default networking and automatic teardown.";

  return {
    description,
    parameters: UNIFIED_TOOL_SCHEMA,
    inputSchema: UNIFIED_TOOL_SCHEMA,
    async execute(input, execOptions) {
      const runOpts = buildRunOptions(options, input, execOptions?.abortSignal);
      let result: SandboxResult;
      switch (input.language) {
        case "python":
          result = await client.runPython(input.code, runOpts);
          break;
        case "node":
          result = await client.runNode(input.code, runOpts);
          break;
        case "shell":
          result = await client.runShell(input.code, runOpts);
          break;
        default: {
          const exhaustive: never = input.language;
          throw new Error(`Unsupported sandbox language: ${String(exhaustive)}`);
        }
      }
      return formatToolOutput(result);
    },
  };
}

/**
 * Create a ready-to-spread set of Vercel AI SDK tools (`{ runPython, runNode, runShell }`).
 *
 * @example
 * ```ts
 * import { generateText } from "ai";
 * import { createNexSandboxTools } from "@veyndnex/sandbox";
 *
 * const result = await generateText({
 *   model,
 *   tools: createNexSandboxTools({ isolation: "firecracker" }),
 *   prompt: "Compute the first 20 Fibonacci numbers in Python.",
 * });
 * ```
 */
export function createNexSandboxTools(
  options: NexSandboxToolOptions = {},
): NexSandboxToolSet {
  const client = options.client ?? new NexSandbox(options);

  return {
    runPython: {
      description:
        "Execute Python 3 code inside an isolated, ephemeral Nex sandbox and return stdout, exit code, and any extracted files.",
      parameters: LANGUAGE_TOOL_SCHEMA,
      inputSchema: LANGUAGE_TOOL_SCHEMA,
      async execute(input, execOptions) {
        const res = await client.runPython(
          input.code,
          buildRunOptions(options, input, execOptions?.abortSignal),
        );
        return formatToolOutput(res);
      },
    },
    runNode: {
      description:
        "Execute Node.js JavaScript code inside an isolated, ephemeral Nex sandbox and return stdout, exit code, and any extracted files.",
      parameters: LANGUAGE_TOOL_SCHEMA,
      inputSchema: LANGUAGE_TOOL_SCHEMA,
      async execute(input, execOptions) {
        const res = await client.runNode(
          input.code,
          buildRunOptions(options, input, execOptions?.abortSignal),
        );
        return formatToolOutput(res);
      },
    },
    runShell: {
      description:
        "Execute a POSIX shell script inside an isolated, ephemeral Nex sandbox and return stdout, exit code, and any extracted files.",
      parameters: LANGUAGE_TOOL_SCHEMA,
      inputSchema: LANGUAGE_TOOL_SCHEMA,
      async execute(input, execOptions) {
        const res = await client.runShell(
          input.code,
          buildRunOptions(options, input, execOptions?.abortSignal),
        );
        return formatToolOutput(res);
      },
    },
  };
}
