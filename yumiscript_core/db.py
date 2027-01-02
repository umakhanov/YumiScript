"""std.database: one API for SQLite and PostgreSQL.

    let db = database.open("app.sqlite")                       # SQLite file
    let db = database.open(sys.getenv("DATABASE_URL"))         # postgresql://...
    database.query(db, "SELECT * FROM t WHERE id = ?", [1])    # plain SQL, `?` everywhere
    database.atomic(db, fn(tx) { ... database.execute(tx, ...) ... })

The legacy path-based calls `database.query("file.sqlite", sql, params)` and
`database.transaction("file.sqlite", [[sql, params]])` keep working.
PostgreSQL needs `pip install "yumiscript-language[postgres]"`.
"""
import atexit
import contextlib
import datetime
import decimal
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import weakref
import uuid
from urllib.parse import urlsplit

from . import concurrency
from . import stdlib_io as legacy
from .stdlib_decimal import Dec
from . import fsprobe

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}(\.[A-Za-z_][A-Za-z0-9_]{0,62})?\Z")
MAX_ROWS = 100_000


def fail(message):
    raise ValueError(message)


def ident(name):
    if not isinstance(name, str) or not IDENT.fullmatch(name):
        fail(f"invalid SQL identifier {name!r}")
    return ".".join('"' + part + '"' for part in name.split("."))


def expr(quoted, kind):
    """A column used in an EXPRESSION (WHERE, ORDER BY, the SELECT list) of a statement for SQLite.  SQLite reads a double-quoted name that is not a column as a STRING
    LITERAL (the "DQS misfeature": WHERE "zzz" = 1 is 'zzz' = 1, so a mistyped column silently selected nothing and the SELECT list gave the text "zzz" for every row); a name in
    grave accents is only ever an identifier, so an unknown column is the error "no such column: zzz" (as for an unquoted name, and as PostgreSQL reports it).  ident() has
    checked that the name has only letters, digits, "_" and ".", so the replacement cannot change what the text means.  PostgreSQL keeps the double quotes."""
    return quoted.replace('"', "`") if kind == "sqlite" else quoted


# ---------------------------------------------------------------- placeholder translation
def to_postgres(sql, params):
    """Translate `?` and `:name` placeholders to psycopg style; literals, comments, :: casts are kept."""
    out, i, n, named = [], 0, len(sql), isinstance(params, dict)
    while i < n:
        c = sql[i]
        if c in "'\"":
            j = i + 1
            while j < n:
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            out.append(sql[i:j + 1].replace("%", "%%"))
            i = j + 1
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif c == "$" and re.match(r"\$[A-Za-z_]*\$", sql[i:]):
            tag = re.match(r"\$[A-Za-z_]*\$", sql[i:]).group()
            j = sql.find(tag, i + len(tag))
            j = n if j < 0 else j + len(tag)
            out.append(sql[i:j].replace("%", "%%"))
            i = j
        elif c == "?" and not named:
            if sql.startswith("??", i):
                out.append("?")
                i += 2
            else:
                out.append("%s")
                i += 1
        elif c == ":" and named and i + 1 < n and (sql[i + 1].isalpha() or sql[i + 1] == "_") and sql[i - 1:i] != ":":
            m = re.match(r":([A-Za-z_]\w*)", sql[i:])
            out.append("%(" + m.group(1) + ")s")
            i += m.end()
        elif c == "%":
            out.append("%%")
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def clean_value(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return list(bytes(value))
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime.timedelta):
        return value.total_seconds()
    return value


def param_value(value):
    return str(value) if isinstance(value, Dec) else value  # exact text: TEXT in SQLite, NUMERIC in PostgreSQL


def clean_params(params):
    if params is None:
        return []
    if isinstance(params, dict):
        return {str(k): param_value(v) for k, v in params.items()}
    if not isinstance(params, (list, tuple)):
        fail("SQL parameters must be a list or a map")
    return [param_value(v) for v in params]


def blob(values):
    if not isinstance(values, list) or not all(type(x) is int and 0 <= x < 256 for x in values):
        fail("blob expects a list of bytes 0..255")
    return bytes(values)


# ---------------------------------------------------------------- handles
class Database:
    kind = ""

    def __init__(self):
        self.closed = False
        self.local = threading.local()  # current transaction connection per thread

    def __repr__(self):
        return f"<database {self.kind}>"

    def active(self):
        return getattr(self.local, "tx", None)


#: databases whose idle connections are closed when the program ends: a database that is part of a cycle is not deleted before that
_open = weakref.WeakSet()


@atexit.register
def _close_idle():
    for db in list(_open):
        db.__del__()


