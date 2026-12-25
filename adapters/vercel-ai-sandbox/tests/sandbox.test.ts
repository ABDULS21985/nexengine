import assert from "node:assert/strict";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import fs from "node:fs/promises";
import { after, before, describe, it } from "node:test";
import {
  NexSandbox,
  NexSandboxError,
  createNexSandboxTools,
  nexSandboxTool,
  type PoolStats,
} from "@veyndnex/sandbox";

interface RecordedRequest {
  method: string;
  url: string;
  authorization?: string;
  body?: Record<string, unknown>;
}

function createMockNexd() {
  const requests: RecordedRequest[] = [];
  let nextError: { status: number; body: string } | null = null;

  const poolStatsFixture: PoolStats = {
    ready: 4,
    target_size: 4,
    active: 1,
    hits: 42,
    misses: 3,
    reaped: 1,
    default_image: "python:3.12-slim",
    default_isolation: "gvisor",
    namespace: "default",
  };

  const server = http.createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) {
      chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
    }
    const rawBody = Buffer.concat(chunks).toString("utf8");
    const parsedBody = rawBody ? (JSON.parse(rawBody) as Record<string, unknown>) : undefined;

    requests.push({
      method: req.method ?? "",
      url: req.url ?? "",
      authorization: req.headers.authorization,
      body: parsedBody,
    });

    if (nextError) {
      const err = nextError;
      nextError = null;
      res.writeHead(err.status, { "Content-Type": "application/json" });
      res.end(err.body);
      return;
    }

    if (req.method === "GET" && req.url === "/v1/sandboxes/pool") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(poolStatsFixture));
      return;
    }

    if (req.method === "POST" && req.url === "/v1/sandboxes" && parsedBody) {
      const command = parsedBody.command as string[];
      const files = parsedBody.files as Record<string, string> | undefined;
      const extractedFiles: Record<string, string> = {};

      if (files) {
        for (const [filePath, b64] of Object.entries(files)) {
          const decoded = Buffer.from(b64, "base64");
          // Echo back transformed artifact to verify full base64 round-trip.
          extractedFiles[`${filePath}.out`] = Buffer.concat([
            Buffer.from("echo:"),
            decoded,
          ]).toString("base64");
        }
      }

      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          sandbox_id: "sbx-test-123",
          pool_hit: true,
          isolation: parsedBody.isolation ?? "gvisor",
          exit_code: 0,
          stdout: `ran:${command.join(" ")}`,
          duration_ms: 17,
          extracted_files: Object.keys(extractedFiles).length > 0 ? extractedFiles : undefined,
          secrets_redacted: parsedBody.scrub_secrets ? 2 : 0,
          destroyed_at: "2026-12-21T12:00:00Z",
        }),
      );
      return;
    }

    res.writeHead(404, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error: "not found" }));
  });

  return {
    server,
    requests,
    poolStatsFixture,
    failNext(status: number, body: string) {
      nextError = { status, body };
    },
  };
}

