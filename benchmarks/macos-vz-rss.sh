#!/usr/bin/env bash
# Read-only macOS RSS collector comparing Nex Desktop (incl. its own Apple VZ
# XPC child process) against Docker Desktop (incl. its own Apple VZ XPC child).
#
# Emits JSON to stdout. Requires no sudo. Inspects no environment variables,
# secrets, tokens, IP addresses, or arbitrary mounted user paths.

set -euo pipefail

LABEL="unspecified"

usage() {
  cat <<'EOF'
Usage: macos-vz-rss.sh [OPTIONS]

Read-only macOS RSS collector comparing Nex Desktop + NexEngine + its attributed
com.apple.Virtualization.VirtualMachine XPC child against Docker Desktop + its
supporting processes and attributed XPC VM child.

Options:
  --label <name>   Optional measurement label (e.g., idle-nex, load-docker)
  -h, --help       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --label)
      [[ $# -ge 2 ]] || { echo "error: --label requires a value" >&2; exit 2; }
      LABEL="$2"
      shift 2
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

python3 - <<'PY'
import json
import os
import platform
import subprocess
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


def sysctl_val(key):
    rc, out = run_cmd(["sysctl", "-n", key], timeout=3)
    return out.strip() if rc == 0 and out.strip() else None


def macos_version():
    rc, out = run_cmd(["sw_vers", "-productVersion"], timeout=3)
    return out.strip() if rc == 0 and out.strip() else platform.mac_ver()[0]


def attribute_vz_child(pid):
    """Attribute a com.apple.Virtualization.VirtualMachine XPC child strictly
    via read-only lsof open disk/image paths without emitting user paths."""
    rc, out = run_cmd(["lsof", "-nP", "-p", str(pid)], timeout=5)
    if rc != 0 or not out:
        return "unattributed", "lsof_unavailable_or_empty"
    if "/.nex/vm/" in out or "/.nex/vm" in out:
        return "nex", ".nex/vm"
    if "com.docker.docker" in out or "Docker.raw" in out or "/docker-desktop/" in out:
        return "docker", "com.docker.docker"
    return "unattributed", "no_known_vm_marker"


def classify_process(args_str):
    # Match concrete application bundle / helper binary prefixes only; never match
    # unrelated go test binaries (e.g., nexd.test) or grep commands.
    if "/Applications/Nex Desktop.app/Contents/MacOS/NexDesktop" in args_str:
        return "nex", "ui_app"
    if "/Applications/Nex Desktop.app/Contents/Helpers/NexEngine" in args_str:
        return "nex", "engine_daemon"
    if "/Applications/Nex Desktop.app/Contents/Helpers/" in args_str:
        return "nex", "helper"
    if "com.apple.Virtualization.VirtualMachine" in args_str:
        return "vz_xpc", "vz_xpc_vm"
    if "/Applications/Docker.app/Contents/MacOS/com.docker.backend" in args_str:
        return "docker", "backend"
    if "/Applications/Docker.app/Contents/MacOS/Docker Desktop.app/" in args_str:
        return "docker", "ui_and_helpers"
    if "/Applications/Docker.app/Contents/MacOS/com.docker.build" in args_str:
        return "docker", "build_helper"
    if "/Library/PrivilegedHelperTools/com.docker.vmnetd" in args_str:
        return "docker", "vmnetd"
    if "/Applications/Docker.app/Contents/Resources/cli-plugins/docker-agent" in args_str:
        return "docker", "docker_agent"
    return None, None


def main():
    os_name = platform.system().lower()
    mem_bytes_raw = sysctl_val("hw.memsize")
    cpu_count_raw = sysctl_val("hw.ncpu")
    mem_gib = round(int(mem_bytes_raw) / (1024 ** 3), 2) if (mem_bytes_raw and mem_bytes_raw.isdigit()) else None
    cpu_count = int(cpu_count_raw) if (cpu_count_raw and cpu_count_raw.isdigit()) else os.cpu_count()

    stacks = {
        "nex": {
            "total_rss_kib": 0,
            "total_rss_mib": 0.0,
            "total_cpu_pct": 0.0,
            "process_count": 0,
            "components": [],
        },
        "docker": {
            "total_rss_kib": 0,
            "total_rss_mib": 0.0,
            "total_cpu_pct": 0.0,
            "process_count": 0,
            "components": [],
        },
    }
    unattributed_vz = []

    if os_name == "darwin":
        rc, out = run_cmd(["ps", "-eo", "pid=,rss=,pcpu=,args="], timeout=5)
        if rc == 0:
            for line in out.splitlines():
                parts = line.split(None, 3)
                if len(parts) < 4:
                    continue
                pid_s, rss_s, cpu_s, args_str = parts
                try:
                    pid = int(pid_s)
                    rss_kib = int(rss_s)
                    cpu_pct = float(cpu_s)
                except ValueError:
                    continue

                stack, role = classify_process(args_str)
                if not stack:
                    continue

                entry = {
                    "pid": pid,
                    "role": role,
                    "rss_kib": rss_kib,
                    "rss_mib": round(rss_kib / 1024.0, 2),
                    "cpu_pct": round(cpu_pct, 2),
                }

                if stack == "vz_xpc":
                    owner, marker = attribute_vz_child(pid)
                    entry["attributed_via"] = marker
                    if owner in stacks:
                        stack = owner
                    else:
                        unattributed_vz.append(entry)
                        continue

                stacks[stack]["process_count"] += 1
                stacks[stack]["total_rss_kib"] += rss_kib
                stacks[stack]["total_cpu_pct"] = round(stacks[stack]["total_cpu_pct"] + cpu_pct, 2)
                stacks[stack]["components"].append(entry)

    for info in stacks.values():
        info["total_rss_mib"] = round(info["total_rss_kib"] / 1024.0, 2)

    payload = {
        "schema_version": "1.0",
        "collector": "macos-vz-rss.sh",
        "collected_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "label": os.environ.get("NEX_BENCH_LABEL", "unspecified"),
        "platform_ok": os_name == "darwin",
        "host": {
            "os": "macOS" if os_name == "darwin" else platform.system(),
            "os_version": macos_version() if os_name == "darwin" else platform.release(),
            "arch": platform.machine(),
            "cpu_count": cpu_count,
            "memory_total_gib": mem_gib,
            "hv_support": sysctl_val("kern.hv_support"),
            "load_average": sysctl_val("vm.loadavg"),
        },
        "stacks": stacks,
        "unattributed_vz_processes": unattributed_vz,
        "caveats": [
            "Read-only single-point RSS snapshot; not a substitute for >=30 measured runs with 5 warm-ups per benchmarks/protocol.md.",
            "Apple Virtualization.framework XPC processes run under ppid=1; attribution uses read-only lsof markers without emitting user paths.",
            "Run only one desktop runtime at a time with matched guest vCPU/RAM limits for apples-to-apples comparisons.",
            "RSS reflects host resident pages including guest memory backing; idle guest page cache grows over time until pressure.",
        ],
    }

    if os_name != "darwin":
        payload["caveats"].append(
            f"Executed on non-macOS host ({os_name}); use collect-host-metrics.sh on Linux."
        )

    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
PY
