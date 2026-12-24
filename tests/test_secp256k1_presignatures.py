import multiprocessing
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier

from experiments.secp256k1_presignatures.store import PresignatureStore, SigningRequest


def crash_inside_consume(path, request):
    store = PresignatureStore(path)
    assert store.activate_generation(request.account, request.generation)
    assert store.register(request.account, request.generation, ["presig-rollback"]) == "registered"

    def stop_before_commit():
        os._exit(18)

    store.consume(request, before_commit=stop_before_commit)
    os._exit(19)


def crash_after_consume_commit(path, request):
    store = PresignatureStore(path)
    assert store.activate_generation(request.account, request.generation)
    assert store.register(request.account, request.generation, ["presig-burned"]) == "registered"
    result = store.consume(request)
    if result.status != "consumed" or result.presignature_id != "presig-burned":
        os._exit(20)
    os._exit(17)


class Secp256k1PresignatureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "presignatures.sqlite"
        self.store = PresignatureStore(self.path)
        self.digest = b"a" * 32
        self.other_digest = b"b" * 32
        self.request = SigningRequest("account-A", 1, "request-1", self.digest)
        self.assertTrue(self.store.activate_generation("account-A", 1))

    def test_identifier_cannot_return_under_a_new_generation_or_account(self):
        self.assertEqual(self.store.register("account-A", 1, ["used", "destroyed"]), "registered")
        self.assertEqual(self.store.consume(replace(self.request, request_id="r")).status, "consumed")
        self.assertTrue(self.store.activate_generation("account-A", 2))
        self.assertTrue(self.store.activate_generation("account-B", 1))
        for account, generation in (("account-A", 2), ("account-B", 1)):
            for identifier in ("used", "destroyed"):
                with self.subTest(account=account, identifier=identifier):
                    self.assertEqual(self.store.register(account, generation, [identifier]), "conflict")

    def test_concurrent_requests_consume_at_most_one_presignature(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1"]), "registered")
        barrier = Barrier(2)
        second = replace(self.request, request_id="request-2", payload_digest=self.other_digest)

        def consume(request):
            barrier.wait(timeout=5)
            return self.store.consume(request).status

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(consume, [self.request, second]))
        self.assertCountEqual(results, ["consumed", "exhausted"])
        self.assertEqual(self.store.counts("account-A"), {"consumed": 1})

    def test_concurrent_duplicates_of_one_request_have_one_winner(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1", "presig-2"]), "registered")
        barrier = Barrier(2)

        def consume():
            barrier.wait(timeout=5)
            return self.store.consume(self.request).status

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(consume) for _ in range(2)]
            results = [future.result() for future in futures]
        self.assertCountEqual(results, ["consumed", "already_used"])
        self.assertEqual(self.store.counts("account-A"), {"consumed": 1, "unused": 1})

    def test_replayed_and_changed_requests_never_receive_a_second_presignature(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1", "presig-2"]), "registered")
        first = self.store.consume(self.request)
        self.assertEqual(first.status, "consumed")
        self.assertEqual(first.presignature_id, "presig-1")
        self.assertEqual(self.store.consume(self.request).status, "already_used")
        changed = replace(self.request, payload_digest=self.other_digest)
        self.assertEqual(self.store.consume(changed).status, "conflict")
        changed_path = replace(self.request, derivation_path="m/44'/60'/0'/0/1")
        self.assertEqual(self.store.consume(changed_path).status, "conflict")
        self.assertEqual(self.store.counts("account-A"), {"consumed": 1, "unused": 1})

    def test_replay_detection_survives_generation_replacement(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1"]), "registered")
        self.assertEqual(self.store.consume(self.request).status, "consumed")
        self.assertTrue(self.store.activate_generation("account-A", 2))
        self.assertEqual(self.store.register("account-A", 2, ["presig-2"]), "registered")
        replay = replace(self.request, generation=2)
        self.assertEqual(self.store.consume(replay).status, "already_used")
        changed = replace(replay, payload_digest=self.other_digest)
        self.assertEqual(self.store.consume(changed).status, "conflict")
        self.assertEqual(self.store.counts("account-A"), {"consumed": 1, "unused": 1})

    def test_crash_inside_consumption_rolls_back_and_allows_one_retry(self):
        path = self.path.with_name("crash-inside.sqlite")
        worker = multiprocessing.get_context("spawn").Process(
            target=crash_inside_consume, args=(path, self.request)
        )
        worker.start()
        worker.join(timeout=10)
        self.assertEqual(worker.exitcode, 18)

        reopened = PresignatureStore(path)
        self.assertEqual(reopened.counts("account-A"), {"unused": 1})
        result = reopened.consume(self.request)
        self.assertEqual(result.status, "consumed")
        self.assertEqual(result.presignature_id, "presig-rollback")
        self.assertEqual(reopened.consume(self.request).status, "already_used")

    def test_crash_after_consumption_commit_burns_the_presignature(self):
        path = self.path.with_name("crash-after.sqlite")
        worker = multiprocessing.get_context("spawn").Process(
            target=crash_after_consume_commit, args=(path, self.request)
        )
        worker.start()
        worker.join(timeout=10)
        self.assertEqual(worker.exitcode, 17)

        reopened = PresignatureStore(path)
        self.assertEqual(reopened.counts("account-A"), {"consumed": 1})
        self.assertEqual(reopened.consume(self.request).status, "already_used")
        second = replace(self.request, request_id="request-2", payload_digest=self.other_digest)
        self.assertEqual(reopened.consume(second).status, "exhausted")

    def test_two_restores_strictly_increase_generation_and_reject_earlier_state(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1"]), "registered")
        self.assertTrue(self.store.activate_generation("account-A", 2))
        self.assertTrue(self.store.activate_generation("account-A", 3))
        self.assertFalse(self.store.activate_generation("account-A", 3))
        self.assertFalse(self.store.activate_generation("account-A", 2))

        for generation in (1, 2):
            stale = replace(self.request, generation=generation, request_id=f"stale-{generation}")
            self.assertEqual(self.store.consume(stale).status, "stale_generation")
        self.assertEqual(self.store.register("account-A", 2, ["presig-2"]), "stale_generation")
        self.assertEqual(self.store.register("account-A", 3, ["presig-3"]), "registered")
        current = replace(self.request, generation=3)
        self.assertEqual(self.store.consume(current).status, "consumed")
        self.assertEqual(self.store.counts("account-A"), {"destroyed": 1, "consumed": 1})

    def test_destroyed_inventory_cannot_be_consumed_after_restart(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1", "presig-2"]), "registered")
        self.assertEqual(self.store.destroy_unused("account-A"), 2)
        self.assertEqual(PresignatureStore(self.path).consume(self.request).status, "exhausted")
        self.assertEqual(self.store.counts("account-A"), {"destroyed": 2})

    def test_registration_rejects_duplicates_conflicts_and_stale_generations(self):
        self.assertEqual(self.store.register("account-A", 1, []), "refused")
        self.assertEqual(self.store.register("account-A", 1, ["presig-1", "presig-1"]), "refused")
        self.assertEqual(self.store.register("account-A", 2, ["presig-2"]), "stale_generation")
        self.assertEqual(self.store.register("account-A", 1, ["presig-1"]), "registered")
        self.assertEqual(self.store.register("account-A", 1, ["presig-1"]), "conflict")
        self.assertEqual(self.store.counts("account-A"), {"unused": 1})

    def test_malformed_requests_and_identities_are_refused(self):
        self.assertEqual(self.store.register("account-A", 1, ["presig-1"]), "registered")
        invalid = [
            replace(self.request, account=""),
            replace(self.request, generation=0),
            replace(self.request, generation=True),
            replace(self.request, request_id=""),
            replace(self.request, payload_digest=b"short"),
            replace(self.request, derivation_path=""),
        ]
        for request in invalid:
            self.assertEqual(self.store.consume(request).status, "refused")
        self.assertFalse(self.store.activate_generation("", 2))
        self.assertFalse(self.store.activate_generation("account-A", True))
        self.assertEqual(self.store.counts("account-A"), {"unused": 1})


if __name__ == "__main__":
    unittest.main()
