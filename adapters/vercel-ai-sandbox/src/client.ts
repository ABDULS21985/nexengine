import http from "node:http";

/** Supported Nex sandbox isolation tiers. */
export type IsolationTier =
  | "standard"
  | "gvisor"
  | "firecracker"
  | "kata"
  | "wasm"
  | "confidential";

/**
 * Zero-Secret-Exposure credential rule.
 * The real secret never enters the sandbox; nexd injects an opaque placeholder
 * into `env_var` and substitutes it on-the-fly in the host-side CredentialProxy
 * only for authorized hosts, methods, and paths.
 */
export interface SandboxCredential {
  env_var: string;
  secret: string;
  allowed_hosts: string[];
  allowed_methods?: string[];
  allowed_paths?: string[];
  max_uses?: number;
  ttl_seconds?: number;
}

/** Audit record emitted by nexd's host-side EgressProxy. */
export interface EgressAuditEvent {
  timestamp: string;
  method: string;
  host: string;
  path?: string;
  allowed: boolean;
  reason?: string;
  secrets_redacted?: number;
}

/** Audit record emitted by nexd's host-side CredentialProxy. */
export interface CredentialAuditEvent {
  timestamp: string;
  placeholder?: string;
  rule_name?: string;
  method: string;
  host: string;
  path?: string;
  allowed: boolean;
  blocked?: boolean;
  exfiltration_attempt?: boolean;
  reason?: string;
  response_scrubbed?: number;
}

/** Input file content accepted by NexSandbox (UTF-8 string or raw bytes). */
export type SandboxFileContent = string | Uint8Array;

/** Request payload for `POST /v1/sandboxes`. */
export interface SandboxRequest {
  image: string;
  namespace?: string;
  isolation?: IsolationTier;
  command: string[];
  env?: string[];
  working_dir?: string;
  /** File paths mapped to UTF-8 strings or binary bytes (auto-encoded to base64). */
  files?: Record<string, SandboxFileContent>;
  ttl_seconds?: number;
  allow_network?: boolean;
  allowed_domains?: string[];
  credentials?: SandboxCredential[];
  scrub_secrets?: boolean;
  extract_paths?: string[];
  cpus?: number;
  memory_bytes?: number;
}

/** Response payload returned by `POST /v1/sandboxes`. */
export interface SandboxResult {
  sandbox_id: string;
  pool_hit: boolean;
  isolation: IsolationTier | string;
  exit_code: number;
  stdout: string;
  duration_ms: number;
  /** Files extracted from the sandbox, decoded from base64 into Uint8Array buffers. */
  extracted_files?: Record<string, Uint8Array>;
  secrets_redacted?: number;
  egress_events?: EgressAuditEvent[];
  credential_events?: CredentialAuditEvent[];
  workspace_snapshot_id?: string;
  destroyed_at: string;
}

/** Response payload returned by `GET /v1/sandboxes/pool`. */
export interface PoolStats {
  ready: number;
  target_size: number;
  active: number;
  hits: number;
  misses: number;
  reaped: number;
  default_image: string;
  default_isolation: IsolationTier | string;
  namespace: string;
}

/** Configuration options for {@link NexSandbox}. */
export interface NexSandboxOptions {
  /** Base HTTP URL of nexd (defaults to `process.env.NEX_API_URL` or `"http://127.0.0.1:9090"`). */
  baseUrl?: string;
  /** Optional Bearer API token (defaults to `process.env.NEX_API_TOKEN`). */
  apiToken?: string;
  /** Optional Unix domain socket path for nexd (defaults to `process.env.NEX_SOCKET`). */
  socketPath?: string;
  /** Default namespace applied to sandbox requests when omitted. */
  namespace?: string;
  /** Default isolation tier applied to sandbox requests when omitted. */
  isolation?: IsolationTier;
  /** Default wall-clock TTL in seconds applied when omitted. */
  ttlSeconds?: number;
  /** Default HTTP request timeout in milliseconds (default: `120_000`). */
  timeoutMs?: number;
  /** Default container image for `runPython()` (default: `"python:3.12-slim"`). */
  pythonImage?: string;
  /** Default container image for `runNode()` (default: `"node:22-slim"`). */
  nodeImage?: string;
  /** Default container image for `runShell()` (default: `"alpine:3.20"`). */
  shellImage?: string;
}