class SQLiteDB(Database):
    kind = "sqlite"

    def __init__(self, path, wal=True):
        super().__init__()
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).resolve().parent.mkdir(parents=True, exist_ok=True)
        # Idle connections are kept for reuse: closing the last connection of a WAL database checkpoints and deletes the
        # WAL file, which cost about as much as the write itself (measured: 0.33 ms of 1.0 ms per insert). Durability is
        # unchanged: every commit still syncs (synchronous=FULL), the pool only avoids reopening.
        self.idle, self.tainted, self.graveyard = [], set(), []
        self.pool_lock = threading.Lock()
        self.pool_pid = os.getpid()
        _open.add(self)
        with contextlib.closing(self.raw()) as conn:
            if wal and self.path != ":memory:":
                conn.execute("PRAGMA journal_mode=WAL")

    MAX_IDLE = 8
    #: statements that change per-connection state; a connection that ran one is closed instead of being reused
    STATEFUL = re.compile(r"\b(ATTACH|DETACH|PRAGMA|TEMP|TEMPORARY|VACUUM|SAVEPOINT|RELEASE|BEGIN|COMMIT|ROLLBACK|END)\b", re.I)

    def raw(self):
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def checkout(self):
        """A connection nobody else is using: an idle one, or a new one."""
        with self.pool_lock:
            if self.pool_pid != os.getpid():  # inherited through fork: never use or close the parent's connections
                self.graveyard.extend(self.idle)
                self.idle, self.tainted, self.pool_pid = [], set(), os.getpid()
            if self.idle:
                return self.idle.pop()
        return self.raw()

    def release(self, conn):
        """Give a connection back; it is pooled only if it is clean, otherwise closed."""
        try:
            keep = (not self.closed and id(conn) not in self.tainted and not conn.in_transaction
                    and self.pool_pid == os.getpid())
            if keep:
                with self.pool_lock:
                    if len(self.idle) < self.MAX_IDLE:
                        self.idle.append(conn)
                        return
        except sqlite3.Error:
            pass
        self.tainted.discard(id(conn))
        if self.pool_pid == os.getpid():
            try:
                conn.close()
            except sqlite3.Error:
                pass
        else:
            self.graveyard.append(conn)

    def __del__(self):
        try:
            if self.pool_pid == os.getpid():
                self.reset_pool()
        except Exception:
            pass

    def reset_pool(self):
        with self.pool_lock:
            idle, self.idle, self.tainted = self.idle, [], set()
        for conn in idle:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    @contextlib.contextmanager
    def connection(self, write):
        tx = self.active()
        if tx is not None:
            yield tx
            return
        conn = self.checkout()
        try:
            yield conn
        finally:
            self.release(conn)

    def run(self, conn, sql, params):
        if isinstance(sql, str) and self.STATEFUL.search(sql):
            self.tainted.add(id(conn))
        return conn.execute(sql, clean_params(params))

    def rows(self, cursor):
        names = [d[0] for d in cursor.description or ()]
        if len(set(names)) != len(names):
            fail("duplicate SQL column names; use aliases")
        out = []
        for row in cursor:
            out.append({k: clean_value(v) for k, v in zip(names, row)})
            if len(out) > MAX_ROWS:
                fail("query returned too many rows; add LIMIT")
        return out

    def begin(self):
        conn = self.checkout()
        try:
            conn.execute("BEGIN IMMEDIATE")
        except BaseException:
            self.release(conn)
            raise
        return conn

    def close(self):
        self.closed = True
        self.reset_pool()


class PostgresDB(Database):
    kind = "postgres"

    def __init__(self, url, size):
        super().__init__()
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError:
            fail('PostgreSQL needs: pip install "yumiscript-language[postgres]"')
        self.psycopg, self.dict_row = psycopg, dict_row
        self.url = url
        try:
            psycopg.connect(url, connect_timeout=5).close()  # fail fast and quietly on a bad URL
        except Exception as exc:
            raise ValueError(safe_message(exc)) from None
        try:
            from psycopg_pool import ConnectionPool
            self.pool = ConnectionPool(url, min_size=1, max_size=size, timeout=10, open=False,
                                       kwargs={"row_factory": dict_row, "autocommit": False})
            self.pool.open(wait=True, timeout=10)
        except ImportError:
            self.pool = None
        except Exception as exc:
            raise ValueError(safe_message(exc)) from None

    @contextlib.contextmanager
    def connection(self, write):
        tx = self.active()
        if tx is not None:
            yield tx
            return
        if self.pool is not None:
            with self.pool.connection() as conn:
                yield conn
        else:
            with self.psycopg.connect(self.url, row_factory=self.dict_row) as conn:
                yield conn

    def run(self, conn, sql, params):
        return conn.execute(to_postgres(sql, params), clean_params(params))

    def rows(self, cursor):
        if cursor.description is None:
            return []
        out = []
        for row in cursor:
            out.append({k: clean_value(v) for k, v in row.items()})
            if len(out) > MAX_ROWS:
                fail("query returned too many rows; add LIMIT")
        return out

    def begin(self):
        if self.pool is not None:
            ctx = self.pool.connection()
            conn = ctx.__enter__()
            conn._yumiscript_ctx = ctx
            return conn
        conn = self.psycopg.connect(self.url, row_factory=self.dict_row)
        return conn

    def close(self):
        self.closed = True
        if self.pool is not None:
            self.pool.close()


def safe_message(exc):
    """Driver errors without connection strings, passwords or SQL parameters."""
    code = getattr(exc, "sqlstate", None) or getattr(exc, "sqlite_errorname", None)
    diag = getattr(exc, "diag", None)
    lines = str(exc).splitlines()
    text = (getattr(diag, "message_primary", None) or "").strip() or (lines[0] if lines else type(exc).__name__)
    text = re.sub(r"(password|passwd|pwd)=\S+", r"\1=***", text, flags=re.I)
    text = re.sub(r"postgres(ql)?://\S+", "postgresql://***", text)
    return f"database error{' ' + str(code) if code else ''}: {text[:300]}"


