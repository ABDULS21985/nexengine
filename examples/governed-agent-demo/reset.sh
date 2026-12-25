#!/usr/bin/env bash
set -euo pipefail

# Synthetic local governance demo fixture reset script (P34 / NX08).
# Completely removes STATE_DIR after strict safety checks. Idempotent.
# Compatible with bash 3.2+ (macOS default).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_STATE_DIR="${SCRIPT_DIR}/.state"
STATE_DIR="${DEMO_STATE_DIR:-${DEFAULT_STATE_DIR}}"
QUIET=0

usage() {
  cat <<'EOF'
Usage: ./reset.sh [--state-dir PATH] [--quiet] [--help]

Removes the synthetic local demo fixture state directory and verifies that no
previous run state remains. Idempotent when the state directory is absent.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --state-dir)
      if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "ERROR: --state-dir requires a non-empty path" >&2
        exit 2
      fi
      STATE_DIR="$2"
      shift 2
      ;;
    --quiet)
      QUIET=1
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

log() {
  if [ "$QUIET" -eq 0 ]; then
    printf '%s\n' "$1"
  fi
}

# Strict safety guards before any removal.
if [ -z "$STATE_DIR" ] || [ "$STATE_DIR" = "/" ] || [ "$STATE_DIR" = "$SCRIPT_DIR" ]; then
  echo "ERROR: unsafe STATE_DIR: '$STATE_DIR'" >&2
  exit 2
fi
if [ -n "${HOME:-}" ] && [ "$STATE_DIR" = "$HOME" ]; then
  echo "ERROR: refusing to remove HOME: '$STATE_DIR'" >&2
  exit 2
fi

if [ ! -e "$STATE_DIR" ]; then
  log "[CLEAN] No state directory present at ${STATE_DIR}."
  exit 0
fi

# Require either the default .state directory or the fixture state marker file.
if [ "$STATE_DIR" != "$DEFAULT_STATE_DIR" ] && [ ! -f "${STATE_DIR}/.nex-demo-state" ]; then
  echo "ERROR: refusing to remove '${STATE_DIR}' (missing .nex-demo-state marker)" >&2
  exit 2
fi

if [ -f "${STATE_DIR}/.nex-demo-state" ]; then
  if ! grep -q '"marker": "nex-governed-agent-demo-state"' "${STATE_DIR}/.nex-demo-state"; then
    echo "ERROR: refusing to remove '${STATE_DIR}' (invalid .nex-demo-state marker)" >&2
    exit 2
  fi
fi

rm -rf -- "$STATE_DIR"

if [ -e "$STATE_DIR" ]; then
  echo "ERROR: failed to remove state directory: ${STATE_DIR}" >&2
  exit 1
fi

log "[RESET] Removed synthetic demo state at ${STATE_DIR}; zero leftover state remains."
