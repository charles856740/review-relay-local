import copy
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import review_relay as relay

H = "a" * 40
B = "b" * 40
M = "c" * 40
SCRIPT = pathlib.Path(relay.__file__).resolve()


def observe(data, **changes):
    args = dict(task="DEMO-1", repo="example/demo", pr=7, branch="demo/review",
                head=H, base=B, merge_base=M, author="writer", reviewer="checker",
                authorization="owner-approved-demo")
    args.update(changes)
    return relay.observe(data, **args)


def claim(data, **changes):
    args = dict(task="DEMO-1", reviewer="checker", head=H, base=B)
    args.update(changes)
    return relay.claim(data, **args)


def record(data, lease, **changes):
    args = dict(task="DEMO-1", reviewer="checker", lease=lease, head=H, base=B,
                verdict="PASS", evidence="test-report-001")
    args.update(changes)
    return relay.record(data, **args)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.ledger = relay.empty()
        observe(self.ledger)

    def test_duplicate_observe_unchanged(self):
        before = copy.deepcopy(self.ledger)
        self.assertEqual(observe(self.ledger)["status"], "UNCHANGED")
        self.assertEqual(self.ledger, before)

    def test_same_author_reviewer_rejected_casefold(self):
        with self.assertRaises(relay.RelayError):
            observe(relay.empty(), author="Writer", reviewer="writer")

    def test_invalid_git_ref_rejected(self):
        with self.assertRaises(relay.RelayError):
            observe(relay.empty(), head="abc")

    def test_duplicate_task_ownership(self):
        with self.assertRaises(relay.RelayError):
            observe(self.ledger, task="DEMO-2")

    def test_immutable_owner(self):
        with self.assertRaises(relay.RelayError):
            observe(self.ledger, reviewer="someone else")

    def test_same_key_wrong_merge_base(self):
        with self.assertRaises(relay.RelayError):
            observe(self.ledger, merge_base="d" * 40)

    def test_only_one_claim(self):
        claim(self.ledger)
        with self.assertRaises(relay.RelayError):
            claim(self.ledger)

    def test_wrong_reviewer_cannot_claim(self):
        with self.assertRaises(relay.RelayError):
            claim(self.ledger, reviewer="writer")

    def test_status_is_not_execution_evidence(self):
        token = claim(self.ledger)["lease"]
        out = relay.status(self.ledger)
        self.assertIn("UNKNOWN", out["execution_evidence"])
        self.assertNotIn(token, json.dumps(out))
        self.assertEqual(self.ledger["tasks"]["DEMO-1"]["lease"]["id"], token)

    def test_checkpoint_release_resume(self):
        token = claim(self.ledger)["lease"]
        relay.checkpoint(self.ledger, task="DEMO-1", reviewer="checker", lease=token,
                         head=H, base=B, reference="checkpoint-1")
        relay.release(self.ledger, task="DEMO-1", reviewer="checker", lease=token,
                      head=H, base=B, reason="worker stopped", blocked=False)
        self.assertEqual(len(self.ledger["tasks"]["DEMO-1"]["reviews"]), 0)
        resumed = claim(self.ledger)
        self.assertEqual(resumed["checkpoint"], "checkpoint-1")
        self.assertNotEqual(token, resumed["lease"])
        with self.assertRaises(relay.RelayError):
            record(self.ledger, token)

    def test_active_lease_blocks_head_change(self):
        claim(self.ledger)
        with self.assertRaises(relay.RelayError):
            observe(self.ledger, head="d" * 40)

    def test_wrong_sha_or_token_rejected(self):
        token = claim(self.ledger)["lease"]
        with self.assertRaises(relay.RelayError):
            record(self.ledger, token, base="d" * 40)
        with self.assertRaises(relay.RelayError):
            record(self.ledger, "0" * 32)
        self.assertEqual(len(self.ledger["tasks"]["DEMO-1"]["reviews"]), 0)

    def test_exact_review_deduplicates(self):
        token = claim(self.ledger)["lease"]
        record(self.ledger, token)
        before = copy.deepcopy(self.ledger)
        self.assertEqual(record(self.ledger, token)["status"], "ALREADY_REVIEWED")
        with self.assertRaises(relay.RelayError):
            record(self.ledger, token, verdict="FAIL")
        self.assertEqual(self.ledger, before)

    def test_base_drift_is_distinct(self):
        record(self.ledger, claim(self.ledger)["lease"])
        result = observe(self.ledger, base="e" * 40)
        self.assertEqual(result["status"], "PENDING")
        with self.assertRaises(relay.RelayError):
            claim(self.ledger)
        tok = claim(self.ledger, base="e" * 40)["lease"]
        self.assertEqual(record(self.ledger, tok, base="e" * 40)["round"], 2)

    def test_return_to_old_review_dedup(self):
        record(self.ledger, claim(self.ledger)["lease"])
        observe(self.ledger, head="d" * 40)
        self.assertEqual(observe(self.ledger)["status"], "ALREADY_REVIEWED")
        self.assertEqual(len(self.ledger["tasks"]["DEMO-1"]["reviews"]), 1)

    def test_completed_cap_only(self):
        for i, head in enumerate((H, "d" * 40, "e" * 40), 1):
            observe(self.ledger, head=head)
            token = claim(self.ledger, head=head)["lease"]
            self.assertEqual(record(self.ledger, token, head=head)["round"], i)
        self.assertEqual(observe(self.ledger, head="f" * 40)["status"], "BLOCKED")
        with self.assertRaises(relay.RelayError):
            relay.unblock(self.ledger, task="DEMO-1", head="f" * 40, base=B,
                          authorization="manual")
        self.assertEqual(len(self.ledger["tasks"]["DEMO-1"]["reviews"]), 3)

    def test_blocked_owner_must_authorize_unblock(self):
        token = claim(self.ledger)["lease"]
        relay.release(self.ledger, task="DEMO-1", reviewer="checker", lease=token,
                      head=H, base=B, reason="dependency pending", blocked=True)
        with self.assertRaises(relay.RelayError):
            claim(self.ledger)
        relay.unblock(self.ledger, task="DEMO-1", head=H, base=B, authorization="decision-002")
        self.assertEqual(claim(self.ledger)["status"], "ACCEPTED")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.filename = pathlib.Path(self.temp.name, "queue.json")
        self.store = relay.Store(self.filename)
        self.store.init()

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--store", str(self.filename), *args],
                              capture_output=True, text=True, timeout=10)

    def test_unchanged_revision_and_cas(self):
        self.store.mutate(observe, expected_revision=0)
        self.assertEqual(self.store.mutate(observe)["revision"], 1)
        before = self.filename.read_bytes()
        with self.assertRaises(relay.RelayError):
            self.store.mutate(observe, expected_revision=0)
        self.assertEqual(self.filename.read_bytes(), before)

    def test_locked_writer_fails_closed(self):
        with self.store.lock():
            before = self.filename.read_bytes()
            with self.assertRaises(relay.RelayError):
                self.store.mutate(observe)
            self.assertEqual(self.filename.read_bytes(), before)

    def test_failed_operation_does_not_write(self):
        before = self.filename.read_bytes()
        with self.assertRaises(relay.RelayError):
            self.store.mutate(lambda d: observe(d, reviewer="writer"))
        self.assertEqual(self.filename.read_bytes(), before)
        self.assertFalse(self.store.lock_path.exists())

    def test_corruption_is_not_overwritten(self):
        self.filename.write_text("{broken", encoding="utf-8")
        before = self.filename.read_bytes()
        with self.assertRaises(relay.RelayError):
            self.store.mutate(observe)
        self.assertEqual(self.filename.read_bytes(), before)

    def test_symlink_denied(self):
        target = pathlib.Path(self.temp.name, "target.json")
        self.filename.rename(target)
        try:
            self.filename.symlink_to(target)
        except OSError:
            self.skipTest("symlink operation unavailable")
        before = target.read_bytes()
        with self.assertRaises(relay.RelayError):
            self.store.mutate(observe)
        self.assertEqual(target.read_bytes(), before)

    def test_concurrent_cli_claims_only_one(self):
        self.store.mutate(observe)
        cmd = [sys.executable, str(SCRIPT), "--store", str(self.filename), "claim",
               "--task", "DEMO-1", "--head", H, "--base", B, "--reviewer", "checker"]
        a = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        b = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            a.communicate(timeout=10)
            b.communicate(timeout=10)
        finally:
            for p in (a, b):
                if p.poll() is None:
                    p.kill()
                    p.communicate()
        self.assertEqual(sorted((a.returncode, b.returncode)), [0, 2])
        self.assertEqual(self.store.read()["revision"], 2)
        self.assertEqual(self.store.read()["tasks"]["DEMO-1"]["state"], "ACCEPTED")

    def test_cli_end_to_end(self):
        observed = self.cli("observe", "--task", "DEMO-1", "--repo", "example/demo",
                            "--pr", "7", "--branch", "demo/review", "--head", H, "--base", B,
                            "--merge-base", M, "--author", "writer", "--reviewer", "checker",
                            "--authorization", "owner-approved-demo")
        self.assertEqual(observed.returncode, 0, observed.stderr)
        claimed = self.cli("claim", "--task", "DEMO-1", "--reviewer", "checker", "--head", H, "--base", B)
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        token = json.loads(claimed.stdout)["lease"]
        completed = self.cli("record", "--task", "DEMO-1", "--reviewer", "checker", "--head", H,
                             "--base", B, "--lease", token, "--verdict", "PASS", "--evidence", "demo-report")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(self.cli("status").stdout)
        self.assertEqual(result["tasks"]["DEMO-1"]["rounds_completed"], 1)
        self.assertEqual(result["revision"], 3)


if __name__ == "__main__":
    unittest.main()