def open_database(url, pool=8, idle=600):
    if isinstance(url, Database):
        return url
    if not isinstance(url, str) or not url:
        fail("database.open needs a file path or a postgresql:// URL")
    if type(pool) is not int or not 1 <= pool <= 64:
        fail("pool size must be 1..64")
    scheme = urlsplit(url).scheme if "://" in url else ""
    if scheme in ("postgres", "postgresql"):
        return PostgresDB(url, pool)
    if scheme == "sqlite":
        return SQLiteDB(url[len("sqlite:///"):] if url.startswith("sqlite:///") else fail("use sqlite:///path"))
    if scheme:
        fail("unsupported database URL scheme")
    if url in (":memory:", "sqlite::memory:"):
        fail("in-memory databases are not supported (every call opens its own connection); use a file")
    return SQLiteDB(url)


def close(db):
    if isinstance(db, Database):
        db.close()


# ---------------------------------------------------------------- core calls
class Tx(Database):
    """A transaction in progress; pass it wherever a database is accepted."""
    def __init__(self, parent, conn):
        self.parent, self.conn, self.kind = parent, conn, parent.kind
        self.closed = False
        self.local = parent.local
        self.savepoints = 0


def resolve(target):
    """Return (database, tx connection or None)."""
    if isinstance(target, Tx):
        if target.closed:
            fail("transaction is finished")
        return target.parent, target.conn
    if isinstance(target, Database):
        if target.closed:
            fail("database is closed")
        return target, target.active()  # inside atomic(), plain handle calls join the transaction
    fail("expected a database handle or transaction")


def guarded(db, fn):
    """Run a driver call, converting driver errors to safe YumiScript errors."""
    try:
        if db.kind == "postgres":
            with concurrency.waiting():
                return fn()
        return fn()
    except ValueError:
        raise
    except Exception as exc:
        if isinstance(exc, concurrency.Cancelled) or isinstance(exc, concurrency.Deadline):
            raise
        raise ValueError(safe_message(exc)) from None


def query(target, sql, params=None, *rest):
    if isinstance(target, (str, os.PathLike)):
        return legacy.query_sql(target, sql, params)
    db, tx = resolve(target)
    if not isinstance(sql, str):
        fail("expected SQL text")

    def go():
        with db.connection(False) if tx is None else contextlib.nullcontext(tx) as conn:
            cursor = db.run(conn, sql, params)
            result = db.rows(cursor)
            if tx is None and db.kind == "postgres":
                conn.rollback()
            return result
    return guarded(db, go)


def execute(target, sql, params=None):
    if isinstance(target, (str, os.PathLike)):
        return legacy.execute_sql(target, sql, params)
    db, tx = resolve(target)
    if not isinstance(sql, str):
        fail("expected SQL text")

    def go():
        if tx is not None:
            return db.run(tx, sql, params).rowcount
        return run_atomic(db, lambda conn: db.run(conn, sql, params).rowcount)
    return guarded(db, go)


def run_atomic(db, work):
    """Execute work(conn) inside BEGIN..COMMIT on a dedicated connection."""
    conn = db.begin()
    try:
        result = work(conn)
        conn.execute("COMMIT") if db.kind == "sqlite" else conn.commit()
        return result
    except BaseException:
        try:
            conn.execute("ROLLBACK") if db.kind == "sqlite" else conn.rollback()
        except Exception:
            pass
        raise
    finally:
        if db.kind == "sqlite":
            db.release(conn)
        elif hasattr(conn, "_yumiscript_ctx"):
            conn._yumiscript_ctx.__exit__(None, None, None)
        else:
            conn.close()


def transaction(target, statements):
    if isinstance(target, (str, os.PathLike)):
        return legacy.transaction(target, statements)
    db, tx = resolve(target)
    if not isinstance(statements, list):
        fail("expected [[SQL, parameters], ...]")

    def batch(conn):
        counts = []
        for statement in statements:
            if not isinstance(statement, list) or len(statement) != 2 or not isinstance(statement[0], str):
                fail("expected [SQL, parameters]")
            counts.append(db.run(conn, statement[0], statement[1]).rowcount)
        return counts
    if tx is not None:
        return guarded(db, lambda: batch(tx))
    return guarded(db, lambda: run_atomic(db, batch))


def atomic(target, fn):
    """Run fn(tx) in a transaction: commit when it returns, roll back when it raises."""
    if not callable(fn):
        fail("expected a function")
    db, outer = resolve(target)
    if outer is not None:  # nested: savepoint
        db.local.sp = getattr(db.local, "sp", 0) + 1
        name = f"yumiscript_sp_{db.local.sp}"
        guarded(db, lambda: outer.execute(f"SAVEPOINT {name}"))
        try:
            result = fn(Tx(db, outer))
        except BaseException:
            guarded(db, lambda: outer.execute(f"ROLLBACK TO SAVEPOINT {name}"))
            raise
        guarded(db, lambda: outer.execute(f"RELEASE SAVEPOINT {name}"))
        return result
    conn = guarded(db, db.begin)
    handle = Tx(db, conn)
    try:
        db.local.tx = conn
        result = fn(handle)
        guarded(db, lambda: conn.execute("COMMIT") if db.kind == "sqlite" else conn.commit())
        return result
    except BaseException:
        try:
            conn.execute("ROLLBACK") if db.kind == "sqlite" else conn.rollback()
        except Exception:
            pass
        raise
    finally:
        db.local.tx = None
        handle.closed = True
        if db.kind == "sqlite":
            db.release(conn)
        elif hasattr(conn, "_yumiscript_ctx"):
            conn._yumiscript_ctx.__exit__(None, None, None)
        else:
            conn.close()


