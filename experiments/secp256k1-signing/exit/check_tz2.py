"""Verify retained-quorum Tezos tz2 reveal and transfer exit with Taquito."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from check import check_namespace

SHARE_FILES = ("device", "recovery", "public", "tz2")
EVM_FILES = ("device", "recovery", "public", "account")
PROCESS_TIMEOUT_SECONDS = 60
VERIFIER = Path(__file__).resolve().parents[3] / "tests" / "check-tezos-tz2-exit.cjs"


def replay(fixture: Path, signer: Path, node: Path) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as setup:
        root = Path(setup) / "fixture"
        subprocess.run(
            [fixture, "prepare", root],
            cwd=setup,
            env={},
            check=True,
            timeout=PROCESS_TIMEOUT_SECONDS,
        )
        tezos_dir = root / "tezos"
        evm_dir = root / "evm"
        if {path.name for path in tezos_dir.iterdir()} != set(SHARE_FILES):
            raise AssertionError("unexpected Tezos tz2 fixture files")
        if {path.name for path in evm_dir.iterdir()} != set(EVM_FILES):
            raise AssertionError("unexpected EVM fixture files")
        retained = {name: (tezos_dir / name).read_bytes() for name in SHARE_FILES}
        evm_recovery = (evm_dir / "recovery").read_bytes()
        evm_public = (evm_dir / "public").read_bytes()
    if root.exists():
        raise AssertionError("setup files must be gone before signing")

    with tempfile.TemporaryDirectory() as run:
        folder = Path(run)
        for name, data in retained.items():
            (folder / name).write_bytes(data)
        signed = subprocess.run(
            [signer],
            cwd=folder,
            env={},
            capture_output=True,
            check=True,
            timeout=PROCESS_TIMEOUT_SECONDS,
        )
        if signed.stderr:
            raise AssertionError("signer emitted unexpected diagnostics")

        # Verifier receives only public keys and the signer's JSON output.
        for name in ("device", "recovery"):
            (folder / name).unlink()
        (folder / "evm_public").write_bytes(evm_public)
        verified = subprocess.run(
            [node, VERIFIER, "public", "evm_public"],
            cwd=folder,
            env={},
            input=signed.stdout,
            stdout=subprocess.PIPE,
            check=True,
            timeout=PROCESS_TIMEOUT_SECONDS,
        )

    wrong_public = bytes([retained["public"][0] ^ 1]) + retained["public"][1:]
    tz2_text = retained["tz2"].decode("ascii")
    wrong_tz2 = (tz2_text[:-1] + ("2" if tz2_text[-1] == "1" else "1")).encode("ascii")
    corrupt_recovery = retained["recovery"][:-1]

    refusals: dict[str, tuple[dict[str, bytes | None], tuple[str, ...], str]] = {
        "device_only": ({"recovery": None}, (), "recovery: No such file"),
        "recovery_only": ({"device": None}, (), "device: No such file"),
        "swapped_roles": (
            {"device": retained["recovery"], "recovery": retained["device"]},
            (),
            "unexpected device role",
        ),
        "duplicated_device": (
            {"recovery": retained["device"]},
            (),
            "unexpected recovery role",
        ),
        "wrong_public_key": (
            {"public": wrong_public},
            (),
            "differ from pinned public key",
        ),
        "wrong_tz2_address": (
            {"tz2": wrong_tz2},
            (),
            "differ from pinned tz2 address",
        ),
        "evm_recovery_share": (
            {"recovery": evm_recovery},
            (),
            "retained shares represent different keys",
        ),
        "truncated_recovery": (
            {"recovery": corrupt_recovery},
            (),
            "invalid recovery key share",
        ),
        "extra_cli_argument": (
            {},
            ("raw-operation",),
            "takes no positional arguments",
        ),
    }

    for case, (mutation, extra_args, expected_error) in refusals.items():
        with tempfile.TemporaryDirectory() as run:
            folder = Path(run)
            for name in SHARE_FILES:
                material = mutation.get(name, retained[name])
                if material is not None:
                    (folder / name).write_bytes(material)
            result = subprocess.run(
                [signer, *extra_args],
                cwd=folder,
                env={},
                capture_output=True,
                check=False,
                timeout=PROCESS_TIMEOUT_SECONDS,
            )
            if (
                result.returncode != 1
                or result.stdout
                or expected_error.encode() not in result.stderr
            ):
                raise AssertionError(f"{case}: expected refusal without signature output")

    return {"tz2": json.loads(verified.stdout), "signer_refused": list(refusals)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", type=Path)
    parser.add_argument("node", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--parent-net-inode", type=int)
    modes.add_argument("--unisolated-smoke", action="store_true")
    args = parser.parse_args()
    if os.geteuid() == 0 and Path("/proc/self/uid_map").read_text().split()[1] == "0":
        raise RuntimeError("refusing to run fixture tools as host root")
    interfaces = (
        check_namespace(args.parent_net_inode)
        if args.parent_net_inode is not None
        else None
    )
    fixture = (args.binaries / "exit_tz2_fixture").resolve(strict=True)
    signer = (args.binaries / "exit_tz2_transfer").resolve(strict=True)
    os.umask(0o077)
    print(
        json.dumps(
            {
                "mode": "private_network_namespace" if interfaces else "unisolated_smoke",
                "interfaces": interfaces,
                "external_ipv4_route": "unreachable" if interfaces else None,
                "fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                "signer_sha256": hashlib.sha256(signer.read_bytes()).hexdigest(),
                **replay(fixture, signer, args.node.resolve(strict=True)),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
