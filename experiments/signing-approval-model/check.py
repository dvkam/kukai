"""Check the bounded signing-approval TLA+ model, witnesses, mutations, assumption breaks, and trace conformance."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.signing_policy.decoder import (
    build_request_from_bytes,
    encode_erc20_approve_calldata,
    encode_evm_eip1559_tx,
    evaluate_decoded_request,
    verify_decoded_approval,
)
from experiments.signing_policy.policy import (
    ActiveContext,
    PolicyConfig,
    SimulationObservation,
    sign_ios_confirmation,
)

HERE = Path(__file__).resolve().parent
JAR_URL = "https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar"
JAR_DIGEST = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"

# Baseline distinct-state count checked by TLC.
BASELINE_DISTINCT_STATES: int = 36705

CASES: list[tuple[str, str | None, tuple[str, str] | None]] = [
    ("baseline", None, None),
    ("ordinary_release_witness", "NoOrdinaryRelease", None),
    ("ios_gated_release_witness", "NoIosGatedRelease", None),
    (
        "skip_payload_binding",
        "OBL7_ApprovalBinding",
        ("    /\\ reqPayload = approved.payload\n", "    /\\ TRUE\n"),
    ),
    (
        "skip_ios_digest_binding",
        "OBL15B_IosConfirmation",
        (
            "iosConfirmed.present /\\ ~iosRevoked /\\ iosConfirmed.digest = approved",
            "iosConfirmed.present /\\ ~iosRevoked",
        ),
    ),
    (
        "allow_replay",
        "OBL4_NoReplayOrConfusion",
        (
            "    /\\ approved.present\n    /\\ releaseCount = 0\n",
            "    /\\ approved.present\n    /\\ releaseCount < 2\n",
        ),
    ),
    (
        "allow_post_revoke_approve",
        "OBL12A_NoPostRevokeApproval",
        (
            "Approve ==\n    /\\ ~released.present\n    /\\ ~webRevoked\n",
            "Approve ==\n    /\\ ~released.present\n    /\\ TRUE\n",
        ),
    ),
    (
        "ignore_web_revocation",
        "OBL1_AuthorizedRelease",
        ("    /\\ ~webRevoked\n    /\\ gen = approved.gen\n", "    /\\ TRUE\n    /\\ gen = approved.gen\n"),
    ),
    (
        "ignore_ios_revocation",
        "OBL5_RevocationCutoff",
        (
            "iosConfirmed.present /\\ ~iosRevoked /\\ iosConfirmed.digest = approved",
            "iosConfirmed.present /\\ TRUE /\\ iosConfirmed.digest = approved",
        ),
    ),
    (
        "ignore_gen_check",
        "OBL1_AuthorizedRelease",
        ("    /\\ ~webRevoked\n    /\\ gen = approved.gen\n", "    /\\ ~webRevoked\n    /\\ TRUE\n"),
    ),
    (
        "allow_gen_rollback",
        "OBL17_GenMonotonic",
        (
            "    /\\ prevGen' = gen\n    /\\ gen' = gen + 1\n",
            "    /\\ prevGen' = MaxGen\n    /\\ gen' = 1\n",
        ),
    ),
    (
        "ignore_epoch_switch",
        "OBL15A_DisplayedDigestBinding",
        ("    /\\ epoch = approved.epoch\n", "    /\\ TRUE\n"),
    ),
    (
        "ignore_expiry",
        "OBL15A_DisplayedDigestBinding",
        ("    /\\ now < approved.expiresAt\n", "    /\\ TRUE\n"),
    ),
    (
        "ignore_stale_sim",
        "OBL15A_DisplayedDigestBinding",
        (
            "    /\\ now < approved.expiresAt\n    /\\ now - reqSimTime <= SimMaxAge\n",
            "    /\\ now < approved.expiresAt\n    /\\ TRUE\n",
        ),
    ),
    (
        "break_A_signer",
        "OBL1_AuthorizedRelease",
        (
            "    \\/ Release\n",
            (
                "    \\/ Release\n"
                "    \\/ (~released.present /\\ releaseCount' = releaseCount + 1\n"
                "        /\\ released' = [present |-> TRUE, chain |-> reqChain, payload |-> reqPayload,\n"
                "                        simBlock |-> reqSimBlock, epoch |-> epoch, gen |-> gen, atTime |-> now,\n"
                "                        webWasRevoked |-> webRevoked, iosWasRevoked |-> iosRevoked,\n"
                "                        iosMatched |-> FALSE, iosGen |-> 0]\n"
                "        /\\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,\n"
                "                       reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,\n"
                "                       approved, iosConfirmed>>)\n"
            ),
        ),
    ),
    (
        "break_A_client",
        "OBL7_ApprovalBinding",
        (
            "    /\\ approved' = Digest(TRUE, reqChain, reqPayload, reqPayload, reqSimBlock,\n",
            "    /\\ approved' = Digest(TRUE, reqChain, reqPayload, 2, reqSimBlock,\n",
        ),
    ),
]

EXPECTED_COUNTEREXAMPLE_SUBSTRINGS: dict[str, tuple[str, ...]] = {
    "ordinary_release_witness": ("present |-> TRUE", "requiresIos = FALSE"),
    "ios_gated_release_witness": ("present |-> TRUE", "requiresIos = TRUE", "iosMatched |-> TRUE"),
    "skip_payload_binding": ("payload |-> 2", "displayPayload |-> 1"),
    "skip_ios_digest_binding": ("iosMatched |-> FALSE", "requiresIos = TRUE"),
    "allow_replay": ("releaseCount = 2",),
    "allow_post_revoke_approve": ("approvedAfterRevoke = TRUE", "webRevoked = TRUE"),
    "ignore_web_revocation": ("webWasRevoked |-> TRUE",),
    "ignore_ios_revocation": ("iosWasRevoked |-> TRUE",),
    "ignore_gen_check": ("gen = 2", "gen |-> 1"),
    "allow_gen_rollback": ("prevGen = 2", "gen = 1"),
    "ignore_epoch_switch": ("epoch = 2", "epoch |-> 1"),
    "ignore_expiry": ("atTime |-> 2", "expiresAt |-> 2"),
    "ignore_stale_sim": ("atTime |-> 3",),
    "break_A_signer": ("present |-> TRUE", "present |-> FALSE"),
    "break_A_client": ("payload |-> 1", "displayPayload |-> 2"),
}


def check_trace(name: str, property_id: str | None, output: str) -> int | None:
    if property_id is None:
        if "Model checking completed. No error has been found." not in output:
            raise ValueError("Baseline TLC run did not complete without errors")
        match = re.search(
            r"(?m)^\d+ states generated, (\d+) distinct states found, 0 states left on queue\.$",
            output,
        )
        if match is None:
            raise ValueError("Baseline TLC output missing distinct-state summary")
        distinct = int(match.group(1))
        if BASELINE_DISTINCT_STATES is not None and distinct != BASELINE_DISTINCT_STATES:
            raise ValueError(
                f"Baseline explored {distinct} distinct states, expected {BASELINE_DISTINCT_STATES}"
            )
        return distinct
    if f"Invariant {property_id} is violated." not in output or "State 2:" not in output:
        raise ValueError(f"{name} lacks the expected {property_id} counterexample")
    final_state = output.rsplit("State ", 1)[-1]
    for expected in EXPECTED_COUNTEREXAMPLE_SUBSTRINGS.get(name, ()):
        if expected not in final_state:
            raise ValueError(f"{name} counterexample final state missing {expected!r}")
    return None


# ---------------------------------------------------------------------------
# Recorded-trace conformance: policy.py + decoder.py -> TLA+ action mapping
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TraceEvent:
    component: str
    clock: int
    session_id: str
    chain_id: str
    account: str
    action: str
    digest_hex: str | None
    epoch: int
    generation: int
    requires_ios: bool
    outcome: str


def _make_sim_pair(
    *,
    chain_id: str,
    account: str,
    payload: bytes,
    block_hash: bytes,
    result_hash: bytes,
    simulated_at: int,
) -> tuple[SimulationObservation, SimulationObservation]:
    payload_hash = hashlib.sha3_256(payload).digest()
    return (
        SimulationObservation(
            provider="primary",
            chain_id=chain_id,
            account=account,
            payload_hash=payload_hash,
            block_hash=block_hash,
            block_number=100,
            result_hash=result_hash,
            status="success",
            simulated_at=simulated_at,
        ),
        SimulationObservation(
            provider="secondary",
            chain_id=chain_id,
            account=account,
            payload_hash=payload_hash,
            block_hash=block_hash,
            block_number=100,
            result_hash=result_hash,
            status="success",
            simulated_at=simulated_at,
        ),
    )


def record_and_validate_traces() -> list[dict[str, Any]]:
    """Run concrete decoder + policy scenarios, map to TLA+ actions, and validate transitions."""
    account = "0x1111111111111111111111111111111111111111"
    recipient = "0x2222222222222222222222222222222222222222"
    spender = "0x3333333333333333333333333333333333333333"
    token = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    session_id = b"\x33" * 32
    ios_key = b"\x77" * 32
    block_hash = b"\xb1" * 32
    result_hash = b"\xc2" * 32

    config = PolicyConfig(
        curated_spenders=frozenset({("1", spender)}),
        enrolled_ios_devices={"ios-1": ios_key},
        web_native_limit_units=1000,
        max_simulation_age_secs=30,
        max_approval_lifetime_secs=120,
    )

    traces: list[dict[str, Any]] = []

    # Scenario 1: Ordinary low-value EVM transfer (Approve -> Release, no iOS required).
    tx_low = encode_evm_eip1559_tx(
        chain_id=1,
        nonce=1,
        max_priority_fee=1,
        max_fee=10,
        gas_limit=21_000,
        to=recipient,
        value=500,
    )
    ctx_low = ActiveContext("evm", "1", account, 1, session_id, 1, 1)
    req_low = build_request_from_bytes(
        chain_family="evm",
        chain_id="1",
        account=account,
        payload_bytes=tx_low,
        simulations=_make_sim_pair(
            chain_id="1",
            account=account,
            payload=tx_low,
            block_hash=block_hash,
            result_hash=result_hash,
            simulated_at=1000,
        ),
    )
    dec_low = evaluate_decoded_request(req_low, ctx_low, config, now=1000, reviewed_at=1000, expires_at=1060)
    if dec_low.verdict != "allow" or dec_low.approval is None or dec_low.requires_ios:
        raise ValueError(f"Scenario 1 Approve failed: {dec_low}")
    ok_low, reason_low = verify_decoded_approval(dec_low.approval, req_low, ctx_low, config, now=1005)
    if not ok_low:
        raise ValueError(f"Scenario 1 Release failed: {reason_low}")
    traces.append(
        {
            "scenario": "ordinary_evm_transfer_release",
            "events": [
                TraceEvent(
                    "web_client", 1000, session_id.hex(), "1", account, "Approve",
                    dec_low.approval.digest.hex(), 1, 1, False, dec_low.verdict,
                ).__dict__,
                TraceEvent(
                    "signer", 1005, session_id.hex(), "1", account, "Release",
                    dec_low.approval.digest.hex(), 1, 1, False, reason_low,
                ).__dict__,
            ],
        }
    )

    # Scenario 2: Bounded ERC-20 approve (Approve -> IosConfirm -> Release, iOS required).
    tx_grant = encode_evm_eip1559_tx(
        chain_id=1,
        nonce=2,
        max_priority_fee=1,
        max_fee=10,
        gas_limit=60_000,
        to=token,
        value=0,
        data=encode_erc20_approve_calldata(spender, 5000),
    )
    req_grant = build_request_from_bytes(
        chain_family="evm",
        chain_id="1",
        account=account,
        payload_bytes=tx_grant,
        simulations=_make_sim_pair(
            chain_id="1",
            account=account,
            payload=tx_grant,
            block_hash=block_hash,
            result_hash=result_hash,
            simulated_at=1000,
        ),
    )
    dec_grant = evaluate_decoded_request(req_grant, ctx_low, config, now=1000, reviewed_at=1000, expires_at=1060)
    if dec_grant.verdict != "allow" or dec_grant.approval is None or not dec_grant.requires_ios:
        raise ValueError(f"Scenario 2 Approve failed: {dec_grant}")
    ok_no_ios, reason_no_ios = verify_decoded_approval(dec_grant.approval, req_grant, ctx_low, config, now=1005)
    if ok_no_ios or reason_no_ios != "ios_confirmation_required":
        raise ValueError(f"Scenario 2 unexpectedly allowed without iOS: {ok_no_ios}, {reason_no_ios}")
    ios_sig = sign_ios_confirmation(
        device_id="ios-1",
        device_key=ios_key,
        device_generation=1,
        approval_digest=dec_grant.approval.digest,
    )
    ok_grant, reason_grant = verify_decoded_approval(
        dec_grant.approval, req_grant, ctx_low, config, now=1005, ios_confirmation=ios_sig
    )
    if not ok_grant:
        raise ValueError(f"Scenario 2 Release with iOS failed: {reason_grant}")
    traces.append(
        {
            "scenario": "ios_gated_erc20_approve_release",
            "events": [
                TraceEvent(
                    "web_client", 1000, session_id.hex(), "1", account, "Approve",
                    dec_grant.approval.digest.hex(), 1, 1, True, dec_grant.verdict,
                ).__dict__,
                TraceEvent(
                    "signer", 1002, session_id.hex(), "1", account, "ReleaseRefused",
                    dec_grant.approval.digest.hex(), 1, 1, True, reason_no_ios,
                ).__dict__,
                TraceEvent(
                    "ios_device", 1003, session_id.hex(), "1", account, "IosConfirm",
                    dec_grant.approval.digest.hex(), 1, 1, True, "confirmed",
                ).__dict__,
                TraceEvent(
                    "signer", 1005, session_id.hex(), "1", account, "Release",
                    dec_grant.approval.digest.hex(), 1, 1, True, reason_grant,
                ).__dict__,
            ],
        }
    )

    # Scenario 3: Selection epoch switch blocks release (Approve -> SwitchEpoch -> Release refused).
    ctx_switched = ActiveContext("evm", "1", account, 1, session_id, 1, 2)
    ok_ep, reason_ep = verify_decoded_approval(dec_low.approval, req_low, ctx_switched, config, now=1005)
    if ok_ep or reason_ep != "approval_binding_mismatch":
        raise ValueError(f"Scenario 3 epoch switch was not refused: {ok_ep}, {reason_ep}")
    traces.append(
        {
            "scenario": "epoch_switch_blocks_release",
            "events": [
                TraceEvent(
                    "web_client", 1000, session_id.hex(), "1", account, "Approve",
                    dec_low.approval.digest.hex(), 1, 1, False, dec_low.verdict,
                ).__dict__,
                TraceEvent(
                    "web_client", 1003, session_id.hex(), "1", account, "SwitchEpoch",
                    None, 2, 1, False, "epoch_advanced",
                ).__dict__,
                TraceEvent(
                    "signer", 1005, session_id.hex(), "1", account, "ReleaseRefused",
                    dec_low.approval.digest.hex(), 2, 1, False, reason_ep,
                ).__dict__,
            ],
        }
    )

    # Scenario 4: Generation bump blocks release (Approve -> BumpGen -> Release refused).
    ctx_gen2 = ActiveContext("evm", "1", account, 1, session_id, 2, 1)
    ok_gen, reason_gen = verify_decoded_approval(dec_low.approval, req_low, ctx_gen2, config, now=1005)
    if ok_gen or reason_gen != "approval_binding_mismatch":
        raise ValueError(f"Scenario 4 generation bump was not refused: {ok_gen}, {reason_gen}")
    traces.append(
        {
            "scenario": "generation_bump_blocks_release",
            "events": [
                TraceEvent(
                    "web_client", 1000, session_id.hex(), "1", account, "Approve",
                    dec_low.approval.digest.hex(), 1, 1, False, dec_low.verdict,
                ).__dict__,
                TraceEvent(
                    "signer", 1003, session_id.hex(), "1", account, "BumpGen",
                    None, 1, 2, False, "generation_bumped",
                ).__dict__,
                TraceEvent(
                    "signer", 1005, session_id.hex(), "1", account, "ReleaseRefused",
                    dec_low.approval.digest.hex(), 1, 2, False, reason_gen,
                ).__dict__,
            ],
        }
    )

    # Validate every trace obeys the TLA+ transition order and invariants.
    valid_actions = {"Approve", "IosConfirm", "SwitchEpoch", "BumpGen", "Release", "ReleaseRefused"}
    for trace in traces:
        approved_digest: str | None = None
        approved_epoch = 0
        approved_gen = 0
        ios_confirmed_digest: str | None = None
        released = False
        cur_epoch = 1
        cur_gen = 1
        for ev in trace["events"]:
            act = ev["action"]
            if act not in valid_actions:
                raise ValueError(f"Unmapped trace action: {act}")
            if act == "Approve":
                if approved_digest is not None or released:
                    raise ValueError("Invalid Approve transition")
                approved_digest = ev["digest_hex"]
                approved_epoch = ev["epoch"]
                approved_gen = ev["generation"]
            elif act == "IosConfirm":
                if approved_digest is None or ev["digest_hex"] != approved_digest:
                    raise ValueError("Invalid IosConfirm transition")
                ios_confirmed_digest = ev["digest_hex"]
            elif act == "SwitchEpoch":
                if ev["epoch"] <= cur_epoch:
                    raise ValueError("Non-monotonic epoch in SwitchEpoch")
                cur_epoch = ev["epoch"]
            elif act == "BumpGen":
                if ev["generation"] <= cur_gen:
                    raise ValueError("Non-monotonic generation in BumpGen")
                cur_gen = ev["generation"]
            elif act == "Release":
                if released or approved_digest is None or ev["digest_hex"] != approved_digest:
                    raise ValueError("Invalid Release transition")
                if cur_epoch != approved_epoch or cur_gen != approved_gen:
                    raise ValueError("Release violated epoch/gen invariant")
                if ev["requires_ios"] and ios_confirmed_digest != approved_digest:
                    raise ValueError("Release violated OBL15B iOS confirmation")
                released = True
            elif act == "ReleaseRefused" and (
                cur_epoch == approved_epoch
                and cur_gen == approved_gen
                and (not ev["requires_ios"] or ios_confirmed_digest == approved_digest)
            ):
                raise ValueError("Unexpected ReleaseRefused without state drift or missing iOS")
    return traces


def replay_traces_in_tlc(
    jar: Path,
    work: Path,
    source: str,
    config: str,
    traces: list[dict[str, Any]],
) -> None:
    """Replay every recorded policy+decoder trace directly against SigningApproval.tla via TLC."""
    cfg_lines = [
        line
        for line in config.splitlines()
        if not line.strip().startswith(("INIT ", "NEXT ", "SPECIFICATION "))
    ]
    base_cfg = "\n".join(cfg_lines) + "\nINIT TraceInit\nNEXT TraceNext\n"

    for trace in traces:
        scenario = str(trace["scenario"])
        events: list[dict[str, Any]] = trace["events"]
        req_ios = any(bool(ev["requires_ios"]) for ev in events)
        ios_lit = "TRUE" if req_ios else "FALSE"

        disjuncts: list[str] = []
        step_idx = 0
        prev_clock: int | None = None
        tick_budget = 1  # stay within ApprovalLifetime=2 so valid approvals remain fresh
        ticks_used = 0
        for ev in events:
            ev_clock = int(ev["clock"])
            if prev_clock is not None and ev_clock > prev_clock and ticks_used < tick_budget:
                disjuncts.append(f"    \\/ (step = {step_idx} /\\ Tick /\\ step' = {step_idx + 1})")
                step_idx += 1
                ticks_used += 1
            prev_clock = ev_clock
            act = str(ev["action"])
            ep = int(ev["epoch"])
            gn = int(ev["generation"])
            if act == "Approve":
                clause = f"(step = {step_idx} /\\ Approve /\\ epoch' = {ep} /\\ gen' = {gn} /\\ step' = {step_idx + 1})"
            elif act == "IosConfirm":
                clause = f"(step = {step_idx} /\\ IosConfirm /\\ step' = {step_idx + 1})"
            elif act == "SwitchEpoch":
                clause = f"(step = {step_idx} /\\ SwitchEpoch /\\ epoch' = {ep} /\\ step' = {step_idx + 1})"
            elif act == "BumpGen":
                clause = f"(step = {step_idx} /\\ BumpGen /\\ gen' = {gn} /\\ step' = {step_idx + 1})"
            elif act == "Release":
                clause = f"(step = {step_idx} /\\ Release /\\ step' = {step_idx + 1})"
            elif act == "ReleaseRefused":
                clause = f"(step = {step_idx} /\\ ~(ENABLED Release) /\\ UNCHANGED vars /\\ step' = {step_idx + 1})"
            else:
                raise ValueError(f"Unmapped trace action for TLC replay: {act}")
            disjuncts.append(f"    \\/ {clause}")
            step_idx += 1
        final_step = step_idx
        disjuncts.append(f"    \\/ (step = {final_step} /\\ UNCHANGED <<vars, step>>)")

        trace_tla = (
            "---- MODULE TraceCheck ----\n"
            "EXTENDS SigningApproval\n\n"
            "VARIABLE step\n\n"
            f"TraceInit == Init /\\ requiresIos = {ios_lit} /\\ step = 0\n\n"
            "TraceNext ==\n"
            + "\n".join(disjuncts)
            + "\n====\n"
        )

        folder = work / f"trace_{scenario}"
        folder.mkdir()
        (folder / "SigningApproval.tla").write_text(source)
        (folder / "TraceCheck.tla").write_text(trace_tla)
        (folder / "TraceCheck.cfg").write_text(base_cfg)

        cmd = [
            "java",
            f"-Djava.io.tmpdir={folder}",
            "-Xmx256m",
            "-XX:+UseParallelGC",
            "-cp",
            str(jar),
            "tlc2.TLC",
            "-workers",
            "1",
            "-fp",
            "0",
            "-seed",
            "1",
            "-config",
            "TraceCheck.cfg",
            "TraceCheck",
        ]
        run = subprocess.run(
            cmd,
            check=False,
            cwd=folder,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        if run.returncode != 0 or "Model checking completed. No error has been found." not in run.stdout:
            raise RuntimeError(f"TLC trace replay failed for {scenario} (exit {run.returncode}):\n{run.stdout}")
        m = re.search(r"(\d+) distinct states found", run.stdout)
        if not m or int(m.group(1)) != final_step + 1:
            raise RuntimeError(
                f"TLC trace replay for {scenario} explored unexpected state count "
                f"(expected {final_step + 1}):\n{run.stdout}"
            )


def check_archive() -> None:
    evidence = HERE / "evidence"
    record = json.loads((evidence / "run.json").read_text())
    expected = {f"{name}.txt" for name, _, _ in CASES}
    if set(record["files"]) != expected or record["tlc_jar_sha256"] != JAR_DIGEST or record["exit_code"] != 0:
        raise ValueError("Incomplete signing-approval model run record")
    for name, property_id, _ in CASES:
        log = evidence / f"{name}.txt"
        data = log.read_bytes()
        if hashlib.sha256(data).hexdigest() != record["files"][log.name]:
            raise ValueError(f"Signing-approval evidence digest mismatch: {log.name}")
        check_trace(name, property_id, data.decode())
    for name in ("SigningApproval.tla", "SigningApproval.cfg", "properties.md", "check.py"):
        if hashlib.sha256((HERE / name).read_bytes()).hexdigest() != record["inputs"][name]:
            raise ValueError(f"Retained evidence uses different input: {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, help="Use a local copy of the same pinned jar")
    parser.add_argument("--logs", type=Path, help="New directory in which to retain the TLC outputs")
    parser.add_argument("--skip-archive", action="store_true", help="Skip checking retained evidence digests")
    args = parser.parse_args()
    if not args.logs and not args.skip_archive:
        check_archive()
    source = (HERE / "SigningApproval.tla").read_text()
    config = (HERE / "SigningApproval.cfg").read_text()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        jar = work / "tla2tools.jar"
        if args.jar:
            binary = args.jar.read_bytes()
        else:
            with urllib.request.urlopen(JAR_URL, timeout=45) as response:
                binary = response.read()
        if hashlib.sha256(binary).hexdigest() != JAR_DIGEST:
            raise ValueError("TLC jar checksum mismatch")
        jar.write_bytes(binary)
        if args.logs:
            args.logs.mkdir(parents=True, exist_ok=False)
        for name, property_id, change in CASES:
            folder = work / name
            folder.mkdir()
            model = source
            cfg = config
            if change:
                old, new = change
                if source.count(old) != 1:
                    raise ValueError(f"Mutation {name} no longer matches one model location")
                model = source.replace(old, new)
            elif property_id:
                cfg += f"\nINVARIANT {property_id}\n"
            (folder / "SigningApproval.tla").write_text(model)
            (folder / "SigningApproval.cfg").write_text(cfg)
            cmd = [
                "java",
                f"-Djava.io.tmpdir={folder}",
                "-Xmx512m",
                "-XX:+UseParallelGC",
                "-cp",
                str(jar),
                "tlc2.TLC",
                "-workers",
                "1",
                "-fp",
                "0",
                "-seed",
                "1",
                "-config",
                "SigningApproval.cfg",
                "SigningApproval",
            ]
            run = subprocess.run(
                cmd,
                check=False,
                cwd=folder,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=120,
            )
            if args.logs:
                (args.logs / f"{name}.txt").write_text(run.stdout)
            expected_code = 12 if property_id else 0
            if run.returncode != expected_code:
                raise RuntimeError(f"{name} returned {run.returncode}:\n{run.stdout}")
            distinct = check_trace(name, property_id, run.stdout)
            extra = f" ({distinct} distinct states)" if distinct is not None else ""
            print(f"{name}: TLC exit {run.returncode}, checked {property_id or 'full graph'}{extra}")

        traces = record_and_validate_traces()
        replay_traces_in_tlc(jar, work, source, config, traces)
        print(
            f"trace_conformance: replayed {len(traces)} recorded policy+decoder traces "
            "through TLC against SigningApproval.tla"
        )


if __name__ == "__main__":
    main()
