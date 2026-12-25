#!/usr/bin/env bash
# Read-only Linux host & container runtime metric collector.
# Emits a single JSON document to stdout with zero mutations, zero sudo,
# and no environment variables, secrets, tokens, or IP addresses collected.

set -euo pipefail

LABEL="unspecified"
INCLUDE_HOSTNAME="false"
CLI_TIMEOUT_SEC="5"

usage() {
  cat <<'EOF'
Usage: collect-host-metrics.sh [OPTIONS]

Read-only Linux metric collector outputting JSON for side-by-side nexd vs dockerd
comparisons (kernel, CPU, RAM, daemon RSS/CPU, container counts, uptime).

Options:
  --label <name>       Optional measurement label (e.g., idle-nex, load-docker)
  --include-hostname   Include system hostname (default: redacted)
  -h, --help           Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --label)
      [[ $# -ge 2 ]] || { echo "error: --label requires a value" >&2; exit 2; }
      LABEL="$2"
      shift 2
      ;;
    --include-hostname)
      INCLUDE_HOSTNAME="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "error: python3 is required for safe JSON encoding" >&2
  exit 1
fi

export NEX_BENCH_LABEL="$LABEL"
export NEX_BENCH_INCLUDE_HOSTNAME="$INCLUDE_HOSTNAME"
export NEX_BENCH_CLI_TIMEOUT="$CLI_TIMEOUT_SEC"

python3 - <<'PY'
import json
import os
import platform
import shutil
import subprocess
import time
from datetime import datetime, timezone


def run_cmd(args, timeout=5):
    try:
        res = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.returncode, res.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None, ""


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return None


def parse_os_pretty():
    data = read_text("/etc/os-release")
    if not data:
        return platform.platform()
    for line in data.splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return platform.platform()


def parse_cpu_model():
    data = read_text("/proc/cpuinfo")
    if data:
        for line in data.splitlines():
            if line.lower().startswith("model name") and ":" in line:
                return line.split(":", 1)[1].strip()
    return platform.processor() or None


def parse_meminfo():
    raw = read_text("/proc/meminfo")
    if not raw:
        return {"total_mib": None, "available_mib": None, "used_approx_mib": None, "swap_total_mib": None}
    vals = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(":"):
            try:
                vals[parts[0][:-1]] = int(parts[1])
            except ValueError:
                pass
    total = vals.get("MemTotal")
    avail = vals.get("MemAvailable")
    swap_total = vals.get("SwapTotal")
    used = (total - avail) if (total is not None and avail is not None) else None
    return {
        "total_mib": round(total / 1024.0, 2) if total is not None else None,
        "available_mib": round(avail / 1024.0, 2) if avail is not None else None,
        "used_approx_mib": round(used / 1024.0, 2) if used is not None else None,
        "swap_total_mib": round(swap_total / 1024.0, 2) if swap_total is not None else None,
    }


def parse_uptime_seconds():
    raw = read_text("/proc/uptime")
    if not raw:
        return None
    try:
        return round(float(raw.split()[0]), 2)
    except (ValueError, IndexError):
        return None


def parse_loadavg():
    raw = read_text("/proc/loadavg")
    if not raw:
        return None
    parts = raw.split()
    if len(parts) < 3:
        return None
    try:
        return {"1m": float(parts[0]), "5m": float(parts[1]), "15m": float(parts[2])}
    except ValueError:
        return None


def parse_root_disk():
    try:
        usage = shutil.disk_usage("/")
        return {
            "total_gib": round(usage.total / (1024 ** 3), 2),
            "used_gib": round(usage.used / (1024 ** 3), 2),
            "free_gib": round(usage.free / (1024 ** 3), 2),
        }
    except OSError:
        return None


def collect_process_stats():
    # Use comm only (never full argv) so no CLI tokens/secrets can leak into output.
    rc, out = run_cmd(["ps", "-eo", "pid=,rss=,pcpu=,comm="], timeout=5)
    buckets = {
        "nexd": {"process_count": 0, "rss_kib": 0, "cpu_pct_sum": 0.0},
        "dockerd": {"process_count": 0, "rss_kib": 0, "cpu_pct_sum": 0.0},
        "containerd": {"process_count": 0, "rss_kib": 0, "cpu_pct_sum": 0.0, "shared_runtime": True},
        "containerd_shims": {"process_count": 0, "rss_kib": 0, "cpu_pct_sum": 0.0, "shared_runtime": True},
    }
    if rc != 0:
        return None
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        _pid, rss_s, cpu_s, comm = parts
        name = os.path.basename(comm.strip())
        try:
            rss_kib = int(rss_s)
            cpu_pct = float(cpu_s)
        except ValueError:
            continue
        target = None
        if name == "nexd":
            target = "nexd"
        elif name == "dockerd":
            target = "dockerd"
        elif name == "containerd":
            target = "containerd"
        elif name.startswith("containerd-shim"):
            target = "containerd_shims"
        if target:
            buckets[target]["process_count"] += 1
            buckets[target]["rss_kib"] += rss_kib
            buckets[target]["cpu_pct_sum"] = round(buckets[target]["cpu_pct_sum"] + cpu_pct, 2)

    for info in buckets.values():
        info["rss_mib"] = round(info["rss_kib"] / 1024.0, 2)
    return buckets


def count_lines_cmd(args, timeout):
    rc, out = run_cmd(args, timeout=timeout)
    if rc != 0:
        return None
    return sum(1 for line in out.splitlines() if line.strip())


def collect_container_counts(timeout):
    nex_bin = shutil.which("nex")
    docker_bin = shutil.which("docker")
    return {
        "nex": {
            "cli_present": bool(nex_bin),
            "running": count_lines_cmd([nex_bin, "ps", "-q", "-A"], timeout) if nex_bin else None,
            "total": count_lines_cmd([nex_bin, "ps", "-a", "-q", "-A"], timeout) if nex_bin else None,
        },
        "docker": {
            "cli_present": bool(docker_bin),
            "running": count_lines_cmd([docker_bin, "ps", "-q"], timeout) if docker_bin else None,
            "total": count_lines_cmd([docker_bin, "ps", "-a", "-q"], timeout) if docker_bin else None,
        },
    }


def detect_cgroup_mode():
    rc, out = run_cmd(["stat", "-fc", "%T", "/sys/fs/cgroup"], timeout=3)
    if rc == 0 and out.strip():
        return out.strip()
    return None


def main():
    os_name = platform.system().lower()
    timeout = int(os.environ.get("NEX_BENCH_CLI_TIMEOUT", "5"))
    include_host = os.environ.get("NEX_BENCH_INCLUDE_HOSTNAME", "false") == "true"

    payload = {
        "schema_version": "1.0",
        "collector": "collect-host-metrics.sh",
        "collected_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "label": os.environ.get("NEX_BENCH_LABEL", "unspecified"),
        "platform_ok": os_name == "linux",
        "host": {
            "hostname": platform.node() if include_host else "redacted",
            "os": parse_os_pretty(),
            "kernel": platform.release(),
            "arch": platform.machine(),
            "cpu_count": os.cpu_count(),
            "cpu_model": parse_cpu_model(),
            "cgroup_fs": detect_cgroup_mode(),
            "lsm": read_text("/sys/kernel/security/lsm"),
            "uptime_seconds": parse_uptime_seconds(),
            "load_average": parse_loadavg(),
            "memory": parse_meminfo(),
            "root_disk": parse_root_disk(),
        },
        "processes": collect_process_stats(),
        "container_counts": collect_container_counts(timeout),
        "caveats": [
            "Read-only single-point snapshot; not a substitute for >=30 measured runs with 5 warm-ups per benchmarks/protocol.md.",
            "containerd and containerd_shims are reported separately because nexd and dockerd may share or coexist alongside them; avoid double-counting or omitting them.",
            "No raw command lines, environment variables, secrets, or IP addresses are collected.",
        ],
    }

    if os_name != "linux":
        payload["caveats"].append(
            f"Executed on non-Linux OS ({os_name}); /proc fields may be null. Use macos-vz-rss.sh on macOS."
        )

    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
PY
