"""Server-side revocation and replay memory for signed Mini App tokens and initData.

Signed tokens are stateless, so on their own they cannot be taken back. This store remembers, until they would
expire anyway: revoked token ids, "everything issued to user X before time T is revoked" cut-offs, and the hashes
of initData that were already used. Kept in memory (lost on restart) or in a SQLite file (survives restarts and is
shared by several processes). Fails closed: when the in-memory table is full of still-valid entries, new claims are
refused instead of old ones being forgotten.
"""
from contextlib import closing
import os
import sqlite3
import threading
import time

from .frontend import YumiScriptError

MEMORY_LIMIT = 200_000
CUTOFF_KEEP = 31 * 86400  # longer than the longest token lifetime (30 days)


_stamp_lock, _stamp_last = threading.Lock(), 0


def stamp():
    """Microseconds since the epoch, strictly increasing inside this process, so "issued before the revocation"
    is never ambiguous (revoke other sessions, then issue a fresh token in the same request)."""
    global _stamp_last
    with _stamp_lock:
        _stamp_last = max(_stamp_last + 1, int(time.time() * 1_000_000))
        return _stamp_last


class AuthStore:
    def __init__(self, path=None, limit=MEMORY_LIMIT):
        if path is not None and (not isinstance(path, str) or not path):
            raise YumiScriptError("auth_store expects a file path or null")
        self.path, self.limit, self.lock = path, limit, threading.Lock()
        self.tokens, self.cutoffs, self.used = {}, {}, {}
        if path is not None:
            with self.connect() as db:
                db.execute("CREATE TABLE IF NOT EXISTS auth_revoked (jti TEXT PRIMARY KEY, until REAL)")
                db.execute("CREATE TABLE IF NOT EXISTS auth_cutoff (user INTEGER PRIMARY KEY, before INTEGER, at REAL)")
                db.execute("CREATE TABLE IF NOT EXISTS auth_replay (key TEXT PRIMARY KEY, until REAL)")
            if os.name == "posix":
                os.chmod(path, 0o600)

    def connect(self):
        class Connection:
            def __enter__(inner):
                try:
                    inner.db = sqlite3.connect(self.path, timeout=5)
                    inner.db.execute("PRAGMA busy_timeout=5000")
                except sqlite3.Error:
                    raise YumiScriptError("auth store database operation failed") from None
                return inner.db

            def __exit__(inner, kind, error, trace):
                try:
                    if kind is None:
                        inner.db.commit()
                    else:
                        inner.db.rollback()
                finally:
                    inner.db.close()
                if kind is not None and issubclass(kind, sqlite3.Error):
                    raise YumiScriptError("auth store database operation failed") from None
                return False
        return Connection()

    # -- revocation
    def revoke_token(self, jti, until):
        """Refuse this token id until `until` (its own expiry: afterwards it is invalid anyway)."""
        now = time.time()
        if self.path is None:
            with self.lock:
                self.purge_memory(now)
                if len(self.tokens) >= self.limit:
                    raise YumiScriptError("revocation list is full")
                self.tokens[jti] = until
            return
        with self.connect() as db:
            db.execute("DELETE FROM auth_revoked WHERE until < ?", [now])
            db.execute("INSERT INTO auth_revoked VALUES (?,?) ON CONFLICT(jti) DO UPDATE SET until=excluded.until", [jti, until])

    def revoke_user(self, user, before_stamp):
        """Every token issued to `user` up to `before_stamp` (microseconds since the epoch, see stamp()) stops working."""
        now = time.time()
        if self.path is None:
            with self.lock:
                self.cutoffs[user] = max(before_stamp, self.cutoffs.get(user, 0))
                for key in [k for k, v in self.cutoffs.items() if v / 1000 < now - CUTOFF_KEEP]:
                    del self.cutoffs[key]
            return
        with self.connect() as db:
            db.execute("DELETE FROM auth_cutoff WHERE at < ?", [now - CUTOFF_KEEP])
            db.execute("INSERT INTO auth_cutoff VALUES (?,?,?) ON CONFLICT(user) DO UPDATE SET "
                       "before=MAX(before, excluded.before), at=excluded.at", [user, before_stamp, now])

    def is_revoked(self, jti, user, issued_stamp):
        if self.path is None:
            with self.lock:
                return jti in self.tokens or issued_stamp <= self.cutoffs.get(user, -1)
        with self.connect() as db:
            if db.execute("SELECT 1 FROM auth_revoked WHERE jti=?", [jti]).fetchone():
                return True
            row = db.execute("SELECT before FROM auth_cutoff WHERE user=?", [user]).fetchone()
            return bool(row and issued_stamp <= row[0])

    # -- replay guard
    def claim_once(self, key, until):
        """True the first time `key` is claimed; False for every later claim until `until` (then it is forgotten)."""
        now = time.time()
        if self.path is None:
            with self.lock:
                self.purge_memory(now)
                if key in self.used:
                    return False
                if len(self.used) >= self.limit:
                    raise YumiScriptError("replay guard is full; try again later")
                self.used[key] = until
                return True
        with self.connect() as db:
            db.execute("DELETE FROM auth_replay WHERE until < ?", [now])
            try:
                db.execute("INSERT INTO auth_replay VALUES (?,?)", [key, until])
            except sqlite3.IntegrityError:
                return False
        return True

    def purge_memory(self, now):
        if len(self.tokens) + len(self.used) < self.limit // 2:
            return
        for table in (self.tokens, self.used):
            for key in [k for k, until in table.items() if until < now]:
                del table[key]
