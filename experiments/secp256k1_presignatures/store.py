"""SQLite crash-consumption fixture for single-use secp256k1 presignatures.

The rows are public metadata only. Secret presignature values must remain in memory in the
component under test and must never be written to this database or to a backup.
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

DIGEST_BYTES = 32


@dataclass(frozen=True)
class SigningRequest:
    account: str
    generation: int
    request_id: str
    payload_digest: bytes
    derivation_path: str = "m"

    def valid(self) -> bool:
        return (
            isinstance(self.account, str)
            and bool(self.account)
            and type(self.generation) is int
            and self.generation > 0
            and isinstance(self.request_id, str)
            and bool(self.request_id)
            and isinstance(self.payload_digest, bytes)
            and len(self.payload_digest) == DIGEST_BYTES
            and isinstance(self.derivation_path, str)
            and bool(self.derivation_path)
        )


@dataclass(frozen=True)
class Consumption:
    status: str
    presignature_id: str | None = None


class PresignatureStore:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS account_state (
                account TEXT PRIMARY KEY,
                current_generation INTEGER NOT NULL CHECK(current_generation > 0)
            ) STRICT""")
            db.execute("""CREATE TABLE IF NOT EXISTS presignatures (
                account TEXT NOT NULL,
                generation INTEGER NOT NULL CHECK(generation > 0),
                presignature_id TEXT NOT NULL UNIQUE,
                state TEXT NOT NULL CHECK(state IN ('unused', 'consumed', 'destroyed')),
                request_id TEXT,
                payload_digest BLOB,
                derivation_path TEXT,
                PRIMARY KEY(account, generation, presignature_id),
                CHECK((state = 'consumed') = (request_id IS NOT NULL AND payload_digest IS NOT NULL AND derivation_path IS NOT NULL))
            ) STRICT""")
            db.execute("""CREATE INDEX IF NOT EXISTS presignature_requests
                ON presignatures(account, request_id)""")

    @staticmethod
    def _valid_identity(account: str, generation: int) -> bool:
        return isinstance(account, str) and bool(account) and type(generation) is int and generation > 0

    @staticmethod
    def _begin(db: sqlite3.Connection) -> None:
        db.execute("BEGIN IMMEDIATE")

    @staticmethod
    def _finish(db: sqlite3.Connection, before_commit: Callable[[], None] | None = None) -> None:
        try:
            if before_commit is not None:
                before_commit()
            db.commit()
        except BaseException:
            db.rollback()
            raise

    def activate_generation(self, account: str, generation: int) -> bool:
        """Activate a strictly newer generation and logically destroy older unused inventory."""
        if not self._valid_identity(account, generation):
            return False
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            self._begin(db)
            row = db.execute(
                "SELECT current_generation FROM account_state WHERE account=?", (account,)
            ).fetchone()
            if row and generation <= row[0]:
                db.rollback()
                return False
            db.execute(
                """INSERT INTO account_state VALUES (?, ?)
                ON CONFLICT(account) DO UPDATE SET current_generation=excluded.current_generation""",
                (account, generation),
            )
            db.execute(
                """UPDATE presignatures SET state='destroyed'
                WHERE account=? AND generation < ? AND state='unused'""",
                (account, generation),
            )
            self._finish(db)
            return True

    def register(self, account: str, generation: int, presignature_ids: list[str]) -> str:
        """Register metadata for a batch after its interactive generation protocol succeeds.

        An identifier names one secret forever: it is refused once any account or generation has used it.
        """
        if (
            not self._valid_identity(account, generation)
            or not presignature_ids
            or len(set(presignature_ids)) != len(presignature_ids)
            or not all(isinstance(item, str) and item for item in presignature_ids)
        ):
            return "refused"
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            self._begin(db)
            row = db.execute(
                "SELECT current_generation FROM account_state WHERE account=?", (account,)
            ).fetchone()
            if not row or row[0] != generation:
                db.rollback()
                return "stale_generation"
            markers = ",".join("?" for _ in presignature_ids)
            existing = db.execute(
                f"SELECT 1 FROM presignatures WHERE presignature_id IN ({markers}) LIMIT 1",
                presignature_ids,
            ).fetchone()
            if existing:
                db.rollback()
                return "conflict"
            db.executemany(
                """INSERT INTO presignatures
                (account, generation, presignature_id, state) VALUES (?, ?, ?, 'unused')""",
                [(account, generation, item) for item in presignature_ids],
            )
            self._finish(db)
            return "registered"

    def consume(
        self,
        request: SigningRequest,
        *,
        before_commit: Callable[[], None] | None = None,
    ) -> Consumption:
        """Bind one unused presignature to one exact request in one atomic transaction.

        A committed consumption is final even when the caller crashes before using the secret.
        A retry of the same stable request never receives another presignature because the first
        attempt might already have released a partial signature. `before_commit` is a crash-drill
        hook used only by this experiment's tests.
        """
        if not request.valid():
            return Consumption("refused")
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            self._begin(db)
            row = db.execute(
                "SELECT current_generation FROM account_state WHERE account=?", (request.account,)
            ).fetchone()
            if not row or row[0] != request.generation:
                db.rollback()
                return Consumption("stale_generation")

            prior = db.execute(
                """SELECT payload_digest, derivation_path FROM presignatures
                WHERE account=? AND request_id=? ORDER BY generation DESC LIMIT 1""",
                (request.account, request.request_id),
            ).fetchone()
            if prior:
                db.rollback()
                if tuple(prior) != (request.payload_digest, request.derivation_path):
                    return Consumption("conflict")
                return Consumption("already_used")

            candidate = db.execute(
                """SELECT presignature_id FROM presignatures
                WHERE account=? AND generation=? AND state='unused'
                ORDER BY presignature_id LIMIT 1""",
                (request.account, request.generation),
            ).fetchone()
            if not candidate:
                db.rollback()
                return Consumption("exhausted")
            changed = db.execute(
                """UPDATE presignatures SET state='consumed', request_id=?, payload_digest=?, derivation_path=?
                WHERE account=? AND generation=? AND presignature_id=? AND state='unused'""",
                (
                    request.request_id,
                    request.payload_digest,
                    request.derivation_path,
                    request.account,
                    request.generation,
                    candidate[0],
                ),
            ).rowcount
            if changed != 1:
                db.rollback()
                return Consumption("exhausted")
            self._finish(db, before_commit)
            return Consumption("consumed", candidate[0])

    def destroy_unused(self, account: str) -> int:
        """Logically destroy every unused presignature for a revoked or migrated account."""
        if not isinstance(account, str) or not account:
            return 0
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            self._begin(db)
            changed = db.execute(
                "UPDATE presignatures SET state='destroyed' WHERE account=? AND state='unused'",
                (account,),
            ).rowcount
            self._finish(db)
            return changed

    def counts(self, account: str) -> dict[str, int]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                "SELECT state, COUNT(*) FROM presignatures WHERE account=? GROUP BY state", (account,)
            ).fetchall()
        return {state: count for state, count in rows}
