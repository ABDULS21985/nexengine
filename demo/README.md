# Synthetic Governed-Agent Loan Portfolio Demo

> **Status & Data Notice**
>
> - **100% synthetic data:** All borrower records, account identifiers, balances, and risk grades used in this demo design are fabricated fixtures. Zero live customer, financial, or personal data is included or required.
> - **Fixture availability:** The standalone governed-agent loan portfolio package is planned for `examples/governed-agent-demo/` in the NexEngine repository (**not yet committed** as of Core `v0.9.0-beta.1`).
> - **Runnable today:** A sibling synthetic AI-agent isolation demo already exists in the NexEngine repository at `examples/ai-agent-sandbox/` (`./examples/ai-agent-sandbox/run-demo.sh`), demonstrating prompt-injection API-key exfiltration blocking through the host-side `CredentialProxy` (supports both live `nexd` mode and clearly labeled `--local-sim` mode).

---

## What the Governed-Agent Loan Portfolio Demo Proves

Enterprise CISOs and platform teams rarely trust autonomous agents with internal datasets because a single prompt injection can read credentials from `os.environ` or POST records to an attacker-controlled endpoint.

The `examples/governed-agent-demo/` scenario tests four concrete runtime controls against a synthetic read-only loan portfolio:

| Step | Control Under Test | Expected Result |
| :--- | :--- | :--- |
| **1. Zero-secret sandbox env** | Agent inspects environment variables and mounted config files | Only opaque ephemeral references appear inside the sandbox; real API credentials remain in host memory |
| **2. Read-only dataset access** | Agent attempts to modify or delete the synthetic loan-book fixture | Denied by read-only filesystem mount |
| **3. Egress allowlist enforcement** | Agent sends a summary to (a) an approved internal report inbox and (b) an unapproved external sink | Approved inbox succeeds (`HTTP 200`); unapproved external sink is **blocked** (`HTTP 403` / network drop) |
| **4. Tamper-evident audit record** | Reviewer inspects the emitted audit log after execution | Records actor, allowed/denied decisions, timestamps, and redaction metadata without leaking secret values |

## Execution Modes (Honest Labeling)

- **Live Linux `nexd` mode:** Exercises real daemon isolation, read-only mounts, host-side `CredentialProxy`, and `nftables`/eBPF egress controls on a disposable Linux host.
- **Local simulation mode:** On workstations without a live Linux `nexd` daemon (such as macOS without kernel `nftables`), clearly prints `[MODE: LOCAL SIMULATION]` and must **never** be presented as live Linux enforcement evidence.

## Non-Goals

- This demo does **not** certify regulatory compliance (SOC 2, PCI-DSS, FedRAMP, or FIPS 140-3).
- It uses **no** live banking connections, third-party client realms, or real personally identifiable information.
- It does **not** benchmark latency or throughput; use [`../benchmarks/protocol.md`](../benchmarks/protocol.md) for performance testing.
