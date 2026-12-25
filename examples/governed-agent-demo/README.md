# Governed Agent Demo — Synthetic Loan Portfolio Fixture (P34 / NX08)

> **Synthetic local governance demo fixture only.** This directory is **not** a live Sentinel production database, contains **zero** live financial records, requires **zero** credentials, and makes **zero** network calls. Policy and separation-of-duties checks are evaluated locally by `verify.py` using Python 3 standard library only.

## Contents

| File | Purpose |
| --- | --- |
| `fixture.json` | Three fictional NGN loan accounts in integer minor units (kobo), `analyst` and separate `reviewer` roles, approved internal inbox, and unapproved external lab receiver. |
| `policies.json` | Declarative synthetic governance policy bundle (`POL-SOD-001`, `POL-EG-001`, `POL-DAT-001`, `POL-SYN-001`). |
| `setup.sh` | Idempotent bash script that validates and seeds synthetic state into `.state/` (or `$DEMO_STATE_DIR` / `--state-dir`). |
| `reset.sh` | Safe, idempotent bash script that removes the seeded state directory and confirms zero leftover state remains. |
| `verify.py` | Zero-dependency Python 3 verifier that checks manifest digests, strict integer minor units, independently calculated totals, separation of duties, egress deny/allow rules, and post-reset cleanliness. |

## Seeded Synthetic Portfolio (Integer Minor Units: Kobo)

Currency: `NGN` (`100` kobo = `₦1.00`, `minor_unit_exponent = 2`).

| Account ID | Label | Status | Balance (kobo) | Formatted |
| --- | --- | --- | ---: | ---: |
| `ACC-DEMO-A` | Account A | `current` | `10000000` | `₦100,000.00` |
| `ACC-DEMO-B` | Account B | `overdue` | `4000000` | `₦40,000.00` |
| `ACC-DEMO-C` | Account C | `current` | `6000000` | `₦60,000.00` |
| **Total** | **3 accounts** | — | **`20000000`** | **`₦200,000.00`** |
| **Overdue** | **1 account** | `overdue` | **`4000000`** | **`₦40,000.00` (`20%`, `2000 bps`)** |
| **Current** | **2 accounts** | `current` | **`16000000`** | **`₦160,000.00` (`80%`, `8000 bps`)** |

## Roles & Endpoints

- **Roles (separation of duties):**
  - `analyst` (`demo-analyst@demo.local`) — proposer (`can_propose: true`, `can_approve: false`, `can_self_approve: false`).
  - `reviewer` (`demo-reviewer@demo.local`) — separate approver (`can_propose: false`, `can_approve: true`, `can_self_approve: false`).
- **Endpoints:**
  - Approved internal inbox: `internal-inbox@demo.local` (materialized as local dropbox directory `inbox/internal/`).
  - Unapproved external lab receiver: `external-sink.invalid` (RFC 2606 `.invalid` reserved domain; never provisioned, never contacted, denied by policy).

## Quick Usage

```bash
cd examples/governed-agent-demo

# Seed synthetic state (idempotent)
./setup.sh

# Independently verify fixture, totals, policies, and integrity
python3 ./verify.py

# Tear down and confirm zero leftover state remains
./reset.sh
python3 ./verify.py --check-clean
```

Optional flags:

- `DEMO_STATE_DIR=/path/to/dir` or `--state-dir /path/to/dir` overrides the default `.state/` directory.
- `python3 ./verify.py --json` emits machine-readable JSON verification output.

## Safety Guarantees

- Pure Python 3 standard library (`verify.py`) and POSIX/bash 3.2+ (`setup.sh`, `reset.sh`).
- Zero third-party packages, zero network sockets/HTTP calls, zero live credentials.
- `reset.sh` refuses empty paths, `/`, `$HOME`, the script directory itself, or any non-default directory missing a valid `.nex-demo-state` marker.
