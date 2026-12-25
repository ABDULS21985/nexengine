# NexEngine Public Proof & Benchmarks

> **Maturity & Scope Disclosure (Honest Status)**
>
> - **NexEngine Core:** `v0.9.0-beta.2` (`8390b9f`, proprietary core daemon `nexd`, CLI `nex`, Console, and Sentinel).
> - **Nex Desktop:** `v0.10.0-native.11` (macOS Apple Virtualization.framework desktop runtime).
> - **Formal GA Subsystems:** **`0`** (`12` Production Core subsystems are `beta`; `10` subsystems — `vm`, `tee`, `sial_cache`, `wasmpool`, `ai_sandbox`, `models`, `chaos`, `forensics`, `edge`, and `sync` — are `experimental`).
> - **Veyndi Sentinel:** `v0.1.0-rc6` — G3 Production Certification is currently **BLOCKED** pending external lab, live provider, 30-day SLO, legal rights, CI SLSA L3, and multi-role sign-off gates.
> - **Compliance:** No external SOC 2 Type II, PCI-DSS AOC, FedRAMP ATO, or CMVP FIPS 140-3 certificate has been issued yet.
> - **License of *this* repository:** **Apache-2.0** (see [`LICENSE`](LICENSE)). This repository contains public benchmark methodology, read-only metric collectors, and synthetic demo documentation only. The NexEngine core engine (`nexd`, `nex`, Console, Sentinel) remains proprietary; thin client adapters (`@veyndnex/sandbox`, `nex-sandbox`, `setup-nex`) are separately carved out under Apache-2.0.

---

## Why This Repo Exists

Infrastructure claims are cheap. Most runtime comparisons cherry-pick warm loops, ignore hypervisor XPC helper RAM, or publish screenshots without scripts.

This staging repository gives engineers, reviewers, and CISOs three reproducible artifacts:

1. **A fair, reproducible benchmark protocol** ([`benchmarks/protocol.md`](benchmarks/protocol.md)) that separates image pull, cold start, checkpoint restore, and first correct output — and mandates reporting **where NexEngine loses**.
2. **Read-only host metric collectors** for Linux ([`benchmarks/collect-host-metrics.sh`](benchmarks/collect-host-metrics.sh)) and macOS Apple Virtualization.framework ([`benchmarks/macos-vz-rss.sh`](benchmarks/macos-vz-rss.sh)) that attribute memory across supporting processes without hiding helper daemons or VM XPC children.
3. **A synthetic governed-agent demo specification** ([`demo/README.md`](demo/README.md)) using zero live customer data, documenting how NexEngine isolates credentials and egress for autonomous workloads.

### Official Links

- Product overview: <https://veyndnex.com>
- Documentation & stability matrix: <https://docs.veyndnex.com>
- Current release manifest: <https://veyndnex.com/downloads/latest/latest.json>
- Stability matrix: <https://docs.veyndnex.com/reference/stability-matrix/>
- Trust & conformance disclosures: <https://docs.veyndnex.com/security/trust-and-conformance/>

---

## 60-Second Quick Start

Install NexEngine Core (`v0.9.0-beta.2`) on Linux or macOS:

```bash
curl -fsSL https://get.veyndnex.com | sudo sh
nex version
nex doctor
```

## Owned Public Production & UAT Proof

These are **owned, publicly reachable deployments** running on NexEngine (isolated namespaces on Linux). They are shared as live operational proof — *not* as synthetic benchmarks, third-party audits, or formal SLAs:

| Live Surface | Stack | Namespace Isolation | Case Study |
| :--- | :--- | :--- | :--- |
| <https://digicorecba.com/> | DigiCore CBS 6-service Core Banking UAT (Spring Boot 4 / Java 25, PG16, Redis 7, Keycloak 26.0, Vault 1.18, React/Nginx) | `cba-uat` | [Read Case Study](https://docs.veyndnex.com/blog/migrating-digicore-cbs-core-banking-off-docker-onto-nexengine/) |
| <https://aml.veyndi.com> | Veyndi AML compliance application (API, worker, web, PostgreSQL 16, ClamAV 1.4.3) | `veyndi-aml` | [Read Case Study](https://docs.veyndnex.com/blog/running-veyndi-aml-and-keycloak-oidc-natively-without-docker/) |
| <https://login.veyndi.com> | Keycloak 26.7.2 OIDC identity provider (Keycloak, PostgreSQL 16.15) | `veyndi-identity` | [Read Case Study](https://docs.veyndnex.com/blog/running-veyndi-aml-and-keycloak-oidc-natively-without-docker/) |
| <https://apexpreps.com> | ApexPrep web, API, data, and cache stack (web, API, PostgreSQL 17, Valkey 8, Mailpit) | `nex-default` | — |

> **Observational note:** Live production services run on a shared host with mixed workloads and are **excluded** from controlled head-to-head benchmark runs. Controlled performance numbers require a dedicated, disposable host per [`benchmarks/protocol.md`](benchmarks/protocol.md).

