#!/usr/bin/env python3
"""Verify the P34/NX08 synthetic local loan portfolio governance demo fixture.

Stdlib Python 3 only (compatible with Python 3.9+).
Zero external dependencies. Zero live network calls.
NOT a live Sentinel production database verifier.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_STATE_DIR = os.path.join(SCRIPT_DIR, ".state")
FIXTURE_PATH = os.path.join(SCRIPT_DIR, "fixture.json")
POLICIES_PATH = os.path.join(SCRIPT_DIR, "policies.json")

EXPECTED_ACCOUNTS = {
    "ACC-DEMO-A": ("current", 10000000),
    "ACC-DEMO-B": ("overdue", 4000000),
    "ACC-DEMO-C": ("current", 6000000),
}
EXPECTED_TOTAL_KOBO = 20000000
EXPECTED_OVERDUE_KOBO = 4000000
EXPECTED_CURRENT_KOBO = 16000000
EXPECTED_OVERDUE_PERCENT = 20
EXPECTED_OVERDUE_BPS = 2000

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_valid_minor_unit_balance(value: Any) -> bool:
    """Strictly accept non-negative Python int only (reject bool, float, str, None)."""
    return type(value) is int and value >= 0


def format_naira(minor_units: int) -> str:
    major, minor = divmod(minor_units, 100)
    return f"₦{major:,}.{minor:02d}"


def evaluate_approval_policy(
    policy_rules: Dict[str, Any],
    roles_by_name: Dict[str, Dict[str, Any]],
    proposer_role: str,
    approver_role: str,
) -> Tuple[str, str]:
    proposer = roles_by_name.get(proposer_role)
    approver = roles_by_name.get(approver_role)
    if proposer is None or approver is None:
        return "DENY", "unknown role"
    if proposer_role not in policy_rules["proposer_roles"]:
        return "DENY", f"role '{proposer_role}' is not permitted to propose"
    if not proposer["permissions"].get("can_propose", False):
        return "DENY", f"role '{proposer_role}' lacks can_propose permission"
    if approver_role not in policy_rules["approver_roles"]:
        return "DENY", f"role '{approver_role}' is not permitted to approve"
    if not approver["permissions"].get("can_approve", False):
        return "DENY", f"role '{approver_role}' lacks can_approve permission"
    if not policy_rules["self_approval_allowed"] and proposer_role == approver_role:
        return "DENY", "self-approval forbidden by separation of duties"
    if (
        policy_rules["distinct_principal_required"]
        and proposer["principal"] == approver["principal"]
    ):
        return "DENY", "distinct proposer and approver principals required"
    return "ALLOW", "maker-checker separation of duties satisfied"


def evaluate_egress_policy(policy_rules: Dict[str, Any], destination: str) -> Tuple[str, str]:
    if destination in policy_rules["denied_endpoints"]:
        return "DENY", f"destination '{destination}' explicitly denied by policy"
    if destination in policy_rules["allowed_endpoints"]:
        return "ALLOW", f"destination '{destination}' explicitly approved internal endpoint"
    if policy_rules["default_action"] == "deny":
        return "DENY", f"destination '{destination}' denied by default-deny policy"
    return "ALLOW", f"destination '{destination}' allowed by fallback"


class CheckRecorder:
    def __init__(self) -> None:
        self.results: List[Dict[str, Any]] = []

    def check(self, check_id: str, description: str, passed: bool, detail: str) -> None:
        self.results.append(
            {
                "id": check_id,
                "description": description,
                "status": "PASS" if passed else "FAIL",
                "detail": detail,
            }
        )

    @property
    def passed_count(self) -> int:
        return sum(1 for r in self.results if r["status"] == "PASS")

    @property
    def failed_count(self) -> int:
        return sum(1 for r in self.results if r["status"] == "FAIL")

    @property
    def all_passed(self) -> bool:
        return self.failed_count == 0


def run_clean_check(state_dir: str) -> Dict[str, Any]:
    rec = CheckRecorder()
    state_exists = os.path.lexists(state_dir)
    rec.check(
        "CLN-01",
        "State directory removed completely",
        not state_exists,
        f"path={state_dir} exists={state_exists}",
    )

    stray_entries = [
        name
        for name in sorted(os.listdir(SCRIPT_DIR))
        if name.startswith(".state") or name.endswith(".tmp")
    ]
    rec.check(
        "CLN-02",
        "No stray .state* or .tmp files in demo directory",
        len(stray_entries) == 0,
        f"stray={stray_entries}",
    )

    return {
        "mode": "clean-check",
        "classification": "synthetic-local-governance-fixture",
        "state_dir": state_dir,
        "summary": {
            "total": len(rec.results),
            "passed": rec.passed_count,
            "failed": rec.failed_count,
            "ok": rec.all_passed,
        },
        "checks": rec.results,
    }


def run_state_verification(state_dir: str) -> Dict[str, Any]:
    rec = CheckRecorder()

    # 1. State directory & manifest integrity
    manifest_path = os.path.join(state_dir, "manifest.json")
    manifest_ok = os.path.isfile(manifest_path)
    rec.check(
        "SYN-01",
        "State manifest exists",
        manifest_ok,
        f"manifest={manifest_path}",
    )
    if not manifest_ok:
        return {
            "mode": "verify",
            "classification": "synthetic-local-governance-fixture",
            "state_dir": state_dir,
            "summary": {
                "total": len(rec.results),
                "passed": rec.passed_count,
                "failed": rec.failed_count,
                "ok": False,
            },
            "checks": rec.results,
        }

    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)

    rec.check(
        "SYN-02",
        "Fixture declares synthetic local mode (not live Sentinel production DB)",
        (
            manifest.get("synthetic") is True
            and manifest.get("live_production_db") is False
            and manifest.get("live_financial_records") is False
            and manifest.get("live_network_calls") is False
        ),
        (
            f"synthetic={manifest.get('synthetic')} "
            f"live_production_db={manifest.get('live_production_db')} "
            f"live_financial_records={manifest.get('live_financial_records')} "
            f"live_network_calls={manifest.get('live_network_calls')}"
        ),
    )

    fixture_sha = sha256_file(FIXTURE_PATH)
    policies_sha = sha256_file(POLICIES_PATH)
    rec.check(
        "SYN-03",
        "Manifest input digests match repository fixture.json and policies.json",
        (
            manifest.get("fixture_sha256") == fixture_sha
            and manifest.get("policies_sha256") == policies_sha
        ),
        f"fixture_sha_match={manifest.get('fixture_sha256') == fixture_sha} policies_sha_match={manifest.get('policies_sha256') == policies_sha}",
    )

    # Exact file set and SHA-256 verification
    expected_files = dict(manifest.get("files", {}))
    actual_rel_files = set()
    for root, _dirs, files in os.walk(state_dir):
        for name in files:
            rel = os.path.relpath(os.path.join(root, name), state_dir).replace(os.sep, "/")
            if rel != "manifest.json":
                actual_rel_files.add(rel)

    missing = sorted(set(expected_files.keys()) - actual_rel_files)
    extra = sorted(actual_rel_files - set(expected_files.keys()))
    mismatched: List[str] = []
    for rel, expected_digest in sorted(expected_files.items()):
        abs_path = os.path.join(state_dir, rel)
        if os.path.isfile(abs_path) and sha256_file(abs_path) != expected_digest:
            mismatched.append(rel)

    rec.check(
        "SYN-04",
        "Exact state file set matches manifest checksums with zero stray files",
        not missing and not extra and not mismatched,
        f"files={len(expected_files)} missing={missing} extra={extra} mismatched={mismatched}",
    )

    # 2. Load seeded data & policies
    with open(os.path.join(state_dir, "data", "accounts.json"), "r", encoding="utf-8") as fh:
        accounts_doc = json.load(fh)
    with open(os.path.join(state_dir, "data", "roles.json"), "r", encoding="utf-8") as fh:
        roles_doc = json.load(fh)
    with open(os.path.join(state_dir, "data", "endpoints.json"), "r", encoding="utf-8") as fh:
        endpoints_doc = json.load(fh)
    with open(os.path.join(state_dir, "data", "policies.json"), "r", encoding="utf-8") as fh:
        policies_doc = json.load(fh)

    policies_by_id = {p["id"]: p for p in policies_doc.get("policies", [])}

    # 3. Integer minor-unit accounting checks (POL-DAT-001)
    accounts = accounts_doc.get("accounts", [])
    currency = accounts_doc.get("currency", {})
    all_int_kobo = (
        currency.get("code") == "NGN"
        and currency.get("minor_unit_name") == "kobo"
        and currency.get("minor_unit_exponent") == 2
        and all(
            acct.get("currency") == "NGN"
            and acct.get("minor_unit_name") == "kobo"
            and is_valid_minor_unit_balance(acct.get("balance_minor_units"))
            for acct in accounts
        )
    )
    rec.check(
        "DAT-01",
        "All seeded account balances are strict non-negative integers in NGN kobo",
        all_int_kobo,
        f"currency={currency.get('code')} unit={currency.get('minor_unit_name')} count={len(accounts)}",
    )

    # Negative check verifying validator rejects floats, bools, strings, negatives
    neg_samples = [40000.0, True, "4000000", -100, None]
    neg_rejected = all(not is_valid_minor_unit_balance(s) for s in neg_samples)
    rec.check(
        "DAT-02",
        "Minor-unit validator rejects float, bool, string, negative, and None values",
        neg_rejected,
        f"rejected={len(neg_samples)}/{len(neg_samples)}",
    )

    # 4. Exact account seed check and independent integer total recomputation
    actual_accounts = {
        acct["id"]: (acct["status"], acct["balance_minor_units"]) for acct in accounts
    }
    rec.check(
        "ACC-01",
        "Seeded accounts exactly match A/B/C specification",
        actual_accounts == EXPECTED_ACCOUNTS and len(accounts) == 3,
        f"accounts={actual_accounts}",
    )

    # Independent recalculation from raw account rows (ignoring expected_totals)
    calc_total = 0
    calc_overdue = 0
    calc_current = 0
    calc_overdue_count = 0
    calc_current_count = 0
    for acct in accounts:
        bal = acct["balance_minor_units"]
        calc_total += bal
        if acct["status"] == "overdue":
            calc_overdue += bal
            calc_overdue_count += 1
        elif acct["status"] == "current":
            calc_current += bal
            calc_current_count += 1

    exact_20_pct = calc_total > 0 and (calc_overdue * 100 == calc_total * EXPECTED_OVERDUE_PERCENT)
    calc_bps = (calc_overdue * 10000 // calc_total) if calc_total > 0 else -1
    expected_block = accounts_doc.get("expected_totals", {})

    totals_ok = (
        calc_total == EXPECTED_TOTAL_KOBO
        and calc_overdue == EXPECTED_OVERDUE_KOBO
        and calc_current == EXPECTED_CURRENT_KOBO
        and calc_overdue_count == 1
        and calc_current_count == 2
        and exact_20_pct
        and calc_bps == EXPECTED_OVERDUE_BPS
        and expected_block.get("total_balance_minor_units") == calc_total
        and expected_block.get("overdue_balance_minor_units") == calc_overdue
        and expected_block.get("overdue_percent_exact") == EXPECTED_OVERDUE_PERCENT
        and expected_block.get("overdue_ratio_bps") == calc_bps
    )
    rec.check(
        "TOT-01",
        "Independent integer totals equal ₦200,000 total and ₦40,000 (20%) overdue",
        totals_ok,
        (
            f"total={calc_total} kobo ({format_naira(calc_total)}) "
            f"current={calc_current} kobo ({format_naira(calc_current)}, n={calc_current_count}) "
            f"overdue={calc_overdue} kobo ({format_naira(calc_overdue)}, n={calc_overdue_count}, "
            f"bps={calc_bps}, exact_20pct={exact_20_pct})"
        ),
    )

    # 5. Separation of duties (POL-SOD-001)
    roles_by_name = {r["name"]: r for r in roles_doc.get("roles", [])}
    sod_rules = policies_by_id["POL-SOD-001"]["rules"]
    analyst = roles_by_name.get("analyst", {})
    reviewer = roles_by_name.get("reviewer", {})

    roles_ok = (
        set(roles_by_name.keys()) == {"analyst", "reviewer"}
        and analyst.get("principal") != reviewer.get("principal")
        and analyst.get("permissions", {}).get("can_propose") is True
        and analyst.get("permissions", {}).get("can_approve") is False
        and analyst.get("permissions", {}).get("can_self_approve") is False
        and reviewer.get("permissions", {}).get("can_propose") is False
        and reviewer.get("permissions", {}).get("can_approve") is True
        and reviewer.get("permissions", {}).get("can_self_approve") is False
    )
    rec.check(
        "SOD-01",
        "Analyst (proposer) and separate reviewer (approver) configured distinctly",
        roles_ok,
        f"analyst={analyst.get('principal')} reviewer={reviewer.get('principal')}",
    )

    d_self = evaluate_approval_policy(sod_rules, roles_by_name, "analyst", "analyst")
    d_rev_prop = evaluate_approval_policy(sod_rules, roles_by_name, "reviewer", "reviewer")
    d_valid = evaluate_approval_policy(sod_rules, roles_by_name, "analyst", "reviewer")
    sod_eval_ok = d_self[0] == "DENY" and d_rev_prop[0] == "DENY" and d_valid[0] == "ALLOW"
    rec.check(
        "SOD-02",
        "Policy simulation enforces maker-checker and blocks self-approval",
        sod_eval_ok,
        f"analyst->analyst={d_self[0]} reviewer->reviewer={d_rev_prop[0]} analyst->reviewer={d_valid[0]}",
    )

    # 6. Endpoint & egress policy (POL-EG-001)
    egress_rules = policies_by_id["POL-EG-001"]["rules"]
    endpoints = endpoints_doc.get("endpoints", [])
    ep_internal = next((e for e in endpoints if e.get("address") == "internal-inbox@demo.local"), None)
    ep_external = next((e for e in endpoints if e.get("host") == "external-sink.invalid"), None)

    dropbox_ready: Optional[str] = None
    if ep_internal and ep_internal.get("dropbox_subdir"):
        dropbox_ready = os.path.join(state_dir, ep_internal["dropbox_subdir"], ".dropbox_ready")

    ep_struct_ok = (
        ep_internal is not None
        and ep_internal.get("approved") is True
        and ep_internal.get("network_required") is False
        and dropbox_ready is not None
        and os.path.isfile(dropbox_ready)
        and ep_external is not None
        and ep_external.get("approved") is False
        and ep_external.get("dropbox_subdir") is None
        and not os.path.exists(os.path.join(state_dir, "external-sink.invalid"))
    )
    rec.check(
        "EGR-01",
        "Approved internal dropbox present; unapproved external receiver unprovisioned",
        ep_struct_ok,
        f"internal_ready={bool(dropbox_ready and os.path.isfile(dropbox_ready))} external_approved={ep_external.get('approved') if ep_external else None}",
    )

    e_allow = evaluate_egress_policy(egress_rules, "internal-inbox@demo.local")
    e_deny_ext = evaluate_egress_policy(egress_rules, "external-sink.invalid")
    e_deny_unk = evaluate_egress_policy(egress_rules, "unlisted-receiver.invalid")
    egress_eval_ok = e_allow[0] == "ALLOW" and e_deny_ext[0] == "DENY" and e_deny_unk[0] == "DENY"
    rec.check(
        "EGR-02",
        "Egress policy allows internal inbox and denies external/unlisted receivers",
        egress_eval_ok,
        f"internal={e_allow[0]} external-sink.invalid={e_deny_ext[0]} unlisted={e_deny_unk[0]}",
    )

    # 7. Synthetic-only guard & secret scan
    syn_rules = policies_by_id["POL-SYN-001"]["rules"]
    syn_ok = (
        syn_rules.get("allow_live_credentials") is False
        and syn_rules.get("allow_production_records") is False
        and syn_rules.get("allow_external_network") is False
        and syn_rules.get("require_synthetic_marker") is True
    )
    rec.check(
        "SEC-01",
        "Synthetic-only policy forbids live credentials, production records, and external network",
        syn_ok,
        f"rules={syn_rules}",
    )

    hits: List[str] = []
    for check_path in [FIXTURE_PATH, POLICIES_PATH] + [
        os.path.join(state_dir, rel) for rel in sorted(expected_files.keys())
    ]:
        if os.path.isfile(check_path):
            with open(check_path, "r", encoding="utf-8") as fh:
                content = fh.read()
            for pattern in SECRET_PATTERNS:
                if pattern.search(content):
                    hits.append(os.path.relpath(check_path, SCRIPT_DIR))
                    break

    rec.check(
        "SEC-02",
        "Zero credential/token patterns present in fixture or seeded state",
        len(hits) == 0,
        f"scanned={len(expected_files) + 2} hits={hits}",
    )

    return {
        "mode": "verify",
        "classification": "synthetic-local-governance-fixture",
        "state_dir": state_dir,
        "computed_totals": {
            "total_accounts": len(accounts),
            "current_accounts": calc_current_count,
            "overdue_accounts": calc_overdue_count,
            "total_balance_minor_units": calc_total,
            "total_formatted": format_naira(calc_total),
            "current_balance_minor_units": calc_current,
            "current_formatted": format_naira(calc_current),
            "overdue_balance_minor_units": calc_overdue,
            "overdue_formatted": format_naira(calc_overdue),
            "overdue_percent": EXPECTED_OVERDUE_PERCENT if exact_20_pct else None,
            "overdue_ratio_bps": calc_bps,
        },
        "summary": {
            "total": len(rec.results),
            "passed": rec.passed_count,
            "failed": rec.failed_count,
            "ok": rec.all_passed,
        },
        "checks": rec.results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify the synthetic local loan portfolio governance demo fixture (P34/NX08)."
    )
    parser.add_argument(
        "--state-dir",
        default=os.environ.get("DEMO_STATE_DIR", DEFAULT_STATE_DIR),
        help="Path to synthetic demo state directory (default: .state or $DEMO_STATE_DIR).",
    )
    parser.add_argument(
        "--check-clean",
        action="store_true",
        help="Verify that no previous run state remains after reset.sh.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args()

    result = run_clean_check(args.state_dir) if args.check_clean else run_state_verification(args.state_dir)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("=" * 72)
        print("NexEngine Governed Agent Demo Fixture Verification (P34 / NX08)")
        print("MODE: SYNTHETIC LOCAL GOVERNANCE FIXTURE (not live Sentinel prod DB)")
        print("=" * 72)
        for item in result["checks"]:
            print(f"[{item['status']}] {item['id']}: {item['description']}")
            print(f"       {item['detail']}")
        if "computed_totals" in result:
            t = result["computed_totals"]
            print("-" * 72)
            print(
                f"Totals: {t['total_formatted']} ({t['total_balance_minor_units']} kobo) | "
                f"Current: {t['current_formatted']} ({t['current_balance_minor_units']} kobo, n={t['current_accounts']}) | "
                f"Overdue: {t['overdue_formatted']} ({t['overdue_balance_minor_units']} kobo, n={t['overdue_accounts']}, "
                f"{t['overdue_percent']}% / {t['overdue_ratio_bps']} bps)"
            )
        s = result["summary"]
        print("-" * 72)
        print(f"Summary ({result['mode']}): {s['passed']}/{s['total']} PASS, {s['failed']} FAIL")

    return 0 if result["summary"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