/** Options accepted by language helper methods (`runPython`, `runNode`, `runShell`). */
export type RunCodeOptions = Omit<SandboxRequest, "image" | "command"> & {
  image?: string;
  signal?: AbortSignal;
};

/** Error thrown when nexd returns a non-2xx HTTP status or invalid response. */
export class NexSandboxError extends Error {
  readonly status: number;
  readonly body: string;

  constructor(message: string, status: number, body = "") {
    super(message);
    this.name = "NexSandboxError";
    this.status = status;
    this.body = body;
  }
}

interface RawSandboxResult {
  sandbox_id: string;
  pool_hit: boolean;
  isolation: IsolationTier | string;
  exit_code: number;
  stdout?: string;
  duration_ms: number;
  extracted_files?: Record<string, string>;
  secrets_redacted?: number;
  egress_events?: EgressAuditEvent[];
  credential_events?: CredentialAuditEvent[];
  workspace_snapshot_id?: string;
  destroyed_at: string;
}

const DEFAULT_BASE_URL = "http://127.0.0.1:9090";
const DEFAULT_TIMEOUT_MS = 120_000;
const DEFAULT_PYTHON_IMAGE = "python:3.12-slim";
const DEFAULT_NODE_IMAGE = "node:22-slim";
const DEFAULT_SHELL_IMAGE = "alpine:3.20";

function encodeFiles(
  files?: Record<string, SandboxFileContent>,
): Record<string, string> | undefined {
  if (!files) {
    return undefined;
  }
  const encoded: Record<string, string> = {};
  for (const [path, content] of Object.entries(files)) {
    encoded[path] =
      typeof content === "string"
        ? Buffer.from(content, "utf8").toString("base64")
        : Buffer.from(content.buffer, content.byteOffset, content.byteLength).toString("base64");
  }
  return encoded;
}

function decodeFiles(
  files?: Record<string, string>,
): Record<string, Uint8Array> | undefined {
  if (!files) {
    return undefined;
  }
  const decoded: Record<string, Uint8Array> = {};
  for (const [path, b64] of Object.entries(files)) {
    const buf = Buffer.from(b64, "base64");
    decoded[path] = new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
  }
  return decoded;
}

function extractErrorMessage(status: number, rawBody: string): string {
  const trimmed = rawBody.trim();
  if (trimmed.length > 0) {
    try {
      const parsed = JSON.parse(trimmed) as { error?: unknown; message?: unknown };
      if (typeof parsed.error === "string" && parsed.error.length > 0) {
        return `nexd error (${status}): ${parsed.error}`;
      }
      if (typeof parsed.message === "string" && parsed.message.length > 0) {
        return `nexd error (${status}): ${parsed.message}`;
      }
    } catch {
      return `nexd error (${status}): ${trimmed}`;
    }
    return `nexd error (${status}): ${trimmed}`;
  }
  return `nexd error (${status})`;
}

/**
 * Zero-dependency TypeScript client for the `nexd` ephemeral sandbox API.
 * Supports both HTTP(S) (`baseUrl` / `NEX_API_URL`) and Unix domain sockets (`socketPath` / `NEX_SOCKET`).
 */
export class NexSandbox {
  readonly baseUrl: string;
  readonly socketPath?: string;
  readonly namespace?: string;
  readonly isolation?: IsolationTier;
  readonly ttlSeconds?: number;
  readonly timeoutMs: number;
  readonly pythonImage: string;
  readonly nodeImage: string;
  readonly shellImage: string;

