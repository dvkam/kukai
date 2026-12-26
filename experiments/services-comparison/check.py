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
import tomllib
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PROOF_FILE = HERE / "rust/verus/state_machine_proof.rs"
EXECUTABLE_FILE = HERE / "rust/src/state_machine.rs"
CONTRACTS_FILE = HERE / "rust/verus/executable_contracts.rs"
CRATE_FILE = HERE / "rust/src/lib.rs"
MANIFEST_FILE = HERE / "rust/Cargo.toml"
# The proof reads state_machine.rs only, so cargo has to compile that file. main() also refuses other ways to swap it.
CRATE_ROOT = "#![forbid(unsafe_code)]\n\npub mod state_machine;\npub mod tezos_codec;\n"
EVIDENCE_FILE = HERE / "evidence/run.json"

VERUS_VERSION = "0.2026.11.02.8bf68ee"
VERUS_URL = (
    "https://github.com/verus-lang/verus/releases/download/"
    f"release/{VERUS_VERSION}/verus-{VERUS_VERSION}-x86-linux.zip"
)
VERUS_SHA256 = "f3a0119292df8855e4435da8130bee1873b0e6a60c306accf81a08ea687bba3c"
EXPECTED_VERIFIED_COUNT = 26
# 14 transitions, 2 constructors, 3 constants, 6 derived clones, and main.
EXPECTED_EXECUTABLE_COUNT = 26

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

# The same kind of guard faults, placed in the code that runs. The last four pass every frozen vector.
EXECUTABLE_MUTATIONS: list[tuple[str, str, str, str]] = [
    (
        "executable_allow_replay",
        "OBL4",
        "    if self.release_count > 0 {\n",
        "    if self.release_count > 1 {\n",
    ),
    (
        "executable_skip_payload_binding",
        "OBL7 / OBL15A",
        "    if self.req_payload != self.approved.payload {\n",
        "    if false {\n",
    ),
    (
        "executable_ignore_stale_generation",
        "OBL1 / OBL5 / OBL17",
        "    if self.gen != self.approved.gen {\n",
        "    if false {\n",
    ),
    (
        "executable_revoke_web_is_a_no_op",
        "OBL5 / OBL12A",
        "      web_revoked: true,\n",
        "      web_revoked: self.web_revoked,\n",
    ),
    (
        "executable_skip_recovery_deadline",
        "REC6BTime",
        "    if self.now < self.deadline {\n",
        "    if false {\n",
    ),
    (
        "executable_skip_dispute_factor",
        "REC6CFactor",
        "    if self.disputed && !self.has_factor {\n",
        "    if false {\n",
    ),
    (
        "executable_restart_dispute_deadline",
        "REC6COnce",
        "    let next_deadline = if !self.disputed {\n",
        "    let next_deadline = if true {\n",
    ),
    (
        "executable_ios_digest_compares_payload_only",
        "OBL15B",
        "self.ios_confirmed.digest == self.approved;\n",
        "self.ios_confirmed.digest.payload == self.approved.payload;\n",
    ),
    (
        "executable_tick_clears_web_revocation",
        "OBL5",
        "      now: next_now,\n",
        "      now: next_now,\n      web_revoked: false,\n",
    ),
    (
        "executable_objection_ignores_base_delay",
        "REC6COnce",
        "      extended.max(self.base_delay)\n",
        "      extended\n",
    ),
    (
        "executable_constructor_caps_dispute_delay",
        "REC6BTime",
        "      dispute_delay,\n",
        "      dispute_delay: if dispute_delay > 3 { 3 } else { dispute_delay },\n",
    ),
]


def executable_proof(source: str) -> str:
    """Attach the contracts to every public function of src/state_machine.rs, whose code stays as written."""
    proof = PROOF_FILE.read_text(encoding="utf-8")
    predicates = proof[proof.index("pub open spec fn no_approval(") : proof.index("pub fn signing_init(")]
    body = re.sub(r"\A(//!.*\n)+", "", source)
    # Verus sees one build configuration of a rewritten copy. Conditional code, a macro (option_env!, `line !()`),
    # a comment, a string or a crate that Cargo.toml can replace (`core`) could hide a fault from it. So could a
    # character that Rust reads as whitespace, but Python does not (U+200E).
    escapes = (
        r"\b(assume|admit|unsafe|verifier|verus\w*|cfg|cfg_attr|macro_rules|use|mod|extern|core|std|alloc|vstd|builtin\w*)\b"
        r"|\w!|!\s*[(\[{]|/[/*]|\"|[^\x00-\x7f]"
    )
    if re.search(escapes, body):
        raise ValueError(f"{EXECUTABLE_FILE} contains code that the proof may see differently from Cargo")
    # `Structural` makes `==` on these plain field-by-field types the logical equality.
    body = body.replace("#[derive(Debug, PartialEq, Eq, Clone, Copy)]", "#[derive(Debug, PartialEq, Eq, Clone, Copy, Structural)]")

    def names(parameters: str) -> str:
        return "".join(f"{p.split(':')[0].strip()}, " for p in parameters.split(",") if p.strip())

    def constructor(match: re.Match[str]) -> str:
        parameters = match[1]
        return (
            f"pub fn new({parameters}) -> (result: Self)\n"
            f"    ensures result.inv() && Self::new_spec({names(parameters)}result),\n  {{"
        )

    body, constructors = re.subn(r"pub fn new\(([^)]*)\) -> Self \{", constructor, body)

    def transition(match: re.Match[str]) -> str:
        name, parameters = match.groups()
        return (
            f"pub fn {name}(self{parameters}) -> (result: Result<Self, TransitionError>)\n"
            "    requires self.inv(),\n"
            f"    ensures result matches Ok(next) ==> next.inv() && self.{name}_spec({names(parameters)}next),\n  {{"
        )

    body, transitions = re.subn(
        r"pub fn (\w+)\(self([^)]*)\) -> Result<Self, TransitionError> \{", transition, body
    )
    # The runtime copy of the invariants is only an assertion for the vector tests.
    runtime_check = "pub fn safety_invariants_hold(&self) -> bool {"
    checks = body.count(runtime_check)
    body = body.replace(runtime_check, f"#[verifier::external]\n  {runtime_check}")
    if constructors + transitions + checks != len(re.findall(r"\bfn\b", source)):
        raise ValueError(f"A function in {EXECUTABLE_FILE} has no contract")
    contracts = CONTRACTS_FILE.read_text(encoding="utf-8")
    return f"use vstd::prelude::*;\nverus! {{\n{body}\n{predicates}\n{contracts}\nfn main() {{}}\n}}\n"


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


