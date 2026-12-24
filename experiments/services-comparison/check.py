"""Verify the P3-07 Rust+Verus inductive safety proofs and automated mutation checks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PROOF_FILE = HERE / "rust/verus/state_machine_proof.rs"
EVIDENCE_FILE = HERE / "evidence/run.json"

VERUS_VERSION = "0.2026.11.02.8bf68ee"
VERUS_URL = (
    "https://github.com/verus-lang/verus/releases/download/"
    f"release/{VERUS_VERSION}/verus-{VERUS_VERSION}-x86-linux.zip"
)
VERUS_SHA256 = "f3a0119292df8855e4435da8130bee1873b0e6a60c306accf81a08ea687bba3c"
EXPECTED_VERIFIED_COUNT = 26

# Fallback Z3 4.16.0 binary built for manylinux_2_27 (glibc 2.27) when the host glibc
# is older than the Ubuntu 24.04 (glibc 2.38/2.39) binary bundled in Verus.
Z3_WHL_VERSION = "4.16.0.0"
Z3_WHL_URL = (
    "https://github.com/Z3Prover/z3/releases/download/"
    f"z3-4.16.0/z3_solver-{Z3_WHL_VERSION}-py3-none-manylinux_2_27_x86_64.whl"
)
Z3_WHL_SHA256 = "afae2551f795670f0522cfce82132d129c408a2694adff71eb01ba0f2ece44f9"

MUTATIONS: list[tuple[str, str, str, str]] = [
    (
        "skip_payload_binding",
        "OBL7 / OBL15A",
        "    let guard_payload = s.req_payload == s.approved.payload;\n",
        "    let guard_payload = true;\n",
    ),
    (
        "allow_replay",
        "OBL4",
        "    let guard_single_use = s.release_count == 0;\n",
        "    let guard_single_use = s.release_count < 2;\n",
    ),
    (
        "ignore_web_revocation",
        "OBL1 / OBL5",
        "    let guard_web_active = !s.web_revoked;\n",
        "    let guard_web_active = true;\n",
    ),
    (
        "ignore_ios_confirmation",
        "OBL15B",
        (
            "    let guard_ios = !s.requires_ios\n"
            "        || (s.ios_confirmed.present && !s.ios_revoked && ios_digest_match);\n"
        ),
        "    let guard_ios = true;\n",
    ),
    (
        "ignore_expiry",
        "OBL15A",
        "    let guard_not_expired = s.now < s.approved.expires_at;\n",
        "    let guard_not_expired = true;\n",
    ),
    (
        "skip_recovery_deadline",
        "REC6BTime",
        "    let guard_deadline = r.now >= r.deadline;\n",
        "    let guard_deadline = true;\n",
    ),
    (
        "skip_dispute_factor",
        "REC6CFactor",
        "    let guard_factor = !r.disputed || r.has_factor;\n",
        "    let guard_factor = true;\n",
    ),
    (
        "restart_dispute_deadline",
        "REC6COnce",
        (
            "    let next_deadline = if !r.disputed {\n"
            "        if extended > r.base_delay { extended } else { r.base_delay }\n"
            "    } else {\n"
            "        r.deadline\n"
            "    };\n"
        ),
        "    let next_deadline = if extended > r.base_delay { extended } else { r.base_delay };\n",
    ),
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download_verified(url: str, dest: Path, expected_sha256: str) -> Path:
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as response:
            dest.write_bytes(response.read())
    actual = sha256_file(dest)
    if actual != expected_sha256:
        raise ValueError(f"Digest mismatch for {dest.name}: {actual} != {expected_sha256}")
    return dest


def safe_extract_zip(archive_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for info in archive.infolist():
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError(f"Refusing symlink entry in {archive_path.name}: {info.filename}")
            target = (dest_resolved / info.filename).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise ValueError(f"Refusing path traversal entry in {archive_path.name}: {info.filename}")
        archive.extractall(dest_resolved)


def ensure_verus(cache_dir: Path, work_dir: Path) -> tuple[Path, Path | None]:
    verus_zip = download_verified(
        VERUS_URL, cache_dir / f"verus-{VERUS_VERSION}-x86-linux.zip", VERUS_SHA256
    )
    verus_dir = work_dir / f"verus-{VERUS_VERSION}"
    verus_dir.mkdir(parents=True, exist_ok=True)
    safe_extract_zip(verus_zip, verus_dir)
    verus_bin = verus_dir / "verus-x86-linux/verus"
    for name in ("verus", "cargo-verus", "rust_verify", "z3"):
        p = verus_dir / "verus-x86-linux" / name
        if p.exists():
            p.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)

    bundled_z3 = verus_dir / "verus-x86-linux/z3"
    probe = subprocess.run(
        [str(bundled_z3), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0 and "4.16.0" in probe.stdout:
        return verus_bin, None

    z3_whl = download_verified(
        Z3_WHL_URL,
        cache_dir / f"z3_solver-{Z3_WHL_VERSION}-manylinux_2_27.whl",
        Z3_WHL_SHA256,
    )
    z3_dir = work_dir / f"z3-{Z3_WHL_VERSION}"
    z3_dir.mkdir(parents=True, exist_ok=True)
    safe_extract_zip(z3_whl, z3_dir)
    z3_bin = z3_dir / f"z3_solver-{Z3_WHL_VERSION}.data/data/bin/z3"
    z3_bin.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
    return verus_bin, z3_bin


def run_verus(verus_bin: Path, z3_override: Path | None, source: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if z3_override is not None:
        env["VERUS_Z3_PATH"] = str(z3_override)
    return subprocess.run(
        [str(verus_bin), str(source)],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )


def parse_verus_summary(output: str) -> tuple[int, int]:
    match = re.search(r"verification results::\s+(\d+)\s+verified,\s+(\d+)\s+errors", output)
    if match is None:
        raise ValueError(f"Could not parse Verus verification summary:\n{output}")
    return int(match.group(1)), int(match.group(2))


def default_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "kukai-verus"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run P3-07 Rust+Verus proof and mutation checks.")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=default_cache_dir(),
        help="Directory for caching checksum-pinned Verus/Z3 archives.",
    )
    parser.add_argument(
        "--write-evidence",
        action="store_true",
        help="Write refreshed evidence/run.json instead of checking against the retained file.",
    )
    args = parser.parse_args()

    baseline_src = PROOF_FILE.read_text(encoding="utf-8")
    mutation_results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="p3-07-verus-work-") as work_dir:
        work_path = Path(work_dir)
        verus_bin, z3_override = ensure_verus(args.cache_dir, work_path / "tools")

        baseline_proc = run_verus(verus_bin, z3_override, PROOF_FILE)
        combined = baseline_proc.stdout + "\n" + baseline_proc.stderr
        if baseline_proc.returncode != 0:
            raise RuntimeError(f"Verus baseline failed (exit {baseline_proc.returncode}):\n{combined}")
        verified, errors = parse_verus_summary(combined)
        if verified != EXPECTED_VERIFIED_COUNT or errors != 0:
            raise RuntimeError(
                f"Unexpected Verus baseline counts: {verified} verified, {errors} errors "
                f"(expected {EXPECTED_VERIFIED_COUNT}, 0)"
            )

        mut_path = work_path / "mutations"
        mut_path.mkdir(parents=True, exist_ok=True)
        for name, obligation, old, new in MUTATIONS:
            if old not in baseline_src:
                raise ValueError(f"Mutation {name!r} anchor not found in {PROOF_FILE}")
            mutated = baseline_src.replace(old, new, 1)
            mut_file = mut_path / f"{name}.rs"
            mut_file.write_text(mutated, encoding="utf-8")
            proc = run_verus(verus_bin, z3_override, mut_file)
            out = proc.stdout + "\n" + proc.stderr
            if proc.returncode == 0:
                raise RuntimeError(f"Mutation {name!r} unexpectedly passed Verus!")
            m_verified, m_errors = parse_verus_summary(out)
            if m_errors < 1:
                raise RuntimeError(f"Mutation {name!r} failed without a Verus verification error:\n{out}")
            mutation_results.append(
                {
                    "name": name,
                    "obligation": obligation,
                    "verified": m_verified,
                    "errors": m_errors,
                    "detected": True,
                }
            )

    record: dict[str, Any] = {
        "verus_version": VERUS_VERSION,
        "verus_zip_sha256": VERUS_SHA256,
        "proof_file": "rust/verus/state_machine_proof.rs",
        "proof_sha256": sha256_file(PROOF_FILE),
        "baseline": {
            "verified": verified,
            "errors": errors,
        },
        "mutations": mutation_results,
    }

    if args.write_evidence:
        EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE_FILE.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {EVIDENCE_FILE}")
    elif EVIDENCE_FILE.exists():
        retained = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        if retained != record:
            raise RuntimeError(
                f"Verus run output differs from retained {EVIDENCE_FILE}.\n"
                f"Run with --write-evidence after reviewing changes."
            )

    print(
        f"Verus {VERUS_VERSION}: baseline {verified} verified, 0 errors; "
        f"{len(mutation_results)}/{len(MUTATIONS)} safety mutations rejected."
    )


if __name__ == "__main__":
    main()