describe("@veyndnex/sandbox", () => {
  const mock = createMockNexd();
  let baseUrl = "";

  before(async () => {
    await new Promise<void>((resolve) => {
      mock.server.listen(0, "127.0.0.1", () => resolve());
    });
    const addr = mock.server.address();
    assert.ok(addr && typeof addr === "object");
    baseUrl = `http://127.0.0.1:${addr.port}`;
  });

  after(async () => {
    await new Promise<void>((resolve, reject) => {
      mock.server.close((err) => (err ? reject(err) : resolve()));
    });
  });

  it("executes a sandbox request with base64 file round-trip and Bearer auth", async () => {
    const client = new NexSandbox({
      baseUrl,
      apiToken: "tok_secret_123",
      namespace: "ai-prod",
      isolation: "firecracker",
      ttlSeconds: 45,
    });

    const binaryPayload = new Uint8Array([0, 1, 2, 255]);
    const res = await client.execute({
      image: "python:3.12-slim",
      command: ["python3", "-c", "print(1)"],
      files: {
        "/workspace/hello.txt": "hello world",
        "/workspace/bin.dat": binaryPayload,
      },
      extract_paths: ["/workspace/hello.txt.out", "/workspace/bin.dat.out"],
      scrub_secrets: true,
    });

    assert.equal(res.sandbox_id, "sbx-test-123");
    assert.equal(res.pool_hit, true);
    assert.equal(res.isolation, "firecracker");
    assert.equal(res.exit_code, 0);
    assert.equal(res.stdout, "ran:python3 -c print(1)");
    assert.equal(res.duration_ms, 17);
    assert.equal(res.secrets_redacted, 2);

    assert.ok(res.extracted_files);
    assert.equal(
      Buffer.from(res.extracted_files["/workspace/hello.txt.out"]).toString("utf8"),
      "echo:hello world",
    );
    assert.deepEqual(
      res.extracted_files["/workspace/bin.dat.out"],
      new Uint8Array([...Buffer.from("echo:"), 0, 1, 2, 255]),
    );

    const lastReq = mock.requests.at(-1);
    assert.ok(lastReq);
    assert.equal(lastReq.authorization, "Bearer tok_secret_123");
    assert.equal(lastReq.body?.namespace, "ai-prod");
    assert.equal(lastReq.body?.isolation, "firecracker");
    assert.equal(lastReq.body?.ttl_seconds, 45);
    const wireFiles = lastReq.body?.files as Record<string, string>;
    assert.equal(wireFiles["/workspace/hello.txt"], Buffer.from("hello world").toString("base64"));
    assert.equal(wireFiles["/workspace/bin.dat"], Buffer.from(binaryPayload).toString("base64"));
  });

  it("supports runPython, runNode, and runShell helpers", async () => {
    const client = new NexSandbox({ baseUrl });

    const py = await client.runPython("print(2 + 2)");
    assert.equal(py.stdout, "ran:python3 -c print(2 + 2)");
    assert.equal(mock.requests.at(-1)?.body?.image, "python:3.12-slim");

    const js = await client.runNode("console.log(42)");
    assert.equal(js.stdout, "ran:node -e console.log(42)");
    assert.equal(mock.requests.at(-1)?.body?.image, "node:22-slim");

    const sh = await client.runShell("echo hi");
    assert.equal(sh.stdout, "ran:sh -c echo hi");
    assert.equal(mock.requests.at(-1)?.body?.image, "alpine:3.20");
  });

  it("queries warm pool stats via GET /v1/sandboxes/pool", async () => {
    const client = new NexSandbox({ baseUrl, apiToken: "tok_pool" });
    const stats = await client.poolStats();

    assert.deepEqual(stats, mock.poolStatsFixture);
    assert.equal(mock.requests.at(-1)?.authorization, "Bearer tok_pool");
  });

  it("throws NexSandboxError with status and parsed message on HTTP errors", async () => {
    const client = new NexSandbox({ baseUrl });
    mock.failNext(503, JSON.stringify({ error: "sandbox manager is not initialized" }));

    await assert.rejects(
      () => client.poolStats(),
      (err: unknown) => {
        assert.ok(err instanceof NexSandboxError);
        assert.equal(err.status, 503);
        assert.match(err.message, /sandbox manager is not initialized/);
        return true;
      },
    );
  });

  it("supports Unix domain socket transport via socketPath", async () => {
    const tmpDir = await fs.mkdtemp(path.join(os.tmpdir(), "nex-sandbox-test-"));
    const socketPath = path.join(tmpDir, "nexd.sock");
    const unixMock = createMockNexd();

    await new Promise<void>((resolve) => {
      unixMock.server.listen(socketPath, () => resolve());
    });

    try {
      const client = new NexSandbox({ socketPath, apiToken: "unix_tok" });
      const stats = await client.poolStats();
      assert.equal(stats.ready, 4);
      assert.equal(unixMock.requests.at(-1)?.authorization, "Bearer unix_tok");

      const res = await client.runShell("uname -a");
      assert.equal(res.stdout, "ran:sh -c uname -a");
    } finally {
      await new Promise<void>((resolve, reject) => {
        unixMock.server.close((err) => (err ? reject(err) : resolve()));
      });
      await fs.rm(tmpDir, { recursive: true, force: true });
    }
  });

  it("nexSandboxTool exposes Vercel AI SDK v4/v5 schema and executes code", async () => {
    const tool = nexSandboxTool({
      baseUrl,
      isolation: "gvisor",
      scrubSecrets: true,
    });

    assert.ok(tool.description.length > 0);
    assert.equal(tool.parameters, tool.inputSchema);
    assert.equal(Reflect.get(tool.parameters, Symbol.for("vercel.ai.schema")), true);
    assert.equal(tool.parameters.jsonSchema.type, "object");
    assert.deepEqual(tool.parameters.jsonSchema.required, ["language", "code"]);

    const out = await tool.execute({
      language: "python",
      code: "print('hello')",
      files: { "/workspace/a.txt": "abc" },
      allowedDomains: ["api.github.com"],
      ttlSeconds: 20,
    });

    assert.equal(out.sandboxId, "sbx-test-123");
    assert.equal(out.exitCode, 0);
    assert.equal(out.stdout, "ran:python3 -c print('hello')");
    assert.equal(out.durationMs, 17);
    assert.equal(out.poolHit, true);
    assert.equal(out.isolation, "gvisor");
    assert.equal(out.secretsRedacted, 2);
    assert.equal(out.extractedFiles["/workspace/a.txt.out"], "echo:abc");

    const lastReq = mock.requests.at(-1);
    assert.equal(lastReq?.body?.allow_network, true);
    assert.deepEqual(lastReq?.body?.allowed_domains, ["api.github.com"]);
    assert.equal(lastReq?.body?.ttl_seconds, 20);
  });

  it("createNexSandboxTools returns spreadable runPython, runNode, runShell tools", async () => {
    const tools = createNexSandboxTools({
      baseUrl,
      isolation: "firecracker",
      credentials: [
        {
          env_var: "API_KEY",
          secret: "real_secret",
          allowed_hosts: ["api.example.com"],
        },
      ],
    });

    assert.deepEqual(Object.keys(tools).sort(), ["runNode", "runPython", "runShell"]);
    assert.equal(tools.runPython.parameters, tools.runPython.inputSchema);

    const pyOut = await tools.runPython.execute({ code: "print('py')" });
    assert.equal(pyOut.stdout, "ran:python3 -c print('py')");
    assert.equal(pyOut.isolation, "firecracker");
    assert.deepEqual(mock.requests.at(-1)?.body?.credentials, [
      {
        env_var: "API_KEY",
        secret: "real_secret",
        allowed_hosts: ["api.example.com"],
      },
    ]);

    const nodeOut = await tools.runNode.execute({ code: "console.log('js')" });
    assert.equal(nodeOut.stdout, "ran:node -e console.log('js')");

    const shOut = await tools.runShell.execute({ code: "echo sh" });
    assert.equal(shOut.stdout, "ran:sh -c echo sh");
  });
});
