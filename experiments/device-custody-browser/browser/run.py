"""Exercise browser device-share storage and compromise responses in headless Chromium."""

import argparse
import base64
import hashlib
import json
import os
import platform
import shutil
from importlib.metadata import version
from pathlib import Path
from typing import Any

from playwright.sync_api import (
    ConsoleMessage,
    Error,
    Route,
    WebSocketRoute,
    sync_playwright,
)

ORIGIN = "http://localhost:8124/"
HARNESS = Path(__file__).with_name("harness.js")
PACKAGE_TYPES = {"custody.js": "text/javascript", "custody_bg.wasm": "application/wasm"}
ALLOWED_TRACE_FIELDS = frozenset({"seq", "case_id", "event", "generation", "session_id", "verdict"})
SESSION_SCOPED_EVENTS = frozenset(
    {
        "SIGN_RELEASED",
        "STALE_SHARE_REJECTED",
        "INTERRUPTED_REFRESH_PRESERVED_GEN2",
        "REVOKED_BEFORE_CUTOFF",
        "POST_CUTOFF_COMPLETION_AND_SUBSEQUENT_REJECT",
        "CROSS_SESSION_REPLAY_REJECTED",
        "REENROLLED_GEN3",
        "MALICIOUS_WEB_REJECTED_BY_HONEST_SERVICE",
        "COMPROMISED_SERVICE_ALONE_BLOCKED",
        "COMBINED_WEB_AND_SERVICE_RESIDUAL_R22",
    }
)

EXPECTED_TRACE_SPEC: tuple[tuple[str, str, int, str], ...] = (
    ("ENROLL_STORAGE", "DKG_ENROLL", 1, "passed"),
    ("RELOAD_SIGN", "SIGN_RELEASED", 1, "passed"),
    ("LOCK_LOGOUT", "LOCK_ENFORCED", 1, "passed"),
    ("LOCK_LOGOUT", "TAMPER_AND_REPLACEMENT_PASSKEY_REJECTED", 1, "passed"),
    ("LOCK_LOGOUT", "LOGOUT_WIPED", 1, "passed"),
    ("COMPROMISE_ROTATE", "REVOKE_DEVICE", 1, "passed"),
    ("COMPROMISE_ROTATE", "BUMP_GENERATION", 2, "passed"),
    ("COMPROMISE_ROTATE", "STALE_SHARE_REJECTED", 2, "passed"),
    ("COMPROMISE_ROTATE", "INTERRUPTED_REFRESH_PRESERVED_GEN2", 2, "passed"),
    ("CUTOFF_RACE", "REVOKED_BEFORE_CUTOFF", 2, "passed"),
    ("CUTOFF_RACE", "POST_CUTOFF_COMPLETION_AND_SUBSEQUENT_REJECT", 2, "passed"),
    ("CUTOFF_RACE", "CROSS_SESSION_REPLAY_REJECTED", 2, "passed"),
    ("RECOVERY_REENROLL", "DISPUTE_POLICY_ENFORCED", 2, "passed"),
    ("RECOVERY_REENROLL", "REENROLLED_GEN3", 3, "passed"),
    ("RECOVERY_REENROLL", "RESTORE_BUMP_GEN", 4, "passed"),
    ("RECOVERY_REENROLL", "RESTORE_BUMP_GEN", 5, "passed"),
    ("ADVERSARIAL", "MALICIOUS_WEB_REJECTED_BY_HONEST_SERVICE", 5, "passed"),
    ("ADVERSARIAL", "COMPROMISED_SERVICE_ALONE_BLOCKED", 5, "passed"),
    ("ADVERSARIAL", "COMBINED_WEB_AND_SERVICE_RESIDUAL_R22", 5, "expected_residual"),
    ("SECRET_AUDIT", "ZERO_LEAK_CHECK", 5, "passed"),
)