  private readonly apiToken?: string;

  constructor(options: NexSandboxOptions = {}) {
    const rawBaseUrl = options.baseUrl ?? process.env.NEX_API_URL ?? DEFAULT_BASE_URL;
    this.baseUrl = rawBaseUrl.replace(/\/+$/, "");
    this.apiToken = options.apiToken ?? process.env.NEX_API_TOKEN;
    this.socketPath = options.socketPath ?? process.env.NEX_SOCKET;
    this.namespace = options.namespace;
    this.isolation = options.isolation;
    this.ttlSeconds = options.ttlSeconds;
    this.timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    this.pythonImage = options.pythonImage ?? DEFAULT_PYTHON_IMAGE;
    this.nodeImage = options.nodeImage ?? DEFAULT_NODE_IMAGE;
    this.shellImage = options.shellImage ?? DEFAULT_SHELL_IMAGE;
  }

  /** Execute an arbitrary command inside an ephemeral Nex sandbox (`POST /v1/sandboxes`). */
  async execute(
    request: SandboxRequest,
    options?: { signal?: AbortSignal },
  ): Promise<SandboxResult> {
    const wireBody: Record<string, unknown> = {
      image: request.image,
      command: request.command,
    };

    const namespace = request.namespace ?? this.namespace;
    const isolation = request.isolation ?? this.isolation;
    const ttlSeconds = request.ttl_seconds ?? this.ttlSeconds;

    if (namespace !== undefined) wireBody.namespace = namespace;
    if (isolation !== undefined) wireBody.isolation = isolation;
    if (request.env !== undefined) wireBody.env = request.env;
    if (request.working_dir !== undefined) wireBody.working_dir = request.working_dir;
    if (request.files !== undefined) wireBody.files = encodeFiles(request.files);
    if (ttlSeconds !== undefined) wireBody.ttl_seconds = ttlSeconds;
    if (request.allow_network !== undefined) wireBody.allow_network = request.allow_network;
    if (request.allowed_domains !== undefined) wireBody.allowed_domains = request.allowed_domains;
    if (request.credentials !== undefined) wireBody.credentials = request.credentials;
    if (request.scrub_secrets !== undefined) wireBody.scrub_secrets = request.scrub_secrets;
    if (request.extract_paths !== undefined) wireBody.extract_paths = request.extract_paths;
    if (request.cpus !== undefined) wireBody.cpus = request.cpus;
    if (request.memory_bytes !== undefined) wireBody.memory_bytes = request.memory_bytes;

    const raw = await this.requestJSON<RawSandboxResult>(
      "POST",
      "/v1/sandboxes",
      wireBody,
      options?.signal,
    );

    return {
      sandbox_id: raw.sandbox_id,
      pool_hit: raw.pool_hit,
      isolation: raw.isolation,
      exit_code: raw.exit_code,
      stdout: raw.stdout ?? "",
      duration_ms: raw.duration_ms,
      extracted_files: decodeFiles(raw.extracted_files),
      secrets_redacted: raw.secrets_redacted,
      egress_events: raw.egress_events,
      credential_events: raw.credential_events,
      workspace_snapshot_id: raw.workspace_snapshot_id,
      destroyed_at: raw.destroyed_at,
    };
  }

  /** Run Python code in an ephemeral Nex sandbox (`python3 -c <code>`). */
  async runPython(code: string, options: RunCodeOptions = {}): Promise<SandboxResult> {
    const { image, signal, ...rest } = options;
    return this.execute(
      {
        ...rest,
        image: image ?? this.pythonImage,
        command: ["python3", "-c", code],
      },
      { signal },
    );
  }

  /** Run JavaScript/Node.js code in an ephemeral Nex sandbox (`node -e <code>`). */
  async runNode(code: string, options: RunCodeOptions = {}): Promise<SandboxResult> {
    const { image, signal, ...rest } = options;
    return this.execute(
      {
        ...rest,
        image: image ?? this.nodeImage,
        command: ["node", "-e", code],
      },
      { signal },
    );
  }

