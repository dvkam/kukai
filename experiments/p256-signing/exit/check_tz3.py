"""Verify offline retained-quorum Tezos tz3 (P-256) reveal and transfer exit with pinned Taquito."""

import argparse
import errno
import hashlib
import json
import os
import socket
import subprocess
import tempfile
from pathlib import Path

PROCESS_TIMEOUT_SECONDS = 60
VERIFIER = Path(__file__).resolve().parents[3] / "tests" / "check-tezos-tz3-exit.cjs"


def forbid_host_root() -> None:
    if os.geteuid() == 0 and Path("/proc/self/uid_map").read_text().split()[1] == "0":
        raise RuntimeError("refusing to run fixture tools as host root")


def require_network_namespace(parent_inode: int) -> list[str]:
    interfaces = sorted(name for _, name in socket.if_nameindex())
    if os.stat("/proc/self/ns/net").st_ino == parent_inode or interfaces != ["lo"]:
        raise RuntimeError("expected a private network namespace with only loopback")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        if probe.connect_ex(("192.0.2.1", 9)) != errno.ENETUNREACH:
            raise RuntimeError("expected no route to an external address")
    return interfaces


def replay(fixture: Path, signer: Path, node: Path) -> dict[str, object]:
    retained_files = ("device", "recovery", "account", "public")
    with tempfile.TemporaryDirectory() as setup:
        source = Path(setup)
        for name in ("original", "different"):
            output = source / name
            subprocess.run(
                [fixture, "prepare", output],
                cwd=source,
                env={},
                check=True,
                timeout=PROCESS_TIMEOUT_SECONDS,
            )
            if sorted(path.name for path in output.iterdir()) != sorted(retained_files):
                raise AssertionError("unexpected setup output")
        retained = {name: (source / "original" / name).read_bytes() for name in retained_files}
        foreign_recovery = (source / "different" / "recovery").read_bytes()
    if source.exists():
        raise RuntimeError("setup files must be gone before signing")

    with tempfile.TemporaryDirectory() as run:
        folder = Path(run)
        for name in ("account", "device", "recovery"):
            (folder / name).write_bytes(retained[name])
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
        if sorted(path.name for path in folder.iterdir()) != ["account", "device", "recovery"]:
            raise AssertionError("signer left unexpected files")
        verified = subprocess.run(
            [node, VERIFIER, "account"],
            cwd=folder,
            env={},
            input=signed.stdout,
            stdout=subprocess.PIPE,
            check=True,
            timeout=PROCESS_TIMEOUT_SECONDS,
        )

    wrong_account = bytes([retained["account"][0] ^ 1]) + retained["account"][1:]
    corrupt_recovery = retained["recovery"][:-1]
    mutations: dict[str, tuple[dict[str, bytes | None], tuple[str, ...], str]] = {
        "extra_argument": ({}, ("raw-operation",), "usage: exit_tz3_transfer"),
        "device_only": ({"recovery": None}, (), "recovery: No such file"),
        "recovery_only": ({"device": None}, (), "device: No such file"),
        "swapped_roles": (
            {"device": retained["recovery"], "recovery": retained["device"]},
            (),
            "unexpected device role",
        ),
        "duplicated_device": ({"recovery": retained["device"]}, (), "unexpected recovery role"),
        "wrong_account": ({"account": wrong_account}, (), "differ from expected account"),
        "foreign_recovery": ({"recovery": foreign_recovery}, (), "retained shares represent different keys"),
        "truncated_recovery": ({"recovery": corrupt_recovery}, (), "invalid recovery key share"),
    }
    for case, (mutation, extra_args, expected_error) in mutations.items():
        with tempfile.TemporaryDirectory() as run:
            folder = Path(run)
            for name in ("account", "device", "recovery"):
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
            if result.returncode != 1 or result.stdout or expected_error.encode() not in result.stderr:
                raise AssertionError(f"{case}: expected refusal without signature output")

    return {"exit_verification": json.loads(verified.stdout), "signer_refused": list(mutations)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", type=Path)
    parser.add_argument("node", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--parent-net-inode", type=int)
    modes.add_argument("--unisolated-smoke", action="store_true")
    args = parser.parse_args()
    forbid_host_root()
    interfaces = require_network_namespace(args.parent_net_inode) if args.parent_net_inode is not None else None
    fixture = (args.binaries / "exit_tz3_fixture").resolve(strict=True)
    signer = (args.binaries / "exit_tz3_transfer").resolve(strict=True)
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