def validate_trace(trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate allowlisted fields, session IDs, monotonic seq/generation, and state transitions."""
    errors: list[str] = []
    if len(trace) != len(EXPECTED_TRACE_SPEC):
        errors.append(f"expected {len(EXPECTED_TRACE_SPEC)} trace events, got {len(trace)}")

    prev_seq = 0
    prev_gen = 0
    enrolled = False
    revoked = False
    dispute_enforced = False
    seen_sessions: set[str] = set()

    for idx, entry in enumerate(trace):
        extra = set(entry.keys()) - ALLOWED_TRACE_FIELDS
        missing = ALLOWED_TRACE_FIELDS - set(entry.keys())
        if extra or missing:
            errors.append(f"event {idx} schema mismatch: extra={sorted(extra)} missing={sorted(missing)}")
            continue
        seq = entry["seq"]
        gen = entry["generation"]
        event = entry["event"]
        session_id = entry["session_id"]

        if not isinstance(seq, int) or isinstance(seq, bool) or seq != prev_seq + 1:
            errors.append(f"event {idx} non-monotonic seq {seq} after {prev_seq}")
        else:
            prev_seq = seq
        if not isinstance(gen, int) or isinstance(gen, bool) or gen < prev_gen:
            errors.append(f"event {idx} generation rollback {gen} < {prev_gen}")
        else:
            prev_gen = gen

        if event in SESSION_SCOPED_EVENTS:
            if not isinstance(session_id, str) or not session_id.strip():
                errors.append(f"event {idx} ({event}) missing required session_id")
            elif session_id in seen_sessions:
                errors.append(f"event {idx} ({event}) duplicate session_id {session_id!r}")
            else:
                seen_sessions.add(session_id)
        elif session_id is not None and not isinstance(session_id, str):
            errors.append(f"event {idx} ({event}) invalid session_id type")

        # Replay custody state transitions
        if event == "DKG_ENROLL":
            if enrolled or gen != 1:
                errors.append(f"event {idx} invalid DKG_ENROLL transition")
            enrolled = True
            revoked = False
        elif event == "SIGN_RELEASED":
            if not enrolled or revoked:
                errors.append(f"event {idx} SIGN_RELEASED while not enrolled or revoked")
        elif event == "REVOKE_DEVICE":
            if not enrolled or revoked:
                errors.append(f"event {idx} invalid REVOKE_DEVICE transition")
            revoked = True
        elif event == "BUMP_GENERATION":
            if not enrolled or not revoked:
                errors.append(f"event {idx} BUMP_GENERATION without prior revocation")
            revoked = False
        elif event == "POST_CUTOFF_COMPLETION_AND_SUBSEQUENT_REJECT":
            if not enrolled:
                errors.append(f"event {idx} cutoff event before enrollment")
            revoked = True
        elif event == "DISPUTE_POLICY_ENFORCED":
            if not enrolled or not revoked:
                errors.append(f"event {idx} DISPUTE_POLICY_ENFORCED without revoked device")
            dispute_enforced = True
        elif event == "REENROLLED_GEN3":
            if not dispute_enforced or not revoked:
                errors.append(f"event {idx} REENROLLED_GEN3 without dispute policy enforcement")
            revoked = False
        elif event == "RESTORE_BUMP_GEN" and (not enrolled or revoked):
            errors.append(f"event {idx} RESTORE_BUMP_GEN while not active")

        if idx < len(EXPECTED_TRACE_SPEC):
            exp_case, exp_event, exp_gen, exp_verdict = EXPECTED_TRACE_SPEC[idx]
            actual = (entry["case_id"], entry["event"], entry["generation"], entry["verdict"])
            expected = (exp_case, exp_event, exp_gen, exp_verdict)
            if actual != expected:
                errors.append(f"event {idx} mismatch: expected {expected}, got {actual}")

    return {
        "passed": len(errors) == 0,
        "event_count": len(trace),
        "session_count": len(seen_sessions),
        "max_generation": prev_gen,
        "errors": errors,
    }


def contains_secret(text: str, needle: str) -> bool:
    """Search for a hex secret as hex, base64 or base64url at any alignment, or a decimal byte list."""
    if needle.lower() in text.lower():
        return True
    raw = bytes.fromhex(needle)
    if ",".join(map(str, raw)) in "".join(text.split()):
        return True
    normalized = text.replace("-", "+").replace("_", "/")
    for offset in range(3):
        encoded = base64.b64encode(bytes(offset) + raw).decode("ascii")
        if encoded[(offset * 8 + 5) // 6 : (offset + len(raw)) * 8 // 6] in normalized:
            return True
    return False


def check_report_secret_free(report: dict[str, Any], secret_needles: list[str]) -> bool:
    """Confirm no secret appears anywhere in the serialized report."""
    serialized = json.dumps(report, sort_keys=True)
    return not any(contains_secret(serialized, needle) for needle in secret_needles)


def run(package: dict[str, bytes], chrome: str) -> dict[str, Any]:
    harness_source = HARNESS.read_text(encoding="utf8")
    result: dict[str, Any] = {
        "chromium": None,
        "python": platform.python_version(),
        "playwright": version("playwright"),
        "platform": platform.platform(),
        "arch": platform.machine(),
        "package_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in package.items()},
        "harness_sha256": hashlib.sha256(harness_source.encode("utf8")).hexdigest(),
        "unexpected_page_requests": 0,
        "page_errors": 0,
        "console_secret_free": False,
        "phase1": None,
        "cases": None,
        "trace": [],
        "trace_validation": {"passed": False, "errors": ["not run"]},
        "report_secret_free": False,
        "report_secret_needles_checked": 0,
        "passed": False,
    }

    def serve(route: Route) -> None:
        url = route.request.url if route.request.method == "GET" else ""
        if url == ORIGIN:
            route.fulfill(
                content_type="text/html",
                body=(
                    '<title>P3-05 browser custody experiment</title>'
                    '<link rel="icon" href="data:,">'
                    '<div id="status">init</div>'
                ),
            )
        elif url.startswith(ORIGIN) and (name := url.removeprefix(ORIGIN)) in package:
            route.fulfill(body=package[name], content_type=PACKAGE_TYPES[name])
        else:
            result["unexpected_page_requests"] += 1
            route.abort()

    def block_websocket(_socket: WebSocketRoute) -> None:
        # A routed socket never reaches the network. Closing it here would block the runner.
        result["unexpected_page_requests"] += 1

    def count_page_error(_error: Error) -> None:
        result["page_errors"] += 1

    console: list[str] = []

    def collect_console_message(message: ConsoleMessage) -> None:
        console.append(message.text)

    ephemeral_needles: list[str] = []

    try:
        with sync_playwright() as automation:
            browser = automation.chromium.launch(executable_path=chrome)
            try:
                result["chromium"] = browser.version
                context = browser.new_context(service_workers="block")
                context.route("**/*", serve)
                context.route_web_socket("**/*", block_websocket)
                page = context.new_page()
                page.on("pageerror", count_page_error)
                page.on("console", collect_console_message)

                cdp = context.new_cdp_session(page)
                cdp.send("WebAuthn.enable")
                cdp.send(
                    "WebAuthn.addVirtualAuthenticator",
                    {
                        "options": {
                            "protocol": "ctap2",
                            "ctap2Version": "ctap2_1",
                            "transport": "internal",
                            "hasResidentKey": True,
                            "hasUserVerification": True,
                            "isUserVerified": True,
                            "hasPrf": True,
                        }
                    },
                )

                init_wasm = """async () => {
                    const mod = await import('/custody.js');
                    await mod.default();
                    window.__custodyWasm = mod;
                }"""

                page.goto(ORIGIN, timeout=15000)
                page.evaluate(init_wasm)
                phase1_out = page.evaluate(
                    "(async () => {" + harness_source + "\nreturn runCustodyPhase1(); })"
                )
                result["phase1"] = phase1_out["phase1"]
                trace_phase1 = phase1_out["trace"]
                ephemeral_peer = phase1_out["ephemeralPeer"]
                ephemeral_needles = [
                    ephemeral_peer["serviceHex"][74:138],
                    ephemeral_peer["recoveryHex"][74:138],
                    ephemeral_peer["deviceShareFingerprint"],
                ]

                # Reload page in the same context to verify durable IndexedDB persistence
                # of the non-extractable CryptoKey and encrypted device share.
                page.reload(timeout=15000)
                page.evaluate(init_wasm)
                phase2_out = page.evaluate(
                    "async ([peer, startSeq]) => {" + harness_source + "\nreturn runCustodyPhase2(peer, startSeq); }",
                    [ephemeral_peer, len(trace_phase1)],
                )
                result["cases"] = phase2_out["cases"]
                result["trace"] = [*trace_phase1, *phase2_out["trace"]]
                phase2_needles = phase2_out.get("ephemeralNeedles", [])
                ephemeral_needles = list(dict.fromkeys([*ephemeral_needles, *phase2_needles]))
                context.close()
            finally:
                browser.close()
    except Error as err:
        result["browser_error"] = f"Chromium execution failed: {err}"

    result["trace_validation"] = validate_trace(result["trace"])
    result["report_secret_needles_checked"] = len(ephemeral_needles)
    result["report_secret_free"] = bool(ephemeral_needles) and check_report_secret_free(
        result, ephemeral_needles
    )

    result["console_secret_free"] = bool(ephemeral_needles) and not any(
        contains_secret("\n".join(console), needle) for needle in ephemeral_needles
    )

    cases = result["cases"] or {}
    all_cases_passed = bool(cases) and all(
        isinstance(case, dict) and case.get("passed") is True for case in cases.values()
    )
    phase1_passed = isinstance(result["phase1"], dict) and result["phase1"].get("passed") is True
    result["passed"] = (
        phase1_passed
        and all_cases_passed
        and result["trace_validation"]["passed"] is True
        and result["report_secret_free"] is True
        and result["unexpected_page_requests"] == 0
        and result["page_errors"] == 0
        and result["console_secret_free"] is True
        and "browser_error" not in result
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="wasm-bindgen Web output directory")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")
    args = parser.parse_args()

    chrome = os.environ.get("CHROME_BIN") or shutil.which("chromium") or shutil.which("google-chrome")
    if not chrome:
        parser.error("Set CHROME_BIN to the Chrome or Chromium executable")
    try:
        package = {name: (args.package / name).read_bytes() for name in PACKAGE_TYPES}
    except OSError as error:
        parser.error(str(error))

    result = run(package, chrome)
    rendered = json.dumps(result, indent=2, allow_nan=False)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf8")
    print(rendered)
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