# ---------------------------------------------------------------- query builder
class Condition:
    """something else than "is this value"; JSON cannot bring one (SEC-54)"""
    def __init__(self, sign, value):
        self.sign, self.value = sign, value


def plain(value, column):
    if isinstance(value, (list, dict, Condition, Where)):
        kind = "a list" if isinstance(value, list) else "a map" if isinstance(value, dict) else "a condition inside of another one"
        fail(f"the condition of {column} is {kind}, expected one value, or database.is_not(\"\"), database.more(5), database.any_of([1, 2]) and the like")


class Where:
    """several rules at once: every one of `all` has to hold, and of every list in `any` at least one"""
    def __init__(self, all_, any_):
        self.all, self.any = all_, any_


def any_case(text, kind):
    """a pattern that names both letters: SQLite compares only A-Z with a-z, and ILIKE depends on how the database was made"""
    out = []
    for c in text:
        both = c
        for other in (c.lower(), c.upper()):
            if len(other) == 1 and other not in both:
                both += other
        if set(both) & set("еЕёЁ"):
            both = "еЕёЁ"
        if len(both) > 1:
            out.append("[" + both + "]")
        elif kind == "sqlite":
            out.append("[" + c + "]" if c in "*?[" else c)
        else:
            out.append(c if ord(c) > 127 or c.isdigit() or c in " _" else "\\" + c)
    return "".join(out)


def search_text(text):
    if not isinstance(text, str):
        fail("expected a text, not " + ("null" if text is None else type(text).__name__))
    if len(text) > 1000:
        fail("the text to look for has up to 1000 letters")
    if "\0" in text:
        fail("NUL in a text to look for")
    return text


def always_rules(given):
    if given is None:
        return []
    if not isinstance(given, (dict, Where)):
        fail('always is a map of conditions: always = {"user": 5}')
    return [given]


def either(choices, always=None):
    if not isinstance(choices, list) or not 1 <= len(choices) <= 100:
        fail('expected a list of 1 to 100 maps: database.either([{"a": 1}, {"b": 2}])')
    if any(not isinstance(one, Where) and (not isinstance(one, dict) or not one) for one in choices):
        fail("expected maps of conditions, and an empty one is none")
    return Where(always_rules(always), [choices])


def search(text, columns, always=None):
    # what a visitor typed: of a longer text the first 20 words count
    words = search_text("" if text is None else text).split()[:20]
    if not isinstance(columns, list) or not 1 <= len(columns) <= 20:
        fail('expected the columns to look in: database.search(text, ["name", "about"])')
    for column in columns:
        ident(column)
    return Where(always_rules(always), [[{column: Condition("HAS", word)} for column in columns] for word in words])


def has_rules(where):
    return bool(where.any or any(has_rules(one) for one in where.all)) if isinstance(where, Where) else bool(where)


def where_part(kind, where):
    if not isinstance(where, Where):
        clause, params = where_sql(kind, where)
        return clause[7:], params
    clauses, params = [], []
    for one in where.all:
        clause, more = where_part(kind, one)
        if clause:
            clauses.append(f"({clause})")
            params += more
    for choices in where.any:
        sides = []
        for one in choices:
            clause, more = where_part(kind, one)
            sides.append(f"({clause or '1 = 1'})")
            params += more
        clauses.append(f"({' OR '.join(sides)})")
    return " AND ".join(clauses), params


def table_of(name, target, table):
    if isinstance(target, Model):
        if table is not None:
            fail(f"a model has its table already: database.{name}(goods, ...) without the name; the rest by name: page = 2, where = {{...}}")
        return target.db, target.table, target
    if not isinstance(table, str):
        fail("expected the name of a table")
    return target, table, None


