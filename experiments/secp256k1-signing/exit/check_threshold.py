"""Exercise test-only secp256k1 threshold signing without key reconstruction after setup exits."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from check import check_namespace
from openssl_verify import (
    openssl_version,
    resolve_openssl,
    verify_challenge_with_openssl,
    verify_eip1559_with_openssl,
)

SIGNER_TIMEOUT_S = 120  # A stalled signer must fail the drill. Signing takes about 2 s on hosted CI.


def _run_checked(argv: list[Path | str], *, cwd: Path, timeout: int | None = None) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(argv, cwd=cwd, env={}, capture_output=True, check=False, timeout=timeout)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"{Path(argv[0]).name} failed (rc={result.returncode}): {detail}")
    return result


def _tamper_aux(recovery_bytes: bytes, source: str) -> bytes:
    parsed: dict[str, Any] = json.loads(recovery_bytes.decode("utf-8"))
    aux = parsed.get("aux")
    if not isinstance(aux, dict):
        raise TypeError("expected aux object in serialized KeyShare")
    pedersen = aux.get("pedersen_params")
    if not isinstance(pedersen, list) or not pedersen or not isinstance(pedersen[0], dict):
        raise TypeError("expected aux.pedersen_params list in serialized KeyShare")
    if "s" not in pedersen[0] or source not in pedersen[0]:
        raise AssertionError(f"expected {source} and s fields in pedersen_params[0]")
    # s = hat_N breaks gcd(s, hat_N) == 1. s = t stays valid but no longer matches the device share.
    pedersen[0]["s"] = pedersen[0][source]
    return json.dumps(parsed).encode("utf-8")


def execute(fixture: Path, signer: Path, openssl: Path) -> tuple[dict[str, str], dict[str, int]]:
    cases: dict[str, str] = {}
    timings_ms: dict[str, int] = {}
    expected_files = ("account", "device", "foreign_public", "foreign_recovery", "public", "recovery")
    with tempfile.TemporaryDirectory() as setup:
        source = Path(setup)
        output = source / "primary"
        t0 = time.monotonic()
        setup_run = _run_checked([fixture, "prepare", output], cwd=source)
        timings_ms["setup_total_ms"] = round((time.monotonic() - t0) * 1000)
        if sorted(path.name for path in output.iterdir()) != sorted(expected_files):
            raise AssertionError("unexpected setup output")
        retained = {name: (output / name).read_bytes() for name in ("account", "device", "public", "recovery")}
        foreign_recovery = (output / "foreign_recovery").read_bytes()
        foreign_public = (output / "foreign_public").read_bytes()
        for token in setup_run.stderr.decode("utf-8", errors="replace").split():
            if token.startswith(("dkg_ms=", "safe_primes_ms=", "auxiliary_ms=")):
                key, value = token.split("=", 1)
                timings_ms[key] = int(value)
    if source.exists():
        raise RuntimeError("setup files must be gone before signing")

    # 1. Domain-separated 32-byte challenge signed directly by the retained 2-of-3 user quorum.
    with tempfile.TemporaryDirectory() as run:
        folder = Path(run)
        for name in ("account", "device", "recovery"):
            (folder / name).write_bytes(retained[name])
        challenge = os.urandom(32)
        (folder / "challenge").write_bytes(challenge)
        t0 = time.monotonic()
        signed = _run_checked([signer, "challenge"], cwd=folder, timeout=SIGNER_TIMEOUT_S)
        timings_ms["sign_challenge_ms"] = round((time.monotonic() - t0) * 1000)
        if len(signed.stdout) != 64 or signed.stderr:
            raise AssertionError("challenge: expected only a 64-byte raw ECDSA signature")

        for name in ("device", "recovery"):
            (folder / name).unlink()
        (folder / "public").write_bytes(retained["public"])
        (folder / "signature").write_bytes(signed.stdout)
        subprocess.run([fixture, "verify-challenge"], cwd=folder, env={}, check=True)
        verify_challenge_with_openssl(
            openssl,
            signed.stdout,
            challenge,
            retained["public"],
            retained["account"],
            wrong_public=foreign_public,
        )
        cases["challenge"] = (
            "k256 and OpenSSL verified without key reconstruction; tampered challenge and wrong key rejected"
        )

    # 2. Ethereum (1) and Base (8453) EIP-1559 envelopes signed directly by the retained quorum.
    for chain in (1, 8453):
        with tempfile.TemporaryDirectory() as run:
            folder = Path(run)
            for name in ("account", "device", "recovery"):
                (folder / name).write_bytes(retained[name])
            nonce = int.from_bytes(os.urandom(4))
            args = [str(chain), str(nonce)]
            t0 = time.monotonic()
            signed = _run_checked([signer, "tx", *args], cwd=folder, timeout=SIGNER_TIMEOUT_S)
            timings_ms[f"sign_chain_{chain}_ms"] = round((time.monotonic() - t0) * 1000)
            if not signed.stdout or signed.stdout[0] != 2 or signed.stderr:
                raise AssertionError(f"chain {chain}: expected only a typed transaction")

            for name in ("device", "recovery"):
                (folder / name).unlink()
            (folder / "public").write_bytes(retained["public"])
            transaction = folder / "transaction"
            transaction.write_bytes(signed.stdout)
            verify = [fixture, "verify-tx", *args]
            subprocess.run(verify, cwd=folder, env={}, check=True)
            transaction.write_bytes(signed.stdout + b"\x00")
            changed = subprocess.run(verify, cwd=folder, env={}, capture_output=True, check=False)
            if changed.returncode != 1 or changed.stdout:
                raise AssertionError(f"chain {chain}: malformed transaction accepted")
            verify_eip1559_with_openssl(
                openssl,
                signed.stdout,
                retained["public"],
                retained["account"],
                chain,
                nonce,
                wrong_public=foreign_public,
            )
            cases[f"chain_{chain}"] = (
                "Alloy, k256 and OpenSSL verified without key reconstruction; "
                "changed value, chain ID, encoding and tampered digest/key rejected"
            )

    # 3. Negative / tamper controls on the offline threshold signer.
    wrong_account = bytes([retained["account"][0] ^ 1]) + retained["account"][1:]
    corrupt_recovery = retained["recovery"][:-1]
    tampered_aux = _tamper_aux(retained["recovery"], "hat_N")
    mismatched_aux = _tamper_aux(retained["recovery"], "t")
    mutations: dict[str, tuple[list[str], dict[str, bytes | None], str]] = {
        "device_only": (["tx", "1", "7"], {"recovery": None}, "recovery: No such file"),
        "recovery_only": (["tx", "1", "7"], {"device": None}, "device: No such file"),
        "swapped_roles": (
            ["tx", "1", "7"],
            {"device": retained["recovery"], "recovery": retained["device"]},
            "unexpected device role",
        ),
        "duplicated_device": (["tx", "1", "7"], {"recovery": retained["device"]}, "unexpected recovery role"),
        "wrong_account": (["tx", "1", "7"], {"account": wrong_account}, "differ from expected account"),
        "foreign_recovery": (
            ["tx", "1", "7"],
            {"recovery": foreign_recovery},
            "retained shares represent different keys",
        ),
        "truncated_recovery": (["tx", "1", "7"], {"recovery": corrupt_recovery}, "invalid recovery key share"),
        "tampered_aux": (["tx", "1", "7"], {"recovery": tampered_aux}, "invalid recovery key share"),
        "mismatched_aux": (["tx", "1", "7"], {"recovery": mismatched_aux}, "carry different auxiliary data"),
        "wrong_challenge_length": (
            ["challenge"],
            {"challenge": os.urandom(31)},
            "expected 32-byte challenge",
        ),
    }
    for case, (argv, mutation, expected) in mutations.items():
        with tempfile.TemporaryDirectory() as run:
            folder = Path(run)
            for name in ("account", "device", "recovery"):
                material = mutation.get(name, retained[name])
                if material is not None:
                    (folder / name).write_bytes(material)
            if "challenge" in mutation and mutation["challenge"] is not None:
                (folder / "challenge").write_bytes(mutation["challenge"])
            result = subprocess.run(
                [signer, *argv], cwd=folder, env={}, capture_output=True, check=False, timeout=SIGNER_TIMEOUT_S
            )
            if result.returncode != 1 or result.stdout or expected.encode() not in result.stderr:
                raise AssertionError(
                    f"{case}: expected refusal without output (rc={result.returncode}, stderr={result.stderr!r})"
                )
            cases[case] = "refused"
    return cases, timings_ms


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--parent-net-inode", type=int)
    modes.add_argument("--unisolated-smoke", action="store_true")
    args = parser.parse_args()
    if os.geteuid() == 0 and Path("/proc/self/uid_map").read_text().split()[1] == "0":
        raise RuntimeError("refusing to run fixture tools as host root")
    interfaces = check_namespace(args.parent_net_inode) if args.parent_net_inode is not None else None
    signer = (args.binaries / "exit_threshold_sign").resolve(strict=True)
    fixture = (args.binaries / "exit_threshold_fixture").resolve(strict=True)
    openssl = resolve_openssl()
    os.umask(0o077)
    cases, timings_ms = execute(fixture, signer, openssl)
    print(json.dumps({
        "mode": "private_network_namespace" if interfaces else "unisolated_smoke",
        "interfaces": interfaces,
        "external_ipv4_route": "unreachable" if interfaces else None,
        "openssl_version": openssl_version(openssl),
        "signer_sha256": hashlib.sha256(signer.read_bytes()).hexdigest(),
        "fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
        "timings_ms": timings_ms,
        "cases": cases,
    }, indent=2))


if __name__ == "__main__":
    main()
