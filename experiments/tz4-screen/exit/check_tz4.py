"""Verify retained-quorum Tezos tz4 reveal, PoP, and transfer exit with Taquito."""

import argparse
import errno
import hashlib
import json
import os
import socket
import subprocess
import tempfile
from pathlib import Path

SHARE_FILES = ("device", "recovery", "public", "tz4")
OTHER_FILES = ("recovery", "public")
PROCESS_TIMEOUT_SECONDS = 60
VERIFIER = Path(__file__).resolve().parents[3] / "tests" / "check-tezos-tz4-exit.cjs"


def check_namespace(parent_inode: int) -> list[str]:
    interfaces = sorted(name for _, name in socket.if_nameindex())
    if os.stat("/proc/self/ns/net").st_ino == parent_inode or interfaces != ["lo"]:
        raise RuntimeError("expected a private network namespace with only loopback")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        if probe.connect_ex(("192.0.2.1", 9)) != errno.ENETUNREACH:
            raise RuntimeError("expected no route to an external address")
    return interfaces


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
        tz4_dir = root / "tz4"
        other_dir = root / "other"
        if {path.name for path in tz4_dir.iterdir()} != set(SHARE_FILES):
            raise AssertionError("unexpected Tezos tz4 fixture files")
        if {path.name for path in other_dir.iterdir()} != set(OTHER_FILES):
            raise AssertionError("unexpected secondary fixture files")
        retained = {name: (tz4_dir / name).read_bytes() for name in SHARE_FILES}
        other_recovery = (other_dir / "recovery").read_bytes()
        other_public = (other_dir / "public").read_bytes()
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
        if {path.name for path in folder.iterdir()} != set(SHARE_FILES):
            raise AssertionError("signer left unexpected files")

        # Verifier receives only public keys and the signer's JSON output.
        for name in ("device", "recovery"):
            (folder / name).unlink()
        (folder / "other_public").write_bytes(other_public)
        verified = subprocess.run(
            [node, VERIFIER, "public", "other_public"],
            cwd=folder,
            env={},
            input=signed.stdout,
            stdout=subprocess.PIPE,
            check=True,
            timeout=PROCESS_TIMEOUT_SECONDS,
        )

    wrong_public = bytes([retained["public"][0] ^ 1]) + retained["public"][1:]
    tz4_text = retained["tz4"].decode("ascii")
    wrong_tz4 = (tz4_text[:-1] + ("2" if tz4_text[-1] == "1" else "1")).encode("ascii")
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
        "wrong_tz4_address": (
            {"tz4": wrong_tz4},
            (),
            "differ from pinned tz4 address",
        ),
        "other_key_recovery_share": (
            {"recovery": other_recovery},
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

    return {"tz4": json.loads(verified.stdout), "signer_refused": list(refusals)}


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
    fixture = (args.binaries / "exit_tz4_fixture").resolve(strict=True)
    signer = (args.binaries / "exit_tz4_transfer").resolve(strict=True)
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
