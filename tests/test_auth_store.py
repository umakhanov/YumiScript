"""Revocable Mini App tokens and one-time initData (negative tests for each weakness the old stateless design had)."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import unittest

from yumiscript_core.apps_telegram import (check_session, revoke_session, revoke_user_sessions, session_token, sign_init_data,
                                      verify_init_data)
from yumiscript_core.auth_store import AuthStore
from yumiscript_core.frontend import YumiScriptError
from test_workflow import CLI

BOT = "123456:TEST_TOKEN_NOT_REAL"
SECRET = "0123456789abcdef0123"


class StoreCases:
    def make(self):
        raise NotImplementedError

    def test_a_valid_token_works_until_it_is_revoked_and_then_never_again(self):
        store = self.make()
        mine, other = session_token(SECRET, 7), session_token(SECRET, 7)
        self.assertEqual(check_session(SECRET, mine, store), 7)
        self.assertTrue(revoke_session(SECRET, store, mine))
        with self.assertRaises(YumiScriptError):
            check_session(SECRET, mine, store)
        self.assertEqual(check_session(SECRET, other, store), 7)  # a second device keeps working
        self.assertEqual(check_session(SECRET, mine), 7)  # without a store nothing can be known: documented, not hidden

    def test_revoking_garbage_or_a_forged_token_does_nothing(self):
        store = self.make()
        good = session_token(SECRET, 7)
        for bad in ("", "garbage", good[:-1] + ("0" if good[-1] != "0" else "1"), good.replace("v2.7", "v2.8", 1)):
            self.assertFalse(revoke_session(SECRET, store, bad))
        self.assertEqual(check_session(SECRET, good, store), 7)
        self.assertFalse(revoke_session("another-secret-0123456789", store, good))  # token from a different secret

    def test_ending_all_sessions_of_a_user_spares_other_users_and_later_logins(self):
        store = self.make()
        old_a, old_b, stranger = session_token(SECRET, 7), session_token(SECRET, 7), session_token(SECRET, 8)
        revoke_user_sessions(store, 7)
        fresh = session_token(SECRET, 7)  # issued in the same request, right after the revocation
        for token in (old_a, old_b):
            with self.assertRaises(YumiScriptError):
                check_session(SECRET, token, store)
        self.assertEqual(check_session(SECRET, fresh, store), 7)
        self.assertEqual(check_session(SECRET, stranger, store), 8)

    def test_old_v1_tokens_cannot_be_revoked_so_a_store_refuses_them(self):
        import hashlib
        import hmac
        from yumiscript_core.apps_telegram import _session_key
        body = f"v1.7.{int(time.time()) + 600}"
        v1 = body + "." + hmac.new(_session_key(SECRET), body.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(check_session(SECRET, v1), 7)  # still valid for projects that have no store (compatibility)
        with self.assertRaises(YumiScriptError):
            check_session(SECRET, v1, self.make())
        with self.assertRaises(YumiScriptError):
            revoke_session(SECRET, self.make(), v1)

    def test_init_data_works_once_and_a_captured_copy_is_refused(self):
        store = self.make()
        signed = sign_init_data(BOT, {"id": 7, "first_name": "Ann"})
        self.assertEqual(verify_init_data(signed, BOT, 60, store)["user"]["id"], 7)
        with self.assertRaises(YumiScriptError) as caught:
            verify_init_data(signed, BOT, 60, store)
        self.assertIn("already used", str(caught.exception))
        again = sign_init_data(BOT, {"id": 7, "first_name": "Ann"}, extra={"query_id": "fresh"})  # reopening the app gives new data
        self.assertEqual(verify_init_data(again, BOT, 60, store)["user"]["id"], 7)

    def test_failed_verification_does_not_use_up_the_data_or_fill_the_store(self):
        store = self.make()
        signed = sign_init_data(BOT, {"id": 7})
        for bad in (signed + "0", signed.replace("hash=", "hash=0"), "garbage"):
            with self.assertRaises(YumiScriptError):
                verify_init_data(bad, BOT, 60, store)
        stale = sign_init_data(BOT, {"id": 7}, auth_date=int(time.time()) - 500)
        with self.assertRaises(YumiScriptError):
            verify_init_data(stale, BOT, 60, store)
        self.assertEqual(verify_init_data(signed, BOT, 60, store)["user"]["id"], 7)  # the genuine one still works once
        if getattr(store, "path", None) is None:
            self.assertEqual(len(store.used), 1)

    def test_parallel_replays_let_exactly_one_through(self):
        store = self.make()
        signed = sign_init_data(BOT, {"id": 7})

        def attempt(_):
            try:
                verify_init_data(signed, BOT, 60, store)
                return True
            except YumiScriptError:
                return False
        with ThreadPoolExecutor(16) as pool:
            self.assertEqual(sum(pool.map(attempt, range(32))), 1)

    def test_a_store_of_the_wrong_kind_is_rejected(self):
        signed = sign_init_data(BOT, {"id": 7})
        for wrong in ({}, "store", 5):
            with self.assertRaises(YumiScriptError):
                verify_init_data(signed, BOT, 60, wrong)
            with self.assertRaises(YumiScriptError):
                check_session(SECRET, session_token(SECRET, 7), wrong)


class MemoryStore(StoreCases, unittest.TestCase):
    def make(self):
        return AuthStore()

    def test_memory_forgets_expired_entries_but_fails_closed_when_full_of_valid_ones(self):
        store = AuthStore(limit=4)
        now = time.time()
        for number in range(2):
            self.assertTrue(store.claim_once(f"old{number}", now - 1))  # already expired
        for number in range(2):
            self.assertTrue(store.claim_once(f"live{number}", now + 600))
        self.assertTrue(store.claim_once("fresh", now + 600))  # expired entries were dropped to make room
        self.assertTrue(store.claim_once("fresh2", now + 600))
        with self.assertRaises(YumiScriptError):  # now everything is still valid: refuse rather than forget a used value
            store.claim_once("overflow", now + 600)
        self.assertFalse(store.claim_once("live0", now + 600))  # and nothing that was used became usable again


class SqliteStore(StoreCases, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = os.path.join(temp.name, "auth.sqlite")

    def make(self):
        return AuthStore(self.path)

    def test_revocations_and_used_data_survive_a_restart_and_are_shared_between_processes(self):
        first = AuthStore(self.path)
        token = session_token(SECRET, 7)
        revoke_session(SECRET, first, token)
        signed = sign_init_data(BOT, {"id": 7})
        verify_init_data(signed, BOT, 60, first)
        revoke_user_sessions(first, 9)
        second = AuthStore(self.path)  # "restart" / another worker
        with self.assertRaises(YumiScriptError):
            check_session(SECRET, token, second)
        with self.assertRaises(YumiScriptError):
            verify_init_data(signed, BOT, 60, second)
        self.assertEqual(check_session(SECRET, session_token(SECRET, 9), second), 9)  # user 9's cut-off only hit older tokens

    def test_file_is_private(self):
        AuthStore(self.path)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_expired_entries_are_removed_from_the_file(self):
        store = AuthStore(self.path)
        store.claim_once("gone", time.time() - 1)
        store.claim_once("kept", time.time() + 600)
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT key FROM auth_replay")], ["kept"])

    def test_bad_constructor_arguments(self):
        for bad in ("", 5, ["x"]):
            with self.assertRaises(YumiScriptError):
                AuthStore(bad)


class FromYumiScript(unittest.TestCase):
    def test_the_functions_are_available_in_the_language(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "t.yus"
            script.write_text('''import std.telegram as tg
let store = tg.auth_store(null)
let token = tg.session_token("0123456789abcdef0123", 7, 60)
print(tg.check_session("0123456789abcdef0123", token, store))
tg.revoke_session("0123456789abcdef0123", store, token)
var refused = false
try { tg.check_session("0123456789abcdef0123", token, store) } catch e { refused = true }
print(refused)
let signed = tg.sign_init_data("123456:TEST_TOKEN_NOT_REAL", {"id": 7})
tg.verify_init_data(signed, "123456:TEST_TOKEN_NOT_REAL", 60, store)
var replayed = false
try { tg.verify_init_data(signed, "123456:TEST_TOKEN_NOT_REAL", 60, store) } catch e { replayed = true }
print(replayed)
tg.revoke_user_sessions(store, 7)
''', encoding="utf-8")
            for extra in ((), ("--vm",)):
                result = subprocess.run([*CLI, "run", *extra, "t.yus"], cwd=temp, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.stdout.split(), ["7", "true", "true"], (extra, result.stdout, result.stderr))


if __name__ == "__main__":
    unittest.main()