def page_of(target, table=None, page=1, size=20, where=None, order=None, columns=None):
    target, table, of = table_of("page", target, table)
    if type(page) is not int:
        fail("page is a whole number, from 1")
    if type(size) is not int or not 1 <= size <= 1000:
        fail("size is 1 to 1000 rows")
    total = count(target, table, where)
    last = max(1, (total + size - 1) // size)
    at = max(1, min(page, last))
    if order is None:
        order = "id" if of is not None or "id" in table_names(target, table) else None
    rows = find(target, table, where, order, size, (at - 1) * size, columns)
    return {"rows": [decode_row(of, row) for row in rows] if of is not None else rows, "page": at, "pages": last, "total": total}


def table_names(target, table):
    if kind_of(target) == "sqlite":
        return [row["name"] for row in query(target, "SELECT name FROM pragma_table_info(?)", [table])]
    return [row["name"] for row in query(target, "SELECT column_name AS name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ?", [table])]


def add_to(target, table, changes, where):
    if not isinstance(changes, dict) or not changes:
        fail('expected what to add: {"stock": -1}')
    if not has_rules(where):
        fail("add needs a where condition")
    kind = kind_of(target)
    clause, params = where_sql(kind, where)
    for c, v in changes.items():
        if type(v) not in (int, float):
            fail(f"{c}: expected a number to add, below 0 to take away")
    sets = ", ".join(f"{ident(c)} = COALESCE({expr(ident(c), kind)}, 0) + ?" for c in changes)
    return execute(target, f"UPDATE {ident(table)} SET {sets}{clause}", [*changes.values(), *params])


def totals(target, table, by=None, of=None, where=None):
    kind = kind_of(target)
    clause, params = where_sql(kind, where)
    cols = "COUNT(*) AS n_rows"
    if of is not None:
        c = expr(ident(of), kind)
        cols += f", SUM({c}) AS n_sum, MIN({c}) AS n_min, MAX({c}) AS n_max, AVG({c}) AS n_avg"

    def number(v):
        return v if v is None or type(v) in (int, float) else float(v) if "." in str(v) else int(str(v))

    def told(row):
        out = {"count": row["n_rows"]}
        if of is not None:
            out.update(sum=number(row["n_sum"]) or 0, min=number(row["n_min"]), max=number(row["n_max"]), average=None if row["n_avg"] is None else float(row["n_avg"]))
        return out
    if by is None:
        return told(query(target, f"SELECT {cols} FROM {ident(table)}{clause}", params)[0])
    group = expr(ident(by), kind)
    rows = query(target, f"SELECT {group} AS n_by, {cols} FROM {ident(table)}{clause} GROUP BY {group} ORDER BY COUNT(*) DESC, CASE WHEN {group} IS NULL THEN 0 ELSE 1 END, {group} LIMIT 10000", params)
    return [{by: row["n_by"], **told(row)} for row in rows]


def linked(target, rows, links=None):
    db = target
    if isinstance(target, Model):
        db = target.db
        if links is None:
            links = {}
            for name, spec in target.columns.items():
                words = str(spec).split()
                if "->" in words[:-1]:
                    links[name] = words[words.index("->") + 1]
    if not isinstance(rows, list) or not isinstance(links, dict) or not links:
        fail('expected rows and where their numbers point to: database.linked(db, orders, {"user": "users"})')
    out = rows
    for column, table in links.items():
        for row in rows:
            if not isinstance(row, dict) or column not in row:
                fail(f"a row has no {column!r}")
        ids = list(dict.fromkeys(row[column] for row in rows if row[column] is not None))
        known = {}
        for at in range(0, len(ids), 500):
            known.update((row["id"], row) for row in find(db, table, {"id": Condition("IN", ids[at:at + 500])}))
        out = [{**row, column: known.get(row[column])} for row in out]
    return out


def storable(table, values):
    for c, v in values.items():
        if isinstance(v, dict):
            fail(f"{table}.{c} cannot keep a map; a column of the kind \"json\" of database.model does, or take one value of it")


def condition(name, sign):
    def made(value):
        if value is None:
            if name == "is_not":
                return Condition(sign, None)
            fail("expected a value, not null")
        plain(value, "database." + name)
        return Condition(sign, value)
    return made


def of_list(name, sign):
    def made(values):
        if not isinstance(values, list) or not values or len(values) > 1000:
            fail("expected a list of 1 to 1000 values")
        for one in values:
            plain(one, "database." + name)
        return Condition(sign, values)
    return made


CONDITIONS = {name: condition(name, sign) for name, sign in (("is_not", "<>"), ("more", ">"), ("less", "<"), ("at_least", ">="), ("at_most", "<="), ("like", "LIKE"), ("ilike", "ILIKE"))}
CONDITIONS.update(has=lambda text: Condition("HAS", search_text(text)), same=lambda text: Condition("SAME", search_text(text)), either=either, search=search, page=page_of, add=add_to, totals=totals, linked=linked)
CONDITIONS.update(any_of=of_list("any_of", "IN"), none_of=of_list("none_of", "NOT IN"))


def where_sql(db_kind, where):
    if isinstance(where, Where):
        clause, params = where_part(db_kind, where)
        return (" WHERE " + clause if clause else ""), params
    if where is None or where == {}:
        return "", []
    if not isinstance(where, dict):
        fail("where must be a map of column conditions")
    clauses, params = [], []
    for column, cond in where.items():
        col = expr(ident(column), db_kind)
        if cond is None:
            clauses.append(f"{col} IS NULL")
        elif isinstance(cond, Condition):
            if cond.sign == "ILIKE" and db_kind != "postgres":
                fail("ilike is for PostgreSQL. In SQLite like() makes no difference between a and A already")
            if cond.sign in ("HAS", "SAME"):
                inside = any_case(cond.value, db_kind)
                lite = db_kind == "sqlite"
                clauses.append(f"{col} GLOB ?" if lite else f"CAST({col} AS TEXT) ~ ?")
                params.append((f"*{inside}*" if lite else inside) if cond.sign == "HAS" else inside if lite else f"^{inside}$")
            elif cond.value is None:
                clauses.append(f"{col} IS NOT NULL")
            elif cond.sign in ("IN", "NOT IN"):
                clauses.append(f"{col} {cond.sign} ({', '.join('?' * len(cond.value))})")
                params.extend(cond.value)
            else:
                clauses.append(f"{col} {cond.sign} ?")
                params.append(cond.value)
        else:
            plain(cond, column)
            clauses.append(f"{col} = ?")
            params.append(cond)
    return " WHERE " + " AND ".join(clauses), params


def order_sql(order, kind=None):
    if order is None:
        return ""
    parts = []
    for item in (order if isinstance(order, list) else [order]):
        if not isinstance(item, str):
            fail("order must be a column name, optionally prefixed by -")
        desc = item.startswith("-")
        parts.append(expr(ident(item.lstrip("-")), kind) + (" DESC" if desc else ""))
    return " ORDER BY " + ", ".join(parts)


def limit_sql(limit, offset):
    sql = ""
    if limit is not None:
        if type(limit) is not int or not 0 <= limit <= MAX_ROWS:
            fail(f"limit must be 0..{MAX_ROWS}")
        sql += f" LIMIT {limit}"
    if offset:
        if type(offset) is not int or offset < 0 or limit is None:
            fail("offset needs a non-negative integer and a limit")
        sql += f" OFFSET {offset}"
    return sql


def kind_of(target):
    return resolve(target)[0].kind


def find(target, table, where=None, order=None, limit=None, offset=0, columns=None):
    cols = "*" if columns is None else ", ".join(ident(c) for c in columns)
    kind = kind_of(target)
    if columns is not None:
        cols = expr(cols, kind)
    clause, params = where_sql(kind, where)
    return query(target, f"SELECT {cols} FROM {ident(table)}{clause}{order_sql(order, kind)}{limit_sql(limit, offset)}", params)


def get(target, table, where):
    rows = find(target, table, where, limit=1)
    return rows[0] if rows else None


def count(target, table, where=None):
    clause, params = where_sql(kind_of(target), where)
    return query(target, f"SELECT COUNT(*) AS n FROM {ident(table)}{clause}", params)[0]["n"]


def insert(target, table, values, returning="id"):
    """Insert one row and return the new `returning` column value (or the row count if null).  A list of rows with the same names: all or none, and the answer is how many."""
    if isinstance(values, list):
        return insert_all(target, table, values)
    if not isinstance(values, dict) or not values:
        fail("insert needs a nonempty map of values")
    storable(table, values)
    cols = ", ".join(ident(c) for c in values)
    marks = ", ".join("?" * len(values))
    sql = f"INSERT INTO {ident(table)} ({cols}) VALUES ({marks})"
    kind = kind_of(target)
    if returning is None:
        return execute(target, sql, list(values.values()))
    db, tx = resolve(target)
    if kind == "postgres":
        full = sql + f" RETURNING {ident(returning)}"

        def fetch(conn):
            return db.rows(db.run(conn, full, list(values.values())))[0][returning]
        return guarded(db, lambda: fetch(tx) if tx is not None else run_atomic(db, fetch))

    def go():
        def work(conn):
            cursor = db.run(conn, sql, list(values.values()))
            return cursor.lastrowid
        if tx is not None:
            return work(tx)
        return run_atomic(db, work)
    return guarded(db, go)


def insert_all(target, table, rows):
    resolve(target)
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not row:
            fail(f"insert needs a nonempty map of values for every row, row {i} is none")
        if set(row) != set(rows[0]):
            fail(f"insert: row {i} has other names than row 0")
    if not rows:
        return 0
    names = list(rows[0])
    sql = f"INSERT INTO {ident(table)} ({', '.join(ident(c) for c in names)}) VALUES ({', '.join('?' * len(names))})"

    def work(tx):
        for row in rows:
            execute(tx, sql, [row[c] for c in names])
    atomic(target, work)
    return len(rows)


def update(target, table, values, where):
    if not isinstance(values, dict) or not values:
        fail("update needs a nonempty map of values")
    storable(table, values)
    if not has_rules(where):
        fail("update needs a where condition (use database.execute for a whole-table update)")
    clause, wparams = where_sql(kind_of(target), where)
    sets = ", ".join(f"{ident(c)} = ?" for c in values)
    return execute(target, f"UPDATE {ident(table)} SET {sets}{clause}", [*values.values(), *wparams])


def delete(target, table, where):
    if not has_rules(where):
        fail("delete needs a where condition (use database.execute for a whole-table delete)")
    clause, params = where_sql(kind_of(target), where)
    return execute(target, f"DELETE FROM {ident(table)}{clause}", params)


# ---------------------------------------------------------------- simple ORM
TYPES = {"text": "TEXT", "int": "BIGINT", "float": "DOUBLE PRECISION", "bool": "BOOLEAN",
         "json": "JSONB", "time": "TIMESTAMP"}


class Model:
    def __init__(self, db, table, columns):
        self.db, self.table, self.columns = db, table, columns

    def __repr__(self):
        return f"<model {self.table}>"


def model(target, table, columns):
    """Create the table if needed and return a model: columns {"name": "text", "age": "int?"}."""
    if not isinstance(columns, dict) or not columns:
        fail("model needs a map of column types")
    kind = kind_of(target)
    specs = []
    for name, spec in columns.items():
        optional = isinstance(spec, str) and spec.endswith("?")
        base = spec.rstrip("?") if isinstance(spec, str) else spec
        if base not in TYPES or name == "id":
            fail(f"column {name!r}: type must be one of {', '.join(TYPES)} (id is added automatically)")
        sql_type = TYPES[base]
        if kind == "sqlite":
            sql_type = {"BIGINT": "INTEGER", "BOOLEAN": "INTEGER", "JSONB": "TEXT", "TIMESTAMP": "TEXT", "DOUBLE PRECISION": "REAL"}.get(sql_type, sql_type)
        specs.append(f"{ident(name)} {sql_type}{'' if optional else ' NOT NULL'}")
    key = "INTEGER PRIMARY KEY AUTOINCREMENT" if kind == "sqlite" else "BIGSERIAL PRIMARY KEY"
    execute(target, f'CREATE TABLE IF NOT EXISTS {ident(table)} ("id" {key}, {", ".join(specs)})')
    return Model(target, table, dict(columns))


def need_model(m):
    if not isinstance(m, Model):
        fail("expected a model from database.model")


def save(m, record):
    need_model(m)
    if not isinstance(record, dict):
        fail("save expects a map")
    values = {k: v for k, v in record.items() if k in m.columns}
    if "json" in [str(t).rstrip("?") for t in m.columns.values()]:
        import json
        for k, t in m.columns.items():
            if str(t).rstrip("?") == "json" and k in values and values[k] is not None:
                values[k] = json.dumps(values[k], ensure_ascii=False, allow_nan=False)
    if record.get("id") is None:
        return insert(m.db, m.table, values)
    if not values:
        fail("nothing to save")
    update(m.db, m.table, values, {"id": record["id"]})
    return record["id"]


def decode_row(m, row):
    if row is None:
        return None
    import json
    for k, t in m.columns.items():
        if str(t).rstrip("?") == "json" and isinstance(row.get(k), str):
            row[k] = json.loads(row[k])
        if str(t).rstrip("?") == "bool" and row.get(k) in (0, 1):
            row[k] = bool(row[k])
    return row


def load(m, id):
    need_model(m)
    return decode_row(m, get(m.db, m.table, {"id": id}))


def all_rows(m, where=None, order=None, limit=100, offset=0):
    need_model(m)
    return [decode_row(m, r) for r in find(m.db, m.table, where, order or "id", limit, offset)]


def remove(m, id):
    need_model(m)
    return delete(m.db, m.table, {"id": id})


# ---------------------------------------------------------------- migrations
MIGRATION_FILE = re.compile(r"(\d{1,6})_([A-Za-z0-9_-]{1,60})(\.down)?\.sql\Z")


def load_migrations(source):
    """Directory of NNN_name.sql (+ optional NNN_name.down.sql) or a list of maps."""
    items = {}
    if isinstance(source, str):
        folder = fsprobe.of_project(source)
        if not fsprobe.is_dir(folder):
            fail("migrations directory does not exist")
        for file in sorted(folder.iterdir()):
            match = MIGRATION_FILE.fullmatch(file.name)
            if not match:
                continue
            if file.stat().st_size > 1024 * 1024:
                fail("migration file is too large")
            version, name, down = int(match.group(1)), match.group(2), bool(match.group(3))
            entry = items.setdefault(version, {"version": version, "name": name})
            if entry["name"] != name:
                fail(f"two migrations share version {version}")
            entry["down" if down else "sql"] = file.read_text(encoding="utf-8")
    elif isinstance(source, list):
        for entry in source:
            if not isinstance(entry, dict) or type(entry.get("version")) is not int or not isinstance(entry.get("sql"), str):
                fail('each migration needs {"version": int, "name": text, "sql": text}')
            if entry["version"] in items:
                fail(f"duplicate migration version {entry['version']}")
            items[entry["version"]] = {"version": entry["version"], "name": str(entry.get("name", "migration")),
                                       "sql": entry["sql"], "down": entry.get("down")}
    else:
        fail("migrations must be a directory path or a list")
    for version, entry in items.items():
        if "sql" not in entry:
            fail(f"migration {version} has only a .down.sql file")
        entry["checksum"] = hashlib.sha256(entry["sql"].encode("utf-8")).hexdigest()
    return [items[v] for v in sorted(items)]


def split_statements(script, kind):
    """Split a migration script into statements (SQLite cannot run several at once)."""
    statements, buf, i, n = [], [], 0, len(script)
    while i < n:
        c = script[i]
        if c in "'\"":
            j = i + 1
            while j < n and not (script[j] == c and script[j + 1:j + 2] != c):
                j += 2 if script[j] == c else 1
            buf.append(script[i:j + 1])
            i = j + 1
        elif script.startswith("--", i):
            j = script.find("\n", i)
            j = n if j < 0 else j
            i = j
        elif c == "$" and kind == "postgres" and re.match(r"\$[A-Za-z_]*\$", script[i:]):
            tag = re.match(r"\$[A-Za-z_]*\$", script[i:]).group()
            j = script.find(tag, i + len(tag))
            j = n if j < 0 else j + len(tag)
            buf.append(script[i:j])
            i = j
        elif c == ";":
            text = "".join(buf).strip()
            if text:
                statements.append(text)
            buf = []
            i += 1
        else:
            buf.append(c)
            i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def ensure_table(db):
    statement = ("CREATE TABLE IF NOT EXISTS yumiscript_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                 "checksum TEXT NOT NULL, applied_at TEXT NOT NULL)")
    if db.kind != "postgres":
        execute(db, statement)
        return

    def create(tx):
        # PostgreSQL can raise a unique violation on pg_type when several sessions run CREATE TABLE IF NOT EXISTS
        # at the same moment; the same advisory lock the migrations use serialises them.
        lock_migrations(db, tx.conn)
        execute(tx, statement)
    atomic(db, create)


def applied(db):
    ensure_table(db)
    return {r["version"]: r for r in query(db, "SELECT version, name, checksum, applied_at FROM yumiscript_migrations ORDER BY version")}


def lock_migrations(db, tx):
    if db.kind == "postgres":
        tx.execute("SELECT pg_advisory_xact_lock(727274)")


def migrate(target, source, to=None):
    """Apply pending migrations in order; returns the list of versions applied."""
    db = resolve(target)[0]
    wanted = load_migrations(source)
    done = applied(db)
    for entry in wanted:
        old = done.get(entry["version"])
        if old and old["checksum"] != entry["checksum"]:
            fail(f"migration {entry['version']} ({entry['name']}) was changed after it was applied")
    newest = max(done, default=0)
    pending = [m for m in wanted if m["version"] not in done and (to is None or m["version"] <= to)]
    for entry in pending:
        if entry["version"] < newest:
            fail(f"migration {entry['version']} is older than applied version {newest}; renumber it")
    ran = []
    for entry in pending:
        def apply(tx, entry=entry):
            lock_migrations(db, tx.conn)
            if query(tx, "SELECT 1 AS x FROM yumiscript_migrations WHERE version = ?", [entry["version"]]):
                return False  # another process applied it first
            for statement in split_statements(entry["sql"], db.kind):
                execute(tx, statement)
            execute(tx, "INSERT INTO yumiscript_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                    [entry["version"], entry["name"], entry["checksum"],
                     datetime.datetime.now(datetime.timezone.utc).isoformat()])
            return True
        if atomic(db, apply):
            ran.append(entry["version"])
    return ran