---

## Observational Benchmark Caveat (Current Snapshot)

The most recent committed Linux head-to-head run (`2026-12-19`, Ubuntu 24.04, 8 vCPU, Linux `6.8.0-155-generic`, `nexd 0.1.0-mvp` on `containerd 2.2.1` vs `docker 29.1.3` API 1.52) is **observational and directional only (`n = 5` iterations, pre-beta `nexd`, no fresh-host repeat)**. It is **not** a statistically conclusive claim under [`benchmarks/protocol.md`](benchmarks/protocol.md) (which requires 5 warm-ups + ≥ 30 measured runs + fresh-host repeat).

| Suite (`n = 5`, p50 / avg) | NexEngine | Docker Engine | Relative (`nex / docker`) | Faster |
| :--- | ---: | ---: | ---: | :--- |
| Parallel container fan-out (p50) | `1,392 ms` | `2,413 ms` | `1.73x` | NexEngine |
| Image pull throughput (p50) | `599 ms` | `978 ms` | `1.63x` | NexEngine |
| Cold container start (p50) | `1,397 ms` | `1,425 ms` | `1.02x` | NexEngine (within noise) |
| **Warm container start (p50)** | **`739 ms`** | **`405 ms`** | **`0.55x`** | **Docker (`1.82x` faster)** |
| **OverlayFS 4 KiB write IOPS (avg)** | **`1,181 IOPS`** | **`2,149 IOPS`** | **`0.55x`** | **Docker (`1.82x` faster)** |
| **Network stream throughput (avg)** | **`0.69 Gbps`** | **`1.13 Gbps`** | **`0.61x`** | **Docker (`1.64x` faster)** |

Host reference disk I/O (4 KiB random temp file): `140,144 IOPS` avg.

### Explicitly Disclaimed / Unmeasured Items

- **5,000-node / 100,000-workload simulation** (`422,879 placements/sec`, `0.7115 ms` scheduler P99): in-process hollow-node simulator only — excludes WAN RTT, TLS/gRPC wire cost, disk `fsync`, WireGuard/XDP kernel paths, and CRIU I/O.
- **CRIU warm restore latency, Firecracker microVM forking latency, CoW volume cloning latency, and SIAL NVMe read latency:** currently **unmeasured engineering targets** until backed by committed Linux KVM/NVMe JSON artifacts.
- **Conformance suite:** `211/211` PASS (`-race`) with **`2` env-gated live suites skipped** (`NEX_LIVE_CONFORMANCE=1`, `NEX_CONFORMANCE_SOCKET`). Do not interpret unit/socket counts as full live `critest` or `oci-runtime-tool` certification.

---

## Repository Contents

```text
.
├── LICENSE                              # Verbatim Apache License, Version 2.0
├── README.md                            # This file
├── benchmarks/
│   ├── protocol.md                      # Reproducible Linux & macOS benchmark protocol
│   ├── collect-host-metrics.sh          # Read-only Linux RSS/CPU/metadata JSON collector
│   └── macos-vz-rss.sh                  # Read-only macOS VZ XPC child RSS JSON collector
├── demo/
│   └── README.md                        # Synthetic governed-agent loan portfolio demo overview
└── publish-github-repo.sh               # Safe publish helper (dry-run by default; --execute required)
```

## Quick Start (Read-Only Telemetry)

On Linux:

```bash
./benchmarks/collect-host-metrics.sh --label idle > host-idle.json
```

On macOS (compares `NexDesktop` + `NexEngine` + its attributed `com.apple.Virtualization.VirtualMachine` XPC child against Docker Desktop + its attributed processes):

```bash
./benchmarks/macos-vz-rss.sh --label idle > macos-idle.json
```

Both scripts are strictly read-only, require no `sudo`, inspect no secrets or environment variables, and emit redacted JSON metadata.

## Publishing Note

`publish-github-repo.sh` performs pre-flight integrity checks (Apache-2.0 checksum, `bash -n`, secret/IP scan) and runs in **dry-run mode by default**. Passing `--execute` is required to create a GitHub repository or push commits.

## Additional Directories in This Public Repository

- `adapters/vercel-ai-sandbox/` — Apache-2.0 TypeScript / Vercel AI SDK adapter (`@veyndnex/sandbox`)
- `adapters/nex-sandbox-py/` — Apache-2.0 Python SDK adapter (`nex-sandbox`)
- `adapters/setup-nex/` — Apache-2.0 GitHub Action (`ABDULS21985/setup-nex@v1`, tagged `v1.0.2`)
- `examples/ai-agent-sandbox/` — Self-contained simulated AI coding agent isolation demo
- `examples/governed-agent-demo/` — Synthetic governed-agent loan portfolio demo harness (`setup.sh`, `reset.sh`, `verify.py`)
- `examples/integrations/` — Framework integration snippets (Anthropic, CrewAI, LangChain, MCP, OpenAI Agents, CI)
