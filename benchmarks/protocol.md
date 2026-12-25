# Reproducible Side-by-Side Benchmark Protocol

This protocol defines how to compare **NexEngine (`nexd`)** against **Docker Engine (`dockerd`)** on Linux and **Nex Desktop (Apple Virtualization.framework)** against **Docker Desktop** on macOS without cherry-picking, hidden helper RAM, or incomparable workloads.

Any run that does not follow this protocol must be labeled **observational / non-comparable**.

---

## 1. Test Questions

1. **Linux footprint (idle vs load):** What is the total resident memory (RSS) and CPU usage of `nexd` vs `dockerd`, including supporting daemons (`containerd`, `containerd-shim*`), at idle and under steady synthetic workload?
2. **macOS footprint (idle vs load):** What is the total RSS of the full Nex Desktop stack (`NexDesktop` UI + `NexEngine` daemon + attributed `com.apple.Virtualization.VirtualMachine` XPC child) vs the full Docker Desktop stack (`com.docker.backend` + `Docker Desktop` + helpers + `com.docker.vmnetd` + `docker-agent` + attributed XPC VM child)?
3. **Lifecycle latency (cold vs warm):** Under identical image digests, resource limits, and storage drivers, how do image acquisition, full cold start, checkpoint restoration (when supported), and time to first correct output compare?

---

## 2. Mandatory Pre-Run Metadata

Before collecting numbers, record the following in the run directory (and keep raw outputs intact):

| Field | Requirement |
| :--- | :--- |
| Candidate version & commit | Exact `nex version`, `nexd` commit SHA, `docker version`, `containerd --version`, desktop app version |
| Host OS & kernel | Distribution, version, `uname -r`, architecture (`amd64`/`arm64`) |
| Guest OS & kernel (macOS VM) | Guest Linux kernel version, allocated vCPU, allocated RAM |
| CPU | Model name, physical/logical core count, virtualization flags (`vmx`/`svm` or Apple HV) |
| Memory | Total RAM, swap state (`0B` preferred for Linux lab runs) |
| Storage | Backing device class (NVMe/SSD/HDD), filesystem type (`ext4`/`xfs`/`apfs`), free GiB |
| Security & LSM | Active `/sys/kernel/security/lsm` modules (e.g., whether `bpf` LSM is active), cgroups version (`v2` expected) |
| Concurrency | Exact worker count / parallel container batch size |
| Workload & image digest | Pinned OCI digest (`sha256:...`), never a mutable tag alone |
| Cache policy | Cold (image & page cache purged before attempt) vs Warm (image cached, container recreated) |
| Timing source | Monotonic clock (`CLOCK_MONOTONIC` / Go `time.Now()` / `perf_counter_ns`), never wall clock deltas |

---

## 3. Process & Memory Accounting Rules

Never report only the top-level daemon PID. Record every process bucket separately **and** summed:

### Linux (`benchmarks/collect-host-metrics.sh`)
- `nexd`: direct `nexd` daemon RSS/CPU.
- `dockerd`: direct `dockerd` daemon RSS/CPU.
- `containerd`: reported separately and flagged as **shared** when both engines share one `containerd` instance.
- `containerd_shims`: all `containerd-shim*` processes (reflects per-container runtime overhead).
- `counts`: running and total container counts per engine.

### macOS (`benchmarks/macos-vz-rss.sh`)
- Apple's `com.apple.Virtualization.VirtualMachine` XPC helper runs with `ppid = 1`. Attributing it solely by `ppid` drops the largest memory consumer (~1 GiB+); summing all `VirtualMachine` processes conflates Nex and Docker.
- `macos-vz-rss.sh` uses read-only `lsof -nP -p <pid>` to attribute each XPC VM process by its open disk backing path:
  - `.nex/vm/` → **Nex Desktop stack**
  - `com.docker.docker` / `Docker.raw` / `docker-desktop` → **Docker Desktop stack**
  - Anything else → **`unattributed_vz_processes`** (never silently dropped or assigned to a competitor)
- Always run **one product at a time** (quit the other cleanly and confirm zero leftover VM XPC processes) for isolated idle/load comparisons.

---

## 4. Phase Separation (Do Not Blend Timings)

Measure and report each phase independently:

1. **Image acquisition:** Pull pinned digest into an empty content store (or explicitly mark cache-hit if measuring warm registry mirror).
2. **Full cold start:** Create + start + container PID 1 ready with image absent from local cache (or separate `pull` + `create+start` clearly).
3. **Checkpoint restoration (optional / hardware-gated):** Restore from a pre-captured snapshot/CRIU image. Mark **`EXCLUDED — hardware-capability-gated beta (KVM/CRIU unavailable on host)`** when Linux KVM/CRIU is unavailable.
4. **First correct output:** Monotonic duration from invocation until the workload produces a verified expected response (e.g., deterministic stdout sentinel or HTTP 200 payload match) and exits/passes healthcheck.

