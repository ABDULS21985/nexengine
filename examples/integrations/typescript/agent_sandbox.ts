import crypto from "node:crypto";
import {
  DEFAULT_SOCKET_PATH,
  NexAPIError,
  NexClient,
  type ExecRequest,
  type IsolationTier,
  type WorkloadRequest,
} from "../../../sdk/typescript/src/index.ts";

function createClient(): NexClient {
  const baseUrl = process.env.NEX_BASE_URL;
  const bearerToken = process.env.NEX_BEARER_TOKEN;
  if (baseUrl) {
    return new NexClient({ baseUrl, bearerToken });
  }
  const socketPath = process.env.NEX_SOCKET ?? DEFAULT_SOCKET_PATH;
  return new NexClient({ socketPath, bearerToken });
}

async function main(): Promise<void> {
  const client = createClient();
  const namespace = process.env.NEX_NAMESPACE ?? "nex-default";
  const isolation = (process.env.NEX_ISOLATION ?? "microvm") as IsolationTier;
  const image = process.env.NEX_SANDBOX_IMAGE ?? "node:22-alpine";
  const sandboxId = `ts-agent-${crypto.randomBytes(4).toString("hex")}`;

  const health = await client.health();
  console.log(`Connected to nexd ${health.daemon_version} (status=${health.status})`);

  let created = false;
  try {
    // 1. Start a detached, zero-egress, read-only-rootfs sandbox.
    const workloadReq: WorkloadRequest = {
      id: sandboxId,
      namespace,
      image,
      command: ["sleep", "300"],
      isolation,
      network_mode: "isolated",
      read_only_rootfs: true,
      detach: true,
      resources: {
        cpus: 1,
        memory_bytes: 256 * 1024 * 1024,
        pids_limit: 64,
      },
      labels: {
        example: "typescript-agent-sandbox",
      },
    };

    const started = await client.runWorkload(workloadReq);
    created = true;
    console.log(
      `Started sandbox ${started.id} (runtime=${started.runtime}, status=${started.status})`,
    );

    // 2. Execute untrusted AI-generated JavaScript inside the sandbox.
    const execReq: ExecRequest = {
      namespace,
      command: [
        "node",
        "-e",
        "console.log(JSON.stringify({ node: process.version, total: [1,2,3,4,5].reduce((a,b)=>a+b, 0) }))",
      ],
    };
    const execRes = await client.execWorkload(started.id, execReq);
    console.log(`Execution exit_code=${execRes.exit_code}`);
    if (execRes.output) {
      console.log(`Agent output:\n${execRes.output.trim()}`);
    }

    // 3. Stream recent sandbox logs.
    console.log("Recent sandbox logs:");
    for await (const line of client.streamLogs(started.id, { namespace, tail: 20 })) {
      console.log(`  ${line}`);
    }

    if (execRes.exit_code !== 0) {
      process.exitCode = execRes.exit_code;
    }
  } catch (err) {
    if (err instanceof NexAPIError) {
      console.error(`nexd API error (${err.statusCode}): ${err.message}`);
    } else {
      console.error("Unexpected error:", err);
    }
    process.exitCode = 1;
  } finally {
    // 4. Always tear down the sandbox cleanly.
    if (created) {
      await client.stopWorkload(sandboxId, { namespace, timeout: "5s" }).catch(() => {});
      await client
        .removeWorkload(sandboxId, { namespace, force: true })
        .then(() => console.log(`Destroyed sandbox ${sandboxId}`))
        .catch((err) => console.error(`Cleanup warning for ${sandboxId}:`, err));
    }
  }
}

await main();
