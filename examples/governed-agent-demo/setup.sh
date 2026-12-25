#!/usr/bin/env bash
set -euo pipefail

# Synthetic local governance demo fixture setup script (P34 / NX08).
# NOT a live Sentinel production database. Zero external dependencies, zero network calls.
# Compatible with bash 3.2+ (macOS default) and Python 3.9+ stdlib.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="${DEMO_STATE_DIR:-${SCRIPT_DIR}/.state}"
QUIET=0

usage() {
  cat <<'EOF'
Usage: ./setup.sh [--state-dir PATH] [--quiet] [--help]

Seeds the synthetic local loan portfolio governance demo fixture into STATE_DIR
(default: examples/governed-agent-demo/.state, or $DEMO_STATE_DIR).
Idempotent: repeated invocations with the same inputs preserve identical state.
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

# Safety checks on STATE_DIR before creating or writing anything.
if [ -z "$STATE_DIR" ] || [ "$STATE_DIR" = "/" ] || [ "$STATE_DIR" = "$SCRIPT_DIR" ]; then
  echo "ERROR: unsafe STATE_DIR: '$STATE_DIR'" >&2
  exit 2
fi
if [ -n "${HOME:-}" ] && [ "$STATE_DIR" = "$HOME" ]; then
  echo "ERROR: refusing to use HOME as STATE_DIR: '$STATE_DIR'" >&2
  exit 2
fi

FIXTURE_FILE="${SCRIPT_DIR}/fixture.json"
POLICIES_FILE="${SCRIPT_DIR}/policies.json"

if [ ! -f "$FIXTURE_FILE" ]; then
  echo "ERROR: missing fixture file: $FIXTURE_FILE" >&2
  exit 1
fi
if [ ! -f "$POLICIES_FILE" ]; then
  echo "ERROR: missing policies file: $POLICIES_FILE" >&2
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required (stdlib only, no third-party packages)" >&2
  exit 1
fi

log "[SYNTHETIC LOCAL FIXTURE] Not a live Sentinel production database. Zero network calls."

python3 - "$FIXTURE_FILE" "$POLICIES_FILE" "$STATE_DIR" "$QUIET" <<'PYEOF'
import hashlib
import json
import os
import sys

fixture_path, policies_path, state_dir, quiet_flag = sys.argv[1:5]
quiet = quiet_flag == "1"

def log(msg):
    if not quiet:
        print(msg)

def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()

def canonical_json_bytes(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

def write_if_changed(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            if fh.read() == data:
                return False
    tmp_path = path + ".tmp"
    with open(tmp_path, "wb") as fh:
        fh.write(data)
    os.replace(tmp_path, path)
    return True

with open(fixture_path, "rb") as fh:
    fixture_raw = fh.read()
with open(policies_path, "rb") as fh:
    policies_raw = fh.read()

fixture = json.loads(fixture_raw.decode("utf-8"))
policies = json.loads(policies_raw.decode("utf-8"))

if fixture.get("synthetic") is not True or fixture.get("live_production_db") is not False:
    raise SystemExit("ERROR: fixture.json must declare synthetic=true and live_production_db=false")
if policies.get("synthetic") is not True or policies.get("live_daemon_enforced") is not False:
    raise SystemExit("ERROR: policies.json must declare synthetic=true and live_daemon_enforced=false")

# Strictly validate integer minor-unit balances before seeding state.
for acct in fixture["accounts"]:
    bal = acct.get("balance_minor_units")
    if type(bal) is not int or bal < 0:
        raise SystemExit(
            f"ERROR: account {acct.get('id')} balance_minor_units must be a non-negative int, got {type(bal).__name__}"
        )

# Validate approved internal dropbox subpath is relative and safe.
approved_subdirs = []
for ep in fixture["endpoints"]:
    if ep.get("approved") is True and ep.get("transport") == "local_dropbox":
        subdir = ep.get("dropbox_subdir")
        if not subdir or os.path.isabs(subdir) or ".." in subdir.split("/"):
            raise SystemExit(f"ERROR: unsafe dropbox_subdir on {ep.get('id')}: {subdir!r}")
        approved_subdirs.append((ep, subdir))

marker_payload = {
    "marker": "nex-governed-agent-demo-state",
    "fixture_id": fixture["fixture_id"],
    "synthetic": True,
    "live_production_db": False,
}

accounts_payload = {
    "fixture_id": fixture["fixture_id"],
    "classification": fixture["classification"],
    "synthetic": True,
    "live_production_db": False,
    "live_financial_records": False,
    "currency": fixture["currency"],
    "accounts": fixture["accounts"],
    "expected_totals": fixture["expected_totals"],
}

roles_payload = {
    "fixture_id": fixture["fixture_id"],
    "synthetic": True,
    "roles": fixture["roles"],
}

endpoints_payload = {
    "fixture_id": fixture["fixture_id"],
    "synthetic": True,
    "endpoints": fixture["endpoints"],
}

audit_event = {
    "seq": 1,
    "event": "fixture_seeded",
    "fixture_id": fixture["fixture_id"],
    "policy_bundle_id": policies["policy_bundle_id"],
    "fixture_sha256": sha256_bytes(fixture_raw),
    "policies_sha256": sha256_bytes(policies_raw),
    "synthetic": True,
    "live_network_calls": False,
}

desired_files = {
    ".nex-demo-state": canonical_json_bytes(marker_payload),
    "data/accounts.json": canonical_json_bytes(accounts_payload),
    "data/roles.json": canonical_json_bytes(roles_payload),
    "data/endpoints.json": canonical_json_bytes(endpoints_payload),
    "data/policies.json": canonical_json_bytes(policies),
    "audit/events.jsonl": (json.dumps(audit_event, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"),
}

for ep, subdir in approved_subdirs:
    ready_payload = {
        "endpoint_id": ep["id"],
        "address": ep["address"],
        "classification": ep["classification"],
        "approved": True,
        "network_enabled": False,
        "synthetic": True,
    }
    desired_files[f"{subdir}/.dropbox_ready"] = canonical_json_bytes(ready_payload)

manifest_files = {}
for rel_path in sorted(desired_files.keys()):
    manifest_files[rel_path] = sha256_bytes(desired_files[rel_path])

manifest_payload = {
    "schema_version": "1.0.0",
    "fixture_id": fixture["fixture_id"],
    "policy_bundle_id": policies["policy_bundle_id"],
    "mode": "synthetic-local-governance-fixture",
    "synthetic": True,
    "live_production_db": False,
    "live_financial_records": False,
    "live_network_calls": False,
    "fixture_sha256": sha256_bytes(fixture_raw),
    "policies_sha256": sha256_bytes(policies_raw),
    "files": manifest_files,
}
desired_files["manifest.json"] = canonical_json_bytes(manifest_payload)

os.makedirs(state_dir, exist_ok=True)
changed = 0
for rel_path in sorted(desired_files.keys()):
    abs_path = os.path.join(state_dir, rel_path)
    if write_if_changed(abs_path, desired_files[rel_path]):
        changed += 1

# Guard against stray files not in the manifest (for strict determinism).
expected_rel_set = set(desired_files.keys())
actual_rel_set = set()
for root, _dirs, files in os.walk(state_dir):
    for name in files:
        full = os.path.join(root, name)
        rel = os.path.relpath(full, state_dir).replace(os.sep, "/")
        actual_rel_set.add(rel)

extras = sorted(actual_rel_set - expected_rel_set)
if extras:
    raise SystemExit(f"ERROR: unexpected leftover files in state dir before reset: {extras}")

if changed == 0:
    log(f"[IDEMPOTENT] State already initialized with matching digests at {state_dir} ({len(desired_files)} files).")
else:
    log(f"[SEEDED] Initialized synthetic demo state at {state_dir} ({changed} written, {len(desired_files)} total files).")
PYEOF