---

## 5. Sample Sizes, Warm-Ups & Fresh-Host Repeat

- **Warm-ups:** `5` unmeasured warm-up iterations per condition (discarded and logged separately).
- **Measured attempts:** Minimum **`30`** measured attempts per supported condition.
- **Statistics reported:** `count`, `min`, `p50` (median), `p95`, `p99`, `max`, `mean`, `stddev`, plus raw per-attempt values.
- **Fresh-host repeat:** Repeat the full matrix on a **second clean disposable host** (different VM/instance, no developer checkout) to detect host-specific artifacts.
- **Fixed timeouts:**
  - Single lifecycle command / health probe: `60 s`
  - Image pull phase: `180 s`
  - Batch fan-out phase: `180 s`
- **Failed attempt treatment:** Never silently drop or auto-retry failed attempts. Record every timeout, OOM, or exit-code mismatch in the raw dataset with its failure class and report `attempts_total`, `attempts_succeeded`, and `attempts_failed` alongside latency percentiles.

---

## 6. Execution Steps

### Linux Idle vs Load Footprint

1. Provision a clean disposable Linux host (no production services, no CI runners).
2. Start only the candidate engine (`nexd` or `dockerd`), wait `60 s` after boot/startup, confirm `0` running workloads.
3. Capture idle snapshot:
   ```bash
   ./benchmarks/collect-host-metrics.sh --label idle-nex > results/linux-idle-nex.json
   ```
4. Deploy the pinned synthetic workload (identical image digest, CPU/memory limits, and replica count for both engines), wait `60 s` for steady state.
5. Capture load snapshot:
   ```bash
   ./benchmarks/collect-host-metrics.sh --label load-nex > results/linux-load-nex.json
   ```
6. Repeat steps 2–5 for `dockerd` on a clean boot / reset snapshot (ensuring shared `containerd` state is either isolated or documented).

### macOS Apple VZ Idle vs Load Footprint

1. Quit both Docker Desktop and Nex Desktop completely. Confirm no stray `com.apple.Virtualization.VirtualMachine` processes remain.
2. Start **only** Nex Desktop, wait `60 s`, confirm `0` running workloads (or document exact running count):
   ```bash
   ./benchmarks/macos-vz-rss.sh --label idle-nex > results/macos-idle-nex.json
   ```
3. Run the identical synthetic workload inside Nex Desktop, wait `60 s`:
   ```bash
   ./benchmarks/macos-vz-rss.sh --label load-nex > results/macos-load-nex.json
   ```
4. Quit Nex Desktop cleanly, confirm `unattributed_vz_processes` is empty.
5. Start **only** Docker Desktop (configured with matching guest vCPU and RAM allocation), wait `60 s`, and capture `idle-docker` and `load-docker`.

---

## 7. Non-Comparable Cases (Mandatory Exclusion Triggers)

Label a comparison **non-comparable** and exclude it from headline ratios if any of the following differ between candidates:

- Shared production host carrying unrelated live services or CI runners.
- Mismatched guest vCPU/RAM allocation on macOS Desktop VMs.
- Unmatched OCI image tags/digests or unequal cache state (cold vs warm mixed).
- Different isolation tiers compared as if equal (e.g., standard `runc`/`crun` vs `gVisor`/`Kata`/`Firecracker`).
- Active `bpf_lsm` / seccomp / firewall policy enabled on one engine and disabled on the other.
- Sample count `< 30` measured attempts (label as **observational only**).
- Missing supporting process RSS (e.g., omitting `containerd` or `com.apple.Virtualization.VirtualMachine`).

---

## 8. Mandatory Losing-Metrics Disclosure

Every published summary **must** list every suite where the comparison product outperformed NexEngine, with the same prominence and precision as winning suites.

Example disclosure template (filled here with the **observational `n = 5` `2026-12-19` snapshot** — NOT a compliant `n >= 30` run):

| Suite | NexEngine | Docker Engine | Winner | Notes |
| :--- | ---: | ---: | :--- | :--- |
| Warm container start (p50) | `739 ms` | `405 ms` | **Docker (`1.82x` faster)** | Observational `n = 5`, `nexd 0.1.0-mvp` |
| OverlayFS 4 KiB write IOPS (avg) | `1,181 IOPS` | `2,149 IOPS` | **Docker (`1.82x` faster)** | Observational `n = 5`, `nexd 0.1.0-mvp` |
| Network stream throughput (avg) | `0.69 Gbps` | `1.13 Gbps` | **Docker (`1.64x` faster)** | Observational `n = 5`, `nexd 0.1.0-mvp` |

Do not publish partial tables that omit trailing metrics.