  /** Run a POSIX shell script in an ephemeral Nex sandbox (`sh -c <script>`). */
  async runShell(script: string, options: RunCodeOptions = {}): Promise<SandboxResult> {
    const { image, signal, ...rest } = options;
    return this.execute(
      {
        ...rest,
        image: image ?? this.shellImage,
        command: ["sh", "-c", script],
      },
      { signal },
    );
  }

  /** Query live telemetry for the pre-warmed sandbox pool (`GET /v1/sandboxes/pool`). */
  async poolStats(options?: { signal?: AbortSignal }): Promise<PoolStats> {
    return this.requestJSON<PoolStats>("GET", "/v1/sandboxes/pool", undefined, options?.signal);
  }

  private buildHeaders(hasBody: boolean): Record<string, string> {
    const headers: Record<string, string> = {
      Accept: "application/json",
    };
    if (hasBody) {
      headers["Content-Type"] = "application/json";
    }
    if (this.apiToken) {
      headers.Authorization = `Bearer ${this.apiToken}`;
    }
    return headers;
  }

  private buildSignal(callerSignal?: AbortSignal): AbortSignal {
    const timeoutSignal = AbortSignal.timeout(this.timeoutMs);
    if (!callerSignal) {
      return timeoutSignal;
    }
    return AbortSignal.any([callerSignal, timeoutSignal]);
  }

  private async requestJSON<T>(
    method: "GET" | "POST",
    path: string,
    body?: Record<string, unknown>,
    callerSignal?: AbortSignal,
  ): Promise<T> {
    const payload = body !== undefined ? JSON.stringify(body) : undefined;
    const headers = this.buildHeaders(payload !== undefined);

    if (this.socketPath) {
      return this.requestUnixSocket<T>(this.socketPath, method, path, headers, payload, callerSignal);
    }

    const signal = this.buildSignal(callerSignal);
    const response = await fetch(`${this.baseUrl}${path}`, {
      method,
      headers,
      body: payload,
      signal,
    });

    const rawText = await response.text();
    if (!response.ok) {
      throw new NexSandboxError(extractErrorMessage(response.status, rawText), response.status, rawText);
    }

    try {
      return JSON.parse(rawText) as T;
    } catch {
      throw new NexSandboxError(
        `nexd returned invalid JSON (${response.status})`,
        response.status,
        rawText,
      );
    }
  }

  private requestUnixSocket<T>(
    socketPath: string,
    method: "GET" | "POST",
    path: string,
    headers: Record<string, string>,
    payload?: string,
    callerSignal?: AbortSignal,
  ): Promise<T> {
    const signal = this.buildSignal(callerSignal);

    return new Promise<T>((resolve, reject) => {
      const reqHeaders: Record<string, string | number> = { ...headers };
      if (payload !== undefined) {
        reqHeaders["Content-Length"] = Buffer.byteLength(payload, "utf8");
      }

      const req = http.request(
        {
          socketPath,
          path,
          method,
          headers: reqHeaders,
          signal,
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on("data", (chunk: Buffer | string) => {
            chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
          });
          res.on("end", () => {
            const status = res.statusCode ?? 0;
            const rawText = Buffer.concat(chunks).toString("utf8");
            if (status < 200 || status >= 300) {
              reject(new NexSandboxError(extractErrorMessage(status, rawText), status, rawText));
              return;
            }
            try {
              resolve(JSON.parse(rawText) as T);
            } catch {
              reject(
                new NexSandboxError(`nexd returned invalid JSON (${status})`, status, rawText),
              );
            }
          });
        },
      );

      req.on("error", reject);

      if (payload !== undefined) {
        req.write(payload);
      }
      req.end();
    });
  }
}