def verify_baseline(verus_bin: Path, z3_override: Path | None, source: Path, expected: int) -> None:
    proc = run_verus(verus_bin, z3_override, source)
    combined = proc.stdout + "\n" + proc.stderr
    if proc.returncode != 0:
        raise RuntimeError(f"Verus baseline {source.name} failed (exit {proc.returncode}):\n{combined}")
    verified, errors = parse_verus_summary(combined)
    if verified != expected or errors != 0:
        raise RuntimeError(
            f"Unexpected Verus counts for {source.name}: {verified} verified, {errors} errors (expected {expected}, 0)"
        )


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
    executable_src = EXECUTABLE_FILE.read_text(encoding="utf-8")
    manifest = tomllib.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
    # A build script could rewrite the source before cargo compiles it.
    has_build_script = "build" in manifest["package"] or (HERE / "rust/build.rs").exists()
    # A dependency named `std` or `core` replaces the real crate, also its prelude.
    unknown_tables = manifest.keys() - {"package", "dependencies", "dev-dependencies", "test"}
    crates = manifest["dependencies"].keys() | manifest["dev-dependencies"].keys()
    unknown_crates = crates - {"blake2", "bs58", "sha2", "serde_json"}
    # An inherent method in another file would win over a derived one, such as `clone`.
    sources = {path.name for path in CRATE_FILE.parent.rglob("*")}
    other_files = sources != {"lib.rs", "state_machine.rs", "tezos_codec.rs"}
    codec = (CRATE_FILE.parent / "tezos_codec.rs").read_text(encoding="utf-8")
    if (
        CRATE_FILE.read_text(encoding="utf-8") != CRATE_ROOT
        or unknown_tables
        or unknown_crates
        or other_files
        or "state_machine" in codec
        or has_build_script
    ):
        raise ValueError(f"{CRATE_FILE} or {MANIFEST_FILE} may compile another state machine than {EXECUTABLE_FILE}")
    mutation_results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="p3-07-verus-work-") as work_dir:
        work_path = Path(work_dir)
        verus_bin, z3_override = ensure_verus(args.cache_dir, work_path / "tools")

        verify_baseline(verus_bin, z3_override, PROOF_FILE, EXPECTED_VERIFIED_COUNT)
        executable_path = work_path / "executable.rs"
        executable_path.write_text(executable_proof(executable_src), encoding="utf-8")
        verify_baseline(verus_bin, z3_override, executable_path, EXPECTED_EXECUTABLE_COUNT)

        mut_path = work_path / "mutations"
        mut_path.mkdir(parents=True, exist_ok=True)
        cases = [(m, baseline_src, False) for m in MUTATIONS] + [(m, executable_src, True) for m in EXECUTABLE_MUTATIONS]
        for (name, obligation, old, new), source, is_executable in cases:
            if old not in source:
                raise ValueError(f"Mutation {name!r} anchor not found")
            mutated = source.replace(old, new, 1)
            mut_file = mut_path / f"{name}.rs"
            mut_file.write_text(executable_proof(mutated) if is_executable else mutated, encoding="utf-8")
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
        "baseline": {"verified": EXPECTED_VERIFIED_COUNT, "errors": 0},
        "executable_file": "rust/src/state_machine.rs",
        "executable_sha256": sha256_file(EXECUTABLE_FILE),
        "contracts_sha256": sha256_file(CONTRACTS_FILE),
        "executable_baseline": {"verified": EXPECTED_EXECUTABLE_COUNT, "errors": 0},
        "mutations": mutation_results,
    }

    if args.write_evidence:
        EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE_FILE.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {EVIDENCE_FILE}")
    else:
        retained = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        if retained != record:
            raise RuntimeError(
                f"Verus run output differs from retained {EVIDENCE_FILE}.\n"
                f"Run with --write-evidence after reviewing changes."
            )

    print(
        f"Verus {VERUS_VERSION}: proof {EXPECTED_VERIFIED_COUNT} and executable {EXPECTED_EXECUTABLE_COUNT} verified, "
        f"0 errors; {len(mutation_results)}/{len(MUTATIONS) + len(EXECUTABLE_MUTATIONS)} safety mutations rejected."
    )


if __name__ == "__main__":
    main()
