# secp256k1 presignature single-use policy

Can an honest signing service keep CGGMP24 presignatures single-use through retries, concurrent workers, crashes, revocation and backup restoration? This SQLite fixture exercises the state transitions for [issue #15](https://github.com/dvkam/kukai/issues/15) and the RESTORE/CUTOFF cases in the [shared experiment cases](../../docs/program/threat-model/cases.md). Owner: dvkam.

The fixture stores only public metadata: synthetic account, generation, presignature and request identifiers, a 32-byte payload digest, a derivation-path identifier and the consumption state. It never stores a key share, nonce, presignature, partial signature, plaintext backup or protocol message. Secret presignature values belong in volatile memory in the component under test. This experiment therefore tests the required consumption semantics, not memory erasure or the cryptographic primitive.

A signing request supplies the account, device generation, stable request identifier, exact payload digest and derivation path. The pinned secp256k1 experiment disables HD derivation, so the fixture's default `m` value is the fixed root-path marker rather than a child derivation. Consumption binds one unused presignature for the current generation to that exact request in one `BEGIN IMMEDIATE` SQLite transaction. The update is final once committed. A worker that crashes after the commit but before using the secret burns the presignature: availability is lost, but a retry cannot create a second signature because the first attempt might already have released a partial signature. A crash before the commit rolls back and permits one retry of the unchanged request. A changed payload or derivation path conflicts rather than consuming another presignature.

Device generations strictly increase. Activation logically destroys unused presignatures from older generations. The service rejects consumption and registration for every earlier generation. Presignature identifiers are globally unique across the whole store: an identifier names one secret forever, so once any account or generation has registered it, no account or generation can register it again, whether the row is unused, consumed or destroyed. Identifiers are compared byte for byte, so callers must generate them in a single canonical form: the same hex identifier in upper case, with a `0x` prefix or with surrounding whitespace is a different identifier to the store. Revocation can destroy all unused inventory, but destruction alone does not stop new stock from being registered into the same generation; a service that revokes because it suspects compromise must also activate a new generation. The erased secret bytes and any physical deletion guarantee remain assumptions; the fixture demonstrates logical deletion only.

| Case | Expected and observed | Status and evidence |
| --- | --- | --- |
| Concurrent different requests | At most one worker consumes the only unused presignature; the loser sees exhaustion. | Passed · [test output](evidence/tests.txt) |
| Concurrent duplicates of one stable request | Exactly one worker wins. The loser sees the prior consumption, and the second inventory item remains unused. | Passed · [test output](evidence/tests.txt) |
| Replay and changed binding | A retry never receives another presignature. A changed payload digest or derivation path conflicts. Replay detection survives generation replacement. | Passed · [test output](evidence/tests.txt) |
| Crash before consumption commit | The transaction rolls back. Reopening the database leaves the item unused, and one unchanged retry consumes it once. | Passed · [test output](evidence/tests.txt) |
| Crash after consumption commit | Reopening preserves the consumed item. The same request is already used and a different request cannot consume it. | Passed · [test output](evidence/tests.txt) |
| Two restorations | Generations 1, 2 and 3 are strictly ordered. Earlier generations cannot register or consume, and generation replacement destroys unused older inventory. | Passed · [test output](evidence/tests.txt) |
| Revocation | Logically destroyed inventory remains unusable after restart. | Passed · [test output](evidence/tests.txt) |
| Malformed requests and duplicate registration | Invalid identities, digests, paths, duplicate input identifiers, repeated registration and stale registration are refused or conflict without state changes. | Passed · [test output](evidence/tests.txt) |
| Identifier reuse across generations or accounts | A consumed or destroyed identifier cannot be registered again under a newer generation or a different account. | Passed · [test output](evidence/tests.txt) |
| Service-database rollback, distributed storage, power loss and memory erasure | A rollback of the service database itself could resurrect a consumed row. Multi-region storage, power-loss durability and physical erasure need separate evidence. | Unrun |

Run from the repository root with Python 3.12 and SQLite 3.37 or later. No network or funded accounts are needed.

```sh
python -m unittest tests.test_secp256k1_presignatures -v
```

The [run record](evidence/run.json) pins the source and test output digest. The fixture does not choose production assets, custody or storage technology. A production implementation also needs authenticated transport, malicious-participant tests, protocol release cutoffs, physical erasure evidence and independent review.