def rollback(target, source, steps=1):
    """Undo the newest `steps` migrations using their `.down.sql`."""
    db = resolve(target)[0]
    if type(steps) is not int or steps < 1:
        fail("steps must be a positive integer")
    wanted = {m["version"]: m for m in load_migrations(source)}
    done = applied(db)
    undone = []
    for version in sorted(done, reverse=True)[:steps]:
        entry = wanted.get(version)
        if entry is None or not entry.get("down"):
            fail(f"migration {version} has no down script")

        def revert(tx, entry=entry):
            lock_migrations(db, tx.conn)
            for statement in split_statements(entry["down"], db.kind):
                execute(tx, statement)
            execute(tx, "DELETE FROM yumiscript_migrations WHERE version = ?", [entry["version"]])
        atomic(db, revert)
        undone.append(version)
    return undone


def schema_version(target):
    done = applied(resolve(target)[0])
    return max(done, default=0)


def migration_status(target, source):
    done = applied(resolve(target)[0])
    return [{"version": m["version"], "name": m["name"], "applied": m["version"] in done,
             "changed": m["version"] in done and done[m["version"]]["checksum"] != m["checksum"]}
            for m in load_migrations(source)]


# ---------------------------------------------------------------- backup and restore
def backup(target, destination):
    """SQLite: online backup copy. PostgreSQL: pg_dump custom format (needs PostgreSQL client tools)."""
    if isinstance(target, (str, os.PathLike)):
        if fsprobe.exists(Path(destination)):
            fail("backup target already exists")
        return legacy.backup_sql(target, destination)
    db = resolve(target)[0]
    if db.kind == "sqlite":
        if fsprobe.exists(Path(destination)):
            fail("backup target already exists")
        return legacy.backup_sql(db.path, destination)
    dump = shutil.which("pg_dump")
    if dump is None:
        fail("pg_dump is not installed (install the PostgreSQL client tools)")
    path = Path(destination)
    if fsprobe.exists(path):
        fail("backup target already exists")
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        with concurrency.waiting():
            result = subprocess.run([dump, "--format=custom", "--no-owner", "--file", str(path), "--dbname", db.url],
                                    capture_output=True, timeout=600)
        if result.returncode:
            fail("pg_dump failed: " + re.sub(r"postgres(ql)?://\S+", "postgresql://***", result.stderr.decode("utf-8", "replace")[:300]))
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def restore(target, source, replace=False):
    """Restore a backup. SQLite: verified copy over the file. PostgreSQL: pg_restore --clean."""
    src = Path(source)
    if not fsprobe.is_file(src):
        fail("backup file does not exist")
    if isinstance(target, (str, os.PathLike, SQLiteDB)):
        path = Path(target.path if isinstance(target, SQLiteDB) else target)
        if isinstance(target, SQLiteDB):
            target.reset_pool()  # idle connections point at the file about to be replaced
        with contextlib.closing(sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True)) as probe:
            if probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                fail("backup failed the integrity check")
        if fsprobe.exists(path) and not replace:
            fail("target exists; pass replace=true to overwrite it")
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".restore-")
        os.close(fd)
        try:
            shutil.copyfile(src, name)
            for suffix in ("-wal", "-shm"):
                Path(str(path) + suffix).unlink(missing_ok=True)
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)
        return
    db = resolve(target)[0]
    tool = shutil.which("pg_restore")
    if tool is None:
        fail("pg_restore is not installed (install the PostgreSQL client tools)")
    if not replace:
        fail("restoring into PostgreSQL drops existing objects; pass replace=true")
    with concurrency.waiting():
        result = subprocess.run([tool, "--clean", "--if-exists", "--no-owner", "--dbname", db.url, str(src)],
                                capture_output=True, timeout=600)
    if result.returncode:
        fail("pg_restore failed: " + re.sub(r"postgres(ql)?://\S+", "postgresql://***", result.stderr.decode("utf-8", "replace")[:300]))


for _named in (either, search, page_of, totals, find, add_to, linked):
    _named.yumiscript_names = True

BINDINGS = {"open": open_database, "close": close, "query": query, "execute": execute,
            "transaction": transaction, "atomic": atomic, "find": find, "get": get, "count": count,
            "insert": insert, "update": update, "delete": delete, "model": model, "save": save,
            "load": load, "all": all_rows, "remove": remove, "migrate": migrate, "rollback": rollback,
            "schema_version": schema_version, "migration_status": migration_status, "backup": backup,
            "restore": restore, "blob": blob, "kind": kind_of, **CONDITIONS}
