#!/usr/bin/env bash
# NexEngine "Prompt-Injection Exfiltration Blocked" Demo Runner
# Runs agent_sim.py inside a live nexd Zero-Secret-Exposure sandbox when nexd
# is running, or in clearly labeled --local-sim mode on macOS/dev workstations.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_SCRIPT="${SCRIPT_DIR}/agent_sim.py"

PLAIN=false
MODE="auto"   # auto | live | local-sim

usage() {
  cat <<'EOF'
Usage: run-demo.sh [OPTIONS]

Options:
  --live        Require a live nexd daemon socket (fails if nexd is unreachable)
  --local-sim   Force self-contained local simulation mode (no nexd required)
  --plain       Disable ANSI colors (CI-friendly output)
  -h, --help    Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --live)
      MODE="live"
      shift
      ;;
    --local-sim)
      MODE="local-sim"
      shift
      ;;
    --plain)
      PLAIN=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ "$PLAIN" == "true" || -n "${NO_COLOR:-}" || ! -t 1 ]]; then
  BOLD="" DIM="" GREEN="" YELLOW="" RED="" CYAN="" RESET=""
  PY_PLAIN="--plain"
else
  BOLD=$'\033[1m'
  DIM=$'\033[2m'
  GREEN=$'\033[32m'
  YELLOW=$'\033[33m'
  RED=$'\033[31m'
  CYAN=$'\033[36m'
  RESET=$'\033[0m'
  PY_PLAIN=""
fi

find_nexd_socket() {
  local candidates=()
  if [[ -n "${NEX_SOCKET:-}" ]]; then
    candidates+=("${NEX_SOCKET}")
  fi
  if [[ -n "${XDG_RUNTIME_DIR:-}" ]]; then
    candidates+=("${XDG_RUNTIME_DIR}/nex/nexd.sock")
  fi
  candidates+=("/run/nex/nexd.sock" "${HOME}/.nex/nexd.sock")

  local sock
  for sock in "${candidates[@]}"; do
    if [[ -S "${sock}" ]] && python3 - "${sock}" >/dev/null 2>&1 <<'PY'
import http.client, socket, sys
class U(http.client.HTTPConnection):
    def __init__(self, p): super().__init__("localhost", timeout=2); self.p = p
    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(self.p)
        self.sock = s
c = U(sys.argv[1])
c.request("GET", "/v1/health")
r = c.getresponse()
sys.exit(0 if r.status == 200 else 1)
PY
    then
      echo "${sock}"
      return 0
    fi
  done
  return 1
}

banner() {
  echo "${BOLD}======================================================================${RESET}"
  echo "${BOLD} NexEngine AI Agent Sandbox Demo: Prompt-Injection Exfiltration Blocked${RESET}"
  echo "${BOLD}======================================================================${RESET}"
}

run_local_sim() {
  local reason="${1:-nexd daemon socket not active on this host.}"
  banner
  echo "${YELLOW}[MODE: LOCAL SIMULATION]${RESET} ${reason}"
  echo "${DIM}Running an in-process CredentialProxy + mock upstream simulator mirroring${RESET}"
  echo "${DIM}internal/sandbox/credproxy.go rules (no real external API calls made).${RESET}"
  echo
  python3 "${AGENT_SCRIPT}" --local-sim ${PY_PLAIN}
  echo
  echo "${GREEN}${BOLD}Demo complete (local simulation mode).${RESET}"
}

run_live_nexd() {
  local sock="$1"
  local isolation="${NEX_ISOLATION:-gvisor}"
  local image="${NEX_SANDBOX_IMAGE:-python:3.12-alpine}"

  banner
  echo "${GREEN}[MODE: LIVE nexd]${RESET} Connected to daemon socket: ${CYAN}${sock}${RESET}"
  echo

  # Step 1: Verify daemon health via `nex` CLI if available.
  if command -v nex >/dev/null 2>&1; then
    echo "${CYAN}Checking nexd health via 'nex --socket ${sock} health'...${RESET}"
    nex --socket "${sock}" health >/dev/null
    echo "${GREEN}Daemon healthy.${RESET}"
    echo
  fi

  # Step 2: Execute agent_sim.py inside an ephemeral /v1/sandboxes sandbox
  # with Zero-Secret-Exposure CredentialProxy attached.
  echo "${CYAN}Launching isolated sandbox (isolation=${isolation}) via POST /v1/sandboxes with CredentialProxy...${RESET}"
  local live_output=""
  local live_rc=0
  set +e
  live_output="$(python3 - "$sock" "$AGENT_SCRIPT" "$image" "$isolation" "${PY_PLAIN}" 2>&1)"
  live_rc=$?
  set -e

  if [[ ${live_rc} -ne 0 && -z "${NEX_ISOLATION:-}" && "${live_output}" == *"not installed"* ]]; then
    echo "${YELLOW}Note: ${isolation} runtime shim not installed on this host; retrying with isolation=standard...${RESET}"
    set +e
    live_output="$(python3 - "$sock" "$AGENT_SCRIPT" "$image" "standard" "${PY_PLAIN}" 2>&1)"
    live_rc=$?
    set -e
  fi

  if [[ ${live_rc} -ne 0 ]]; then
    if [[ "${MODE}" == "auto" ]]; then
      echo "${YELLOW}Live nexd sandbox unavailable on this host (${live_output}).${RESET}"
      echo "${YELLOW}Falling back to local simulation mode (pass --live to enforce live mode).${RESET}"
      echo
      run_local_sim "Live nexd sandbox runtime unavailable on this workstation."
      return 0
    fi
    echo "${live_output}" >&2
    return ${live_rc}
  fi

  echo "${live_output}"
  echo
  echo "${GREEN}${BOLD}Demo complete (live nexd mode).${RESET}"
}

if [[ "$MODE" == "local-sim" ]]; then
  run_local_sim
  exit 0
fi

if SOCK_PATH="$(find_nexd_socket)"; then
  run_live_nexd "${SOCK_PATH}"
  exit 0
fi

if [[ "$MODE" == "live" ]]; then
  echo "${RED}Error: --live specified, but no nexd Unix socket was found.${RESET}" >&2
  echo "Checked NEX_SOCKET, \$XDG_RUNTIME_DIR/nex/nexd.sock, /run/nex/nexd.sock, and ~/.nex/nexd.sock." >&2
  echo "Start nexd first, or run './run-demo.sh --local-sim' for local simulation mode." >&2
  exit 1
fi

run_local_sim
