# Offline secp256k1 threshold signing without key reconstruction

This Linux experiment extends the [EIP-1559 exit drill](README.md) for [issue #29](https://github.com/dvkam/kukai/issues/29). Where `exit_sign` reconstructs the 32-byte private key before signing with `k256`, this drill signs directly with the retained A1 user-held quorum (`device` index 0 and `recovery` index 2) using the pinned CGGMP24 threshold protocol in a fresh offline process without reconstructing the private key.

## Isolation and setup

A setup process (`exit_threshold_fixture prepare`) runs dealerless two-of-three CGGMP24 key generation, three-thread safe-prime generation, and the auxiliary protocol. It writes only the device and recovery `KeyShare` files, an unrelated `foreign_recovery` share (combining an independent DKG core with participant 2's auxiliary info), and the pinned 20-byte account and 65-byte uncompressed public keys with `0600` permissions. The service share (participant 1) is never written to disk. Setup exits and the runner removes the setup directory before launching any signer.

Each signer (`exit_threshold_sign`) starts with an empty environment (`env={}`) and a fresh private working directory containing only `account`, `device`, `recovery` (and `challenge` for challenge mode). It validates participant indices 0 and 2, the two-of-three threshold, shared public key agreement, the pinned Ethereum account address, and matching auxiliary data for both signing roles, then executes CGGMP24 threshold signing without importing or calling `reconstruct_secret_key`.

## Independent verification

A separate verification step receives only the signed output, pinned account, and uncompressed public key (never any private share):

1. **Alloy and `k256`** (`exit_threshold_fixture verify-tx` / `verify-challenge`): decodes the EIP-1559 envelope, checks all fixture fields and signer recovery, checks low-S canonical ECDSA for the challenge, and rejects changed value, changed chain ID, appended trailing bytes, and a flipped-bit challenge.
2. **Independent pure-Python + OpenSSL 3** (`openssl_verify.py`): independently verifies Ethereum Keccak-256 against the `""` and `"abc"` test vectors, decodes the EIP-1559 RLP payload, derives the 20-byte account address from the uncompressed public key, encodes the secp256k1 `SubjectPublicKeyInfo` and ASN.1 DER signature, verifies the prehash digest with system `openssl pkeyutl -verify`, and recovers the sender from `y_parity`, `r` and `s` in pure Python, because OpenSSL ignores the parity that decides the sender. It rejects a tampered digest, a tampered signature, a tampered challenge, and an unrelated public key (`foreign_public`).

| Case | Expected and observed outcome |
| --- | --- |
| Domain-separated 32-byte challenge (`kukai-exit-challenge-v1:secp256k1:`) | Fresh offline threshold signer emits a 64-byte low-S signature; `k256` and OpenSSL 3 verify and reject tampered challenge or wrong public key. |
| Ethereum EIP-1559 fixture (chain ID 1) | Fresh offline threshold signer emits a typed envelope; Alloy, `k256`, and OpenSSL 3 verify and reject changed value, chain ID, trailing byte, tampered digest/signature, or wrong key. |
| Base EIP-1559 fixture (chain ID 8453) | Same verification and tamper rejections for chain ID 8453. |
| `device_only` or `recovery_only` | Signer refuses without emitting output. |
| `swapped_roles` or `duplicated_device` | Signer refuses the unexpected participant role without emitting output. |
| `wrong_account` or `foreign_recovery` | Signer refuses the mismatched account or shared public key without emitting output. |
| `truncated_recovery` or `tampered_aux` (`s = hat_N`) | Signer refuses the invalid `KeyShare` without emitting output. |
| `mismatched_aux` (`s = t`, a valid share whose auxiliary data differs from the device share) | Signer refuses before signing. Without this check the in-process simulator waits forever for the party that aborted. |
| `wrong_challenge_length` (31 bytes) | Signer refuses the malformed challenge without emitting output. |

## Boundaries

This drill proves offline secp256k1 threshold signing without key reconstruction and independent OpenSSL 3 verification inside a private Linux network namespace (loopback only, unreachable external IPv4 route). Setup holds all three shares and the signer holds both retained shares in one process, connected by the in-memory simulator, so either process could compute the key even though neither does. The drill cannot observe that from outside; the evidence is the signer source. Signing between two devices is not exercised. The processes still share the host kernel and filesystem. Synthetic backup files are plaintext in private temporary directories and are deleted before a normal exit; a killed runner leaves them behind. CGGMP24 has no production proactive refresh in this pinned crate, so `foreign_recovery` comes from an independent DKG rather than a refresh. On-chain EVM state execution, real fee funding, ERC-20/NFT transfers and approval revocations, encrypted backup custody, and clean-machine portability remain open under issue #29 and gate G3.

## Replay

Build with Rust 1.100.0, then run inside a private Linux network namespace with Python 3.12, util-linux, and OpenSSL 3:

```sh
cargo +1.100.0 build --release --locked --examples --manifest-path experiments/secp256k1-signing/Cargo.toml
parent_net=$(stat -Lc %i /proc/self/ns/net)
unshare --user --map-root-user --net -- python3 experiments/secp256k1-signing/exit/check_threshold.py \
  experiments/secp256k1-signing/target/release/examples --parent-net-inode "$parent_net"
```

Pass `--unisolated-smoke` instead of `--parent-net-inode "$parent_net"` on hosts that disallow unprivileged user namespaces; the output labels that mode as unisolated.

## Recorded run

The 25 December 2026 Linux x86_64 private-namespace run with CGGMP24 0.7.0 (`OpenSSL 3.5.5 27 Jan 2026`) passed all three threshold-signing cases (`sign_challenge_ms`: 3429, `sign_chain_1_ms`: 3246, `sign_chain_8453_ms`: 3125 after 204690 ms setup, on a host shared with other jobs) and all ten signer refusal controls (including `mismatched_aux`) with `interfaces: ["lo"]` and `external_ipv4_route: "unreachable"`. [Namespace run output](evidence/threshold-namespace-run.json)
