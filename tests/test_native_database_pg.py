"""Round 10 of stage H: std.database over PostgreSQL in the native program (selfhost/std/database.yus over ecosystem/postgres), against a REAL PostgreSQL server.

Needs the PostgreSQL server binaries and psycopg (the reference's driver): tests/pg_server.py starts throw-away servers on loopback (trust authentication; one more with
password methods and one with TLS and a test CA made by openssl).  Without them every test is SKIPPED with the reason (a skip is not a pass): on a machine without
PostgreSQL the verdict of this file is "not run", never "verified".

Each program is run by the Python reference (`yumiscript run`, psycopg), by the native build and by the native build under GC stress; the printed lines must be identical (error texts
included).  Differences that are known and explicit (libpq's URL error texts, TLS handled by the helper, ...) are checked in their own tests with the native text.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_database_pg
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "apps"))
import appsupport  # noqa: E402
import pg_server  # noqa: E402
from test_native_classes import ClassCase  # noqa: E402
from test_native_v3 import same_text, strip_positions  # noqa: E402
from call_sites import strip_checked  # noqa: E402
from test_native_backend import ROOT  # noqa: E402

LONG_VALUES = r'''import std.database as database
let db = database.open("@URL@")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", str(e)) }
}
fn fill(sign, n) {
    var s = sign
    while len(s) < n { s = s + s }
    return s[:n]
}
database.execute(db, "CREATE TABLE t (id SERIAL PRIMARY KEY, a TEXT, b BYTEA)")
fn back(column, value) {
    let id = database.insert(db, "t", {column: value})
    let got = database.query(db, f"SELECT $column AS v FROM t WHERE id = ?", [id])[0]["v"]
    database.execute(db, "DELETE FROM t")
    return got
}
for n in [32768, 65536, 5000000] {
    let text = fill("Привет, 'мир'\\n\\\\ ", n)
    show(f"text $n", fn() => back("a", text) == text)
    let bytes = [0, 255, 92, 39] * int(n / 4)
    show(f"bytes $n", fn() => back("b", database.blob(bytes)) == bytes)
}
show("too long", fn() => len(database.query(db, "SELECT repeat('x', 70000000) AS v")[0]["v"]))
show("after", fn() => database.query(db, "SELECT 1 AS v")[0]["v"])
show("part", fn() => database.query(db, "SELECT substr(repeat('x', 70000000), 60000000, 3) AS v")[0]["v"])
database.insert(db, "t", {"a": "kept"})
show("rows", fn() => database.query(db, "SELECT a FROM t"))
'''

API = r'''import std.database as database
import std.string as string
let db = database.open("@URL@")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
print(database.kind(db))
show("create", fn() => database.execute(db, "CREATE TABLE t (id SERIAL PRIMARY KEY, name TEXT NOT NULL, n INTEGER, f DOUBLE PRECISION, note TEXT UNIQUE, b BOOLEAN, c BYTEA)"))
show("insert", fn() => database.insert(db, "t", {"name": "a", "n": 1, "f": 1.5}))
show("insert2", fn() => database.insert(db, "t", {"name": "b", "n": 2, "note": "x", "b": true}))
show("insert3", fn() => database.insert(db, "t", {"name": "c", "n": null}))
show("insert returning null", fn() => database.insert(db, "t", {"name": "d", "n": 4}, null))
show("insert returning name", fn() => database.insert(db, "t", {"name": "r", "n": 5}, "name"))
show("insert dup", fn() => database.insert(db, "t", {"name": "e", "note": "x"}))
show("insert notnull", fn() => database.insert(db, "t", {"n": 5}))
show("insert unknown table", fn() => database.insert(db, "nope", {"name": "x"}))
show("insert unknown column", fn() => database.insert(db, "t", {"zzz": 1}))
show("insert returning bad", fn() => database.insert(db, "t", {"name": "q"}, "zzz"))
show("insert returning not ident", fn() => database.insert(db, "t", {"name": "q"}, "a b"))
show("insert blob", fn() => database.insert(db, "t", {"name": "blob", "c": database.blob([0, 1, 255])}))
show("insert list", fn() => database.insert(db, "t", [{"name": "l1", "n": null, "f": 1.5, "b": true}, {"f": 2, "name": "l2 'щ' ?", "n": 7, "b": null}]))
show("insert empty list", fn() => database.insert(db, "t", []))
show("insert list read", fn() => database.query(db, "SELECT name, n, f, b FROM t WHERE name LIKE 'l%' ORDER BY id"))
show("insert list dup", fn() => database.insert(db, "t", [{"name": "l3", "note": "l3"}, {"name": "l4", "note": "x"}]))
show("insert list names", fn() => database.insert(db, "t", [{"name": "l3"}, {"note": "l4"}]))
var rows = []
for i in range(700) { rows = rows + [{"name": "many", "n": i}] }
show("insert 700", fn() => database.insert(db, "t", rows))
show("insert 700 read", fn() => database.query(db, "SELECT count(*) AS c, sum(n) AS s FROM t WHERE name = 'many'"))
show("insert 700 gone", fn() => database.execute(db, "DELETE FROM t WHERE name = 'many' OR name LIKE 'l%'"))
show("find all", fn() => database.find(db, "t", null, "id"))
show("find ops", fn() => database.find(db, "t", {"n": database.more(1)}, "id"))
show("find like", fn() => database.find(db, "t", {"name": database.like("%a%")}, "id"))
show("find ilike", fn() => database.find(db, "t", {"name": database.ilike("A")}, "id"))
show("find in", fn() => database.find(db, "t", {"id": database.any_of([1, 3, 99])}, "id", null, 0, ["id", "name"]))
show("find not in", fn() => database.find(db, "t", {"id": database.none_of([1, 3])}, "id", 2, 1, ["id"]))
show("find is not null", fn() => database.find(db, "t", {"n": database.is_not(null)}, "-id", 2))
show("find null", fn() => database.find(db, "t", {"n": null}, "id"))
show("find bool", fn() => database.find(db, "t", {"b": true}, "id", null, 0, ["id", "b"]))
show("find blob", fn() => database.find(db, "t", {"c": database.blob([0, 1, 255])}, "id", null, 0, ["id", "c"]))
show("find unknown column", fn() => database.find(db, "t", {"zzz": 1}))
show("get", fn() => database.get(db, "t", {"id": 2}))
show("get none", fn() => database.get(db, "t", {"id": 99}))
show("count", fn() => database.count(db, "t"))
show("count where", fn() => database.count(db, "t", {"n": database.more(1)}))
show("update", fn() => database.update(db, "t", {"n": 10}, {"name": "a"}))
show("update none", fn() => database.update(db, "t", {"n": 10}, {"name": "zz"}))
show("update unique", fn() => database.update(db, "t", {"note": "x"}, {"name": "a"}))
show("delete", fn() => database.delete(db, "t", {"name": "c"}))
show("delete none", fn() => database.delete(db, "t", {"name": "zz"}))
show("query", fn() => database.query(db, "SELECT id, name FROM t ORDER BY id"))
show("query params", fn() => database.query(db, "SELECT id FROM t WHERE n > ? AND name <> ? ORDER BY id", [1, "b"]))
show("query named", fn() => database.query(db, "SELECT id FROM t WHERE n > :n AND name <> :name AND n < :n + 100 ORDER BY id", {"n": 1, "name": "b"}))
show("query named missing", fn() => database.query(db, "SELECT :a AS a, :b AS b", {"a": 1}))
show("query named extra", fn() => database.query(db, "SELECT :a AS a", {"a": 1, "z": 2}))
show("query named cast", fn() => database.query(db, "SELECT :a::int AS a, 5::int AS b", {"a": "7"}))
show("query q cast", fn() => database.query(db, "SELECT ?::int AS a", ["8"]))
show("query bare int", fn() => database.query(db, "SELECT ? AS a", [1]))
show("query bare big", fn() => database.query(db, "SELECT ? AS a, ? AS b", [2147483648, 2 ** 70]))
show("query int add", fn() => database.query(db, "SELECT ? + ? AS a", [1, 2]))
show("query bare float", fn() => database.query(db, "SELECT ? AS a", [1.5]))
show("query bare bool", fn() => database.query(db, "SELECT ? AS a, ? AS b", [true, false]))
show("query bare null", fn() => database.query(db, "SELECT ?::text AS a", [null]))
show("query bare str", fn() => database.query(db, "SELECT ? AS a", ["x"]))
show("query str utf8", fn() => database.query(db, "SELECT ? AS a, length(?) AS n", ["é€😀", "é€😀"]))
show("query blob", fn() => database.query(db, "SELECT ? AS a", [database.blob([1, 2, 255])]))
show("query array any", fn() => database.query(db, "SELECT id FROM t WHERE id = ANY(?) ORDER BY id", [[1, 2, 99]]))
show("query array text any", fn() => database.query(db, "SELECT id FROM t WHERE name = ANY(?) ORDER BY id", [["a", "b"]]))
show("query array roundtrip", fn() => database.query(db, "SELECT ? AS a", [[1, 2, 3]]))
show("query array text roundtrip", fn() => database.query(db, "SELECT ? AS a", [["a b", "c\"d", "e,f", "{g}", "\\h"]]))
show("query array nested", fn() => database.query(db, "SELECT ? AS a", [[[1, 2], [3, 4]]]))
show("query array null", fn() => database.query(db, "SELECT ? AS a", [[1, null, 3]]))
show("query array bool", fn() => database.query(db, "SELECT ? AS a", [[true, false]]))
show("query array float", fn() => database.query(db, "SELECT ? AS a", [[1.5, 2.5]]))
show("query array empty", fn() => database.query(db, "SELECT cardinality(?::int[]) AS a", [[]]))
show("query map param", fn() => database.query(db, "SELECT ? AS a", [{"a": 1}]))
show("query ?? operator", fn() => database.query(db, "SELECT '{\"a\":1}'::jsonb ?? 'a' AS a"))
show("query percent", fn() => database.query(db, "SELECT 5 % 3 AS a, 'a%b' LIKE 'a%' AS b"))
show("query in string", fn() => database.query(db, "SELECT '?' AS a, \"?\" AS b FROM (SELECT 1 AS \"?\") s", []))
show("query comment", fn() => database.query(db, "SELECT 1 AS a -- ?\n"))
show("query block comment", fn() => database.query(db, "SELECT /* ? */ 1 AS a"))
show("query dollar quote", fn() => database.query(db, "SELECT $q$ ? it's $q$ AS a"))
show("query dup cols", fn() => database.query(db, "SELECT 1 AS a, 2 AS a"))
show("query two statements", fn() => database.query(db, "SELECT 1 AS a; SELECT 2 AS b"))
show("query empty", fn() => database.query(db, ""))
show("query count mismatch", fn() => database.query(db, "SELECT ?, ?", [1]))
show("query too many", fn() => database.query(db, "SELECT ?", [1, 2]))
show("query no params", fn() => database.query(db, "SELECT ?", null))
show("query bad params", fn() => database.query(db, "SELECT ?", "x"))
show("query bad sql", fn() => database.query(db, "SELEC 1"))
show("query no table", fn() => database.query(db, "SELECT * FROM nope"))
show("query bad type", fn() => database.query(db, "SELECT ?::int", ["x"]))
show("query div zero", fn() => database.query(db, "SELECT 1/0"))
show("query bad sql type", fn() => database.query(db, 5))
show("execute ddl", fn() => database.execute(db, "CREATE TABLE u (id SERIAL PRIMARY KEY, t_id INTEGER REFERENCES t(id))"))
show("execute insert", fn() => database.execute(db, "INSERT INTO u (t_id) VALUES (1), (2)"))
show("execute fk", fn() => database.execute(db, "INSERT INTO u (t_id) VALUES (999)"))
show("execute select", fn() => database.execute(db, "SELECT * FROM u"))
show("execute update", fn() => database.execute(db, "UPDATE u SET t_id = 1"))
show("execute delete", fn() => database.execute(db, "DELETE FROM u WHERE id = ?", [1]))
show("execute drop", fn() => database.execute(db, "DROP TABLE u"))
show("execute begin", fn() => database.execute(db, "SELECT 1; SELECT 2"))
show("execute empty", fn() => database.execute(db, ""))
show("execute named", fn() => database.execute(db, "UPDATE t SET n = :n WHERE name = :name", {"n": 77, "name": "b"}))
show("transaction", fn() => database.transaction(db, [["INSERT INTO t (name) VALUES (?)", ["t1"]], ["UPDATE t SET n = ? WHERE name = ?", [1, "t1"]], ["DELETE FROM t WHERE name = ?", ["t1"]], ["CREATE TABLE tmp (a int)", []]]))
show("transaction rollback", fn() => database.transaction(db, [["INSERT INTO t (name) VALUES (?)", ["t2"]], ["INSERT INTO nope VALUES (1)", []]]))
show("transaction rolled back", fn() => database.count(db, "t", {"name": "t2"}))
show("transaction bad", fn() => database.transaction(db, [["SELECT 1"]]))
fn good(tx) {
    database.insert(tx, "t", {"name": "at1"})
    return database.get(tx, "t", {"name": "at1"})["name"]
}
fn bad(tx) {
    database.insert(tx, "t", {"name": "at2"})
    database.execute(tx, "INSERT INTO nope VALUES (1)")
}
fn after_error(tx) {
    try { database.execute(tx, "INSERT INTO nope VALUES (1)") } catch e { print("inner", e) }
    return database.query(tx, "SELECT 1")
}
fn nested(tx) {
    database.insert(tx, "t", {"name": "n1"})
    try { database.atomic(tx, fn(inner) => bad(inner)) } catch e { print("inner failed", e) }
    database.atomic(db, fn(inner) => database.insert(inner, "t", {"name": "n2"}))
    return database.find(tx, "t", {"name": database.any_of(["n1", "n2", "at2"])}, "name", null, 0, ["name"])
}
show("atomic good", fn() => database.atomic(db, fn(tx) => good(tx)))
show("atomic bad", fn() => database.atomic(db, fn(tx) => bad(tx)))
show("atomic rolled back", fn() => database.count(db, "t", {"name": "at2"}))
show("atomic aborted tx", fn() => database.atomic(db, fn(tx) => after_error(tx)))
show("atomic nested", fn() => database.atomic(db, fn(tx) => nested(tx)))
show("kind tx", fn() => database.atomic(db, fn(tx) => database.kind(tx)))
show("open scheme", fn() => database.open("mysql://x/y"))
show("open pool", fn() => database.open("@URL@", 0))
show("second handle", fn() => database.count(database.open("@URL@"), "t"))
database.close(db)
show("closed", fn() => database.query(db, "SELECT 1"))
show("close twice", fn() => database.close(db))
'''

ROWS = r'''import std.database as database
let db = database.open("@URL@")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
show("rows many", fn() => len(database.query(db, "SELECT generate_series(1, 1000) AS n")))
show("rows too many", fn() => len(database.query(db, "SELECT generate_series(1, 100001) AS n")))
database.close(db)
'''

TYPES = r'''import std.database as database
let db = database.open("@URL@")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
show("json", fn() => database.query(db, "SELECT '{\"a\": [1, 2.5, \"x\", null, true], \"b\": {}}'::jsonb AS j, '[1, 2]'::json AS k, 'null'::jsonb AS n, '\"s\"'::jsonb AS s"))
show("timestamp", fn() => database.query(db, "SELECT '2026-01-02 03:04:05'::timestamp AS a, '2026-01-02 03:04:05.5'::timestamp AS b, '2026-01-02 03:04:05.123456'::timestamp AS c, '2026-01-02 03:04:05.1'::timestamp AS d"))
show("timestamptz", fn() => database.query(db, "SELECT '2026-01-02 03:04:05+02'::timestamptz AS a, '2026-06-02 03:04:05.5+00'::timestamptz AS b, '2026-01-02 03:04:05-05:30'::timestamptz AS c"))
show("timestamptz utc", fn() => database.query(db, "SELECT ('2026-01-02 03:04:05+02'::timestamptz AT TIME ZONE 'UTC') AS a, '2026-01-02 03:04:05+02'::timestamptz = '2026-01-02 01:04:05+00'::timestamptz AS same"))
show("date time", fn() => database.query(db, "SELECT '2026-01-02'::date AS d, '03:04:05'::time AS t, '03:04:05.25'::time AS t2, '03:04:05'::time AS t3"))
show("timetz", fn() => database.query(db, "SELECT '03:04:05+02'::timetz AS a, '03:04:05.5-05:30'::timetz AS b"))
show("interval", fn() => database.query(db, "SELECT interval '1 day 2 hours' AS a, interval '00:00:01.5' AS b, interval '1 year 2 months 3 days 04:05:06' AS c, interval '-1 day' AS d, interval '-02:30:00' AS e, interval '3 days -1 hour' AS f, interval '0' AS g"))
show("numeric", fn() => database.query(db, "SELECT 1.50::numeric AS a, 12345678901234567890.123456789::numeric AS b, 'NaN'::numeric AS c, 0::numeric AS d, -0.5::numeric AS e, 1e3::numeric AS f"))
show("floats", fn() => database.query(db, "SELECT 1.5::float4 AS a, 0.1::float8 AS b, 1e22::float8 AS c, -0.0::float8 AS d, 'Infinity'::float8 AS e, 5e-324::float8 AS f"))
show("ints", fn() => database.query(db, "SELECT 1::int2 AS a, -5::int4 AS b, 9223372036854775807::int8 AS c, 7::oid AS d"))
show("bool null", fn() => database.query(db, "SELECT true AS a, false AS b, null::bool AS c, null AS d"))
show("text types", fn() => database.query(db, "SELECT 'x'::char(3) AS a, 'é'::varchar(5) AS b, 'a'::\"char\" AS c, E'tab\\there' AS d, '' AS e, 'multi\nline' AS f"))
show("uuid", fn() => database.query(db, "SELECT '123e4567-e89b-12d3-a456-426614174000'::uuid AS a"))
show("bytea", fn() => database.query(db, "SELECT '\\xdeadbeef'::bytea AS a, ''::bytea AS b, 'abc'::bytea AS c"))
show("arrays", fn() => database.query(db, "SELECT ARRAY[1,2,3] AS a, ARRAY[1,NULL,3] AS b, ARRAY['a','b c','d\"e',NULL,'NULL'] AS c, ARRAY[true,false] AS d, ARRAY[1.5,2.5]::float8[] AS e, ARRAY[[1,2],[3,4]] AS f, '{}'::int[] AS g, ARRAY[1,2]::int8[] AS h, ARRAY[1,2]::int2[] AS i, ARRAY['x']::varchar[] AS j"))
show("arrays other", fn() => database.query(db, "SELECT ARRAY[1.5,2.5]::numeric[] AS a, ARRAY['2026-01-02']::date[] AS b"))
show("money", fn() => database.query(db, "SELECT 12.5::money AS a"))
show("inet", fn() => database.query(db, "SELECT '10.0.0.1'::inet AS a, 'ab:cd:ef:01:02:03'::macaddr AS b"))
show("range", fn() => database.query(db, "SELECT int4range(1, 5) AS a"))
show("xml bit", fn() => database.query(db, "SELECT B'101' AS a, '<a/>'::xml AS b"))
show("unicode", fn() => database.query(db, "SELECT 'é€😀' AS a, length('é€😀') AS n, octet_length('é€😀') AS m"))
fn length_of(rows) { return len(rows[0]["a"]) }
show("long text", fn() => length_of(database.query(db, "SELECT repeat('abcdefghij', 100000) AS a")))
show("json table", fn() => database.execute(db, "CREATE TABLE j (id serial primary key, doc jsonb, tags text[], at timestamptz, d date)"))
show("json insert", fn() => database.execute(db, "INSERT INTO j (doc, tags, at, d) VALUES (?::jsonb, ?, ?::timestamptz, ?::date)", ["{\"k\": [1, 2]}", ["a", "b"], "2026-03-04 05:06:07+00", "2026-03-04"]))
show("json read", fn() => database.query(db, "SELECT doc, tags, at, d FROM j"))
show("json ops", fn() => database.query(db, "SELECT doc->'k'->>1 AS second, doc @> '{\"k\": [1]}' AS has FROM j"))
database.close(db)
'''

ORM_MIGRATIONS = r'''import std.database as database
import std.files as files
import std.string as string
let db = database.open("@URL@")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
let Post = database.model(db, "post", {"title": "text", "views": "int?", "score": "float?", "live": "bool?", "meta": "json?", "at": "time?"})
print(database.query(db, "SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_name = 'post' ORDER BY ordinal_position"))
show("save", fn() => database.save(Post, {"title": "first", "views": 3, "score": 1.5, "live": true, "meta": {"tags": ["a", "b"], "n": 1, "s": "x, y: z"}, "at": "2026-01-02 03:04:05"}))
show("save min", fn() => database.save(Post, {"title": "second"}))
show("save update", fn() => database.save(Post, {"id": 2, "title": "second!", "views": 10, "live": false}))
show("save update only id", fn() => database.save(Post, {"id": 2}))
show("save missing title", fn() => database.save(Post, {"views": 1}))
show("save null json", fn() => database.save(Post, {"title": "nj", "meta": null}))
show("save json list", fn() => database.save(Post, {"title": "jl", "meta": [1, 2.5, "é", null, true, {}]}))
show("load", fn() => database.load(Post, 1))
show("load 2", fn() => database.load(Post, 2))
show("load missing", fn() => database.load(Post, 99))
show("all", fn() => database.all(Post))
show("all where", fn() => database.all(Post, {"views": database.more(2)}))
show("all ilike", fn() => database.all(Post, {"title": database.ilike("FIRST")}))
show("all order", fn() => database.all(Post, null, "-id", 2, 1))
show("remove", fn() => database.remove(Post, 2))
show("remove again", fn() => database.remove(Post, 2))
show("count after", fn() => database.count(db, "post"))
fn made(m) { return "made" }
show("model again", fn() => made(database.model(db, "post", {"title": "text"})))
show("model bad type", fn() => database.model(db, "p2", {"a": "bigint"}))
let M = "@DIR@"
files.write_text(M + "/001_create_users.sql", "CREATE TABLE users (id SERIAL PRIMARY KEY, name TEXT NOT NULL);\nINSERT INTO users (name) VALUES ('a;b');\n-- a comment; with semicolon\nINSERT INTO users (name) VALUES ('it''s');\nCREATE FUNCTION f() RETURNS int AS $body$ SELECT 1; SELECT 2 $body$ LANGUAGE sql;")
files.write_text(M + "/001_create_users.down.sql", "DROP FUNCTION f();\nDROP TABLE users;")
files.write_text(M + "/002_add_email.sql", "ALTER TABLE users ADD COLUMN email TEXT;\r\nCREATE INDEX users_email ON users (email);\r\n")
files.write_text(M + "/002_add_email.down.sql", "DROP INDEX users_email;\nALTER TABLE users DROP COLUMN email;")
files.write_text(M + "/003_posts.sql", "CREATE TABLE posts (id SERIAL PRIMARY KEY, user_id INTEGER REFERENCES users(id), body TEXT);")
show("version before", fn() => database.schema_version(db))
show("status before", fn() => database.migration_status(db, M))
show("migrate to 1", fn() => database.migrate(db, M, 1))
show("migrate rest", fn() => database.migrate(db, M))
show("migrate again", fn() => database.migrate(db, M))
show("applied", fn() => database.query(db, "SELECT version, name, checksum, length(applied_at) >= 25 AS stamp FROM yumiscript_migrations ORDER BY version"))
show("users", fn() => database.query(db, "SELECT * FROM users ORDER BY id"))
show("rollback no down", fn() => database.rollback(db, M))
files.write_text(M + "/003_posts.down.sql", "DROP TABLE posts;")
show("rollback 1", fn() => database.rollback(db, M))
show("rollback all", fn() => database.rollback(db, M, 5))
show("tables", fn() => database.query(db, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_name IN ('users', 'posts', 'yumiscript_migrations') ORDER BY table_name"))
show("migrate all again", fn() => database.migrate(db, M))
files.write_text(M + "/002_add_email.sql", "ALTER TABLE users ADD COLUMN email2 TEXT;")
show("changed", fn() => database.migrate(db, M))
let L = [{"version": 12, "name": "second", "sql": "CREATE TABLE two (a INTEGER); INSERT INTO two VALUES (2)", "down": "DROP TABLE two"}, {"version": 11, "name": "first", "sql": "CREATE TABLE one (a INTEGER)"}]
show("list older", fn() => database.migrate(db, L))
let db2 = database.open("@URL@")
show("failing migration", fn() => database.migrate(db2, [{"version": 20, "name": "bad", "sql": "CREATE TABLE ok20 (a); INSERT INTO nope VALUES (1)"}]))
show("failing left nothing", fn() => database.query(db2, "SELECT table_name FROM information_schema.tables WHERE table_name = 'ok20'"))
show("version", fn() => database.schema_version(db2))
database.close(db)
'''

OPEN = r'''import std.database as database
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn count_rows(url) {
    let h = database.open(url)
    let n = database.query(h, "SELECT 1 AS n")
    database.close(h)
    return n
}
show("refused", fn() => database.open("postgresql://postgres@127.0.0.1:1/x"))
show("refused postgres scheme", fn() => database.open("postgres://postgres@127.0.0.1:1/x"))
show("no database", fn() => database.open("@BASE@nodb"))
show("no role", fn() => database.open("postgresql://nobody@127.0.0.1:@PORT@/postgres"))
show("ok", fn() => count_rows("@BASE@postgres"))
show("ok postgres scheme", fn() => count_rows("postgres://postgres@127.0.0.1:@PORT@/postgres"))
show("ok sslmode disable", fn() => count_rows("@BASE@postgres?sslmode=disable"))
show("ok sslmode allow", fn() => count_rows("@BASE@postgres?sslmode=allow"))
show("ok connect_timeout", fn() => count_rows("@BASE@postgres?connect_timeout=3"))
show("ok percent user", fn() => count_rows("postgresql://%70ostgres@127.0.0.1:@PORT@/%70ostgres"))
show("ok dbname defaults to user", fn() => count_rows("postgresql://postgres@127.0.0.1:@PORT@"))
show("ok empty password", fn() => count_rows("postgresql://postgres:@127.0.0.1:@PORT@/postgres"))
show("pool bad", fn() => database.open("@BASE@postgres", 0))
show("scheme", fn() => database.open("mysql://x/y"))
show("kind", fn() => database.kind(database.open("@BASE@postgres")))
'''

OPEN_ERRORS = r'''import std.database as database
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn count_rows(url) {
    let h = database.open(url)
    let n = database.query(h, "SELECT 1 AS n")
    database.close(h)
    return n
}
show("bad port", fn() => database.open("postgresql://postgres@127.0.0.1:x/postgres"))
show("bad sslmode", fn() => database.open("@BASE@postgres?sslmode=sometimes"))
show("bad timeout", fn() => database.open("@BASE@postgres?connect_timeout=x"))
show("unknown parameter", fn() => database.open("@BASE@postgres?application_name=x"))
show("no host", fn() => database.open("postgresql:///postgres"))
'''

BACKUP = r'''import std.database as database
import std.files as files
import std.string as string
let D = "@DIR@"
let db = database.open("@URL@")
fn clean(e) { return string.replace(str(e), D, "<D>") }
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", clean(e)) }
}
database.execute(db, "CREATE TABLE t (a INTEGER, b TEXT)")
database.execute(db, "INSERT INTO t VALUES (1, 'x'), (2, 'é')")
files.write_text(D + "/scratch.sqlite", "not a postgres dump")
show("backup", fn() => database.backup(db, D + "/b.dump"))
show("backup exists", fn() => database.backup(db, D + "/b.dump"))
show("backup size", fn() => files.exists(D + "/b.dump"))
show("backup bad dest", fn() => database.backup(db, 5))
show("backup missing parent", fn() => database.backup(db, D + "/nodir/b.dump"))
show("change", fn() => database.execute(db, "DELETE FROM t WHERE a = 1; INSERT INTO t VALUES (3, 'later')"))
show("rows before restore", fn() => database.query(db, "SELECT * FROM t ORDER BY a"))
show("restore no replace", fn() => database.restore(db, D + "/b.dump"))
show("restore missing", fn() => database.restore(db, D + "/nosuch.dump", true))
show("restore", fn() => database.restore(db, D + "/b.dump", true))
show("rows after restore", fn() => database.query(db, "SELECT * FROM t ORDER BY a"))
show("restore garbage", fn() => database.restore(db, D + "/scratch.sqlite", true))
database.close(db)
'''

AUTH = r'''import std.database as database
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn count_rows(url) {
    let h = database.open(url)
    let n = database.query(h, "SELECT current_user AS u")
    database.close(h)
    return n
}
show("scram", fn() => count_rows("postgresql://scram_user:p%40ss%20w%2Frd%25@127.0.0.1:@PORT@/postgres"))
show("scram wrong", fn() => count_rows("postgresql://scram_user:wrong@127.0.0.1:@PORT@/postgres"))
show("scram none", fn() => count_rows("postgresql://scram_user@127.0.0.1:@PORT@/postgres"))
show("md5", fn() => count_rows("postgresql://md5_user:md5%20pass@127.0.0.1:@PORT@/postgres"))
show("md5 wrong", fn() => count_rows("postgresql://md5_user:wrong@127.0.0.1:@PORT@/postgres"))
show("clear", fn() => count_rows("postgresql://clear_user:clear%20pass@127.0.0.1:@PORT@/postgres"))
show("clear wrong", fn() => count_rows("postgresql://clear_user:wrong@127.0.0.1:@PORT@/postgres"))
show("trust", fn() => count_rows("postgresql://postgres@127.0.0.1:@PORT@/postgres"))
'''

TLS = r'''import std.database as database
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn tls_state(url) {
    let h = database.open(url)
    let r = database.query(h, "SELECT ssl, version, cipher IS NOT NULL AS has_cipher FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
    database.close(h)
    return r
}
let B = "@BASE@postgres"
show("verify-full ca", fn() => tls_state(B + "?sslmode=verify-full&sslrootcert=@CA@"))
show("verify-ca ca", fn() => tls_state(B + "?sslmode=verify-ca&sslrootcert=@CA@"))
show("require ca", fn() => tls_state(B + "?sslmode=require&sslrootcert=@CA@"))
show("prefer ca", fn() => tls_state(B + "?sslrootcert=@CA@"))
show("disable", fn() => tls_state(B + "?sslmode=disable"))
show("wrong ca", fn() => tls_state(B + "?sslmode=verify-full&sslrootcert=@OTHER@"))
show("no ca file", fn() => tls_state(B + "?sslmode=verify-full&sslrootcert=@NOSUCH@"))
show("untrusted default roots", fn() => tls_state(B + "?sslmode=require"))
show("prefer untrusted", fn() => tls_state(B))
'''



NO_HELPER = r'''import std.database as database
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn state(url) {
    let h = database.open(url)
    let r = database.query(h, "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
    database.close(h)
    return r
}
show("plain server, prefer", fn() => state("@PLAINURL@"))
show("plain server, disable", fn() => state("@PLAINURL@?sslmode=disable"))
show("tls server, prefer", fn() => state("@TLSURL@"))
show("tls server, require", fn() => state("@TLSURL@?sslmode=require"))
show("tls server, verify-full", fn() => state("@TLSURL@?sslmode=verify-full&sslrootcert=@CA@"))
show("tls server, disable", fn() => state("@TLSURL@?sslmode=disable"))
'''

PREFER_FALLBACK = r'''import std.database as database
fn state(url) {
    let h = database.open(url)
    let r = database.query(h, "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
    database.close(h)
    return r
}
print(state("@PLAINURL@"))
print(state("@PLAINURL@?sslmode=prefer"))
'''


class PgCase(ClassCase):
    plain = None
    secure = None
    bindir = None
    helpers = None
    skip_reason = None

    @classmethod
    def setUpClass(cls):
        reason = pg_server.available()
        if reason:
            raise unittest.SkipTest(reason)
        super().setUpClass()
        cls.bindir = pg_server.bindir()
        try:
            cls.helpers = appsupport.helper_dir()
        except unittest.SkipTest as skipped:
            cls.helpers = None
            cls.skip_reason = str(skipped)
        cls.plain = pg_server.TempPostgres().__enter__()
        cls.addClassCleanup(cls.plain.__exit__, None, None, None)
        cls.tmp_root = Path(cls.plain.tmp)
        cls.prepare_roles()
        cls.secure = pg_server.TempPostgres().__enter__()
        cls.addClassCleanup(cls.secure.__exit__, None, None, None)
        cls.prepare_tls()

    @classmethod
    def prepare_roles(cls):
        import psycopg
        with psycopg.connect(cls.plain.url("postgres"), autocommit=True) as conn:
            conn.execute("SET password_encryption = 'scram-sha-256'")
            conn.execute("CREATE ROLE scram_user LOGIN PASSWORD 'p@ss w/rd%'")
            conn.execute("SET password_encryption = 'md5'")
            conn.execute("CREATE ROLE md5_user LOGIN PASSWORD 'md5 pass'")
            conn.execute("CREATE ROLE clear_user LOGIN PASSWORD 'clear pass'")
        data = Path(cls.plain.tmp) / "data"
        hba = data / "pg_hba.conf"
        hba.write_text("host all scram_user 127.0.0.1/32 scram-sha-256\nhost all md5_user 127.0.0.1/32 md5\nhost all clear_user 127.0.0.1/32 password\n" + hba.read_text())
        cls.plain.run("pg_ctl", "-D", str(data), "reload")

    @classmethod
    def prepare_tls(cls):
        import psycopg
        import pwd
        if shutil.which("openssl") is None:
            cls.tls_reason = "openssl is not installed (needed to make the test certificates)"
            return
        cls.tls_reason = None
        certs = Path(cls.plain.tmp) / "certs"
        certs.mkdir()
        run = lambda *a: subprocess.run(a, check=True, capture_output=True, cwd=certs)
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.crt", "-days", "2", "-subj", "/CN=YumiScript test CA")
        run("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr", "-subj", "/CN=localhost")
        (certs / "ext.cnf").write_text("subjectAltName=IP:127.0.0.1,DNS:localhost\n")
        run("openssl", "x509", "-req", "-in", "server.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial", "-out", "server.crt", "-days", "2", "-extfile", "ext.cnf")
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "other.key", "-out", "other.crt", "-days", "2", "-subj", "/CN=Other CA")
        cls.ca = str(certs / "ca.crt")
        cls.other = str(certs / "other.crt")
        data = Path(cls.secure.tmp) / "data"
        for name in ("server.crt", "server.key"):
            target = data / name
            shutil.copy(certs / name, target)
            if os.geteuid() == 0:
                os.chown(target, pwd.getpwnam(pg_server.os_user()).pw_uid, pwd.getpwnam(pg_server.os_user()).pw_gid)
            os.chmod(target, 0o600)
        with psycopg.connect(cls.secure.url("postgres"), autocommit=True) as conn:
            conn.execute("ALTER SYSTEM SET ssl_cert_file = 'server.crt'")
            conn.execute("ALTER SYSTEM SET ssl_key_file = 'server.key'")
            conn.execute("ALTER SYSTEM SET ssl = 'on'")
            conn.execute("SELECT pg_reload_conf()")
        import time
        deadline = time.time() + 10
        while time.time() < deadline:
            with psycopg.connect(cls.secure.url("postgres") + "?sslmode=require") as conn:
                if conn.execute("SELECT current_setting('ssl')").fetchone()[0] == "on":
                    return
            time.sleep(0.2)
        cls.tls_reason = "the test server did not turn TLS on"

    # ---- helpers
    def recreate(self, server, name):
        import psycopg
        with psycopg.connect(server.url("postgres"), autocommit=True) as conn:
            conn.execute('DROP DATABASE IF EXISTS "%s"' % name)
            conn.execute('CREATE DATABASE "%s"' % name)

    def fill(self, text, server, name, directory):
        base = "postgresql://postgres@127.0.0.1:%d/" % server.port
        plain = "postgresql://postgres@127.0.0.1:%d/postgres" % self.plain.port
        secure = "postgresql://postgres@127.0.0.1:%d/postgres" % self.secure.port
        out = (text.replace("@URL@", base + name).replace("@BASE@", base).replace("@PORT@", str(server.port)).replace("@DIR@", str(directory))
               .replace("@PLAINURL@", plain).replace("@TLSURL@", secure))
        if getattr(self, "ca", None):
            out = out.replace("@CA@", self.ca).replace("@OTHER@", self.other).replace("@NOSUCH@", str(self.tmp / "nosuch.crt"))
        return out

    def run_reference(self, source):
        env = dict(os.environ)
        env["PATH"] = self.bindir + os.pathsep + env.get("PATH", "")
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=600)
        return done

    def native_env(self, helpers=True, stress=False):
        env = {"PATH": self.bindir + os.pathsep + "/usr/bin:/bin"}
        if os.environ.get("LD_LIBRARY_PATH"):
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]  # pg_dump of an isolated PostgreSQL install finds its libpq here
        if helpers and self.helpers is not None:
            env["YUMI_HELPER_DIR"] = str(self.helpers)
        if stress:
            env["YUMI_GC_STRESS"] = "3"
        return env

    def run_native(self, binary, helpers=True, stress=False):
        return subprocess.run([str(binary)], capture_output=True, text=True, env=self.native_env(helpers, stress), cwd="/", timeout=900)

    def fresh(self, server, name):
        self.recreate(server, name)
        directory = self.tmp / ("dir_" + name)
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir()
        return directory

    def same(self, text, name, server=None, status=0, stress=True):
        """The reference and the native build (normal and, unless stress is false, under GC stress) print the same; the database and the directory (@DIR@) are made
        again before each run.  Returns an object whose stdout is the reference's output without the source positions (the native errors carry none after strip_positions)."""
        server = server or self.plain
        directory = self.fresh(server, name)
        source = self.snippet(self.fill(text, server, name, directory), name)
        reference = self.run_reference(source)
        self.assertEqual(reference.returncode, status, reference.stderr[-600:])
        binary = self.build_v3(source, name)
        wanted = strip_positions(reference.stdout)
        for stressed in ((False, True) if stress else (False,)):
            self.fresh(server, name)
            done = self.run_native(binary, stress=stressed)
            self.assertEqual(done.returncode, status, done.stderr[-600:])
            self.assertEqual(strip_positions(done.stdout), wanted, name + (" under GC stress" if stressed else ""))
        return types.SimpleNamespace(stdout=wanted)


class NativePostgresTests(PgCase):
    def test_row_limits_match_the_reference(self):
        done = self.same(ROWS, "pg_rows", stress=False)
        self.assertIn("rows many 1000", done.stdout)
        self.assertIn("rows too many ERR std.database.query: query returned too many rows; add LIMIT", done.stdout)

    def test_api_matches_the_reference(self):
        done = self.same(API, "pg_api")
        out = done.stdout
        self.assertIn("insert dup ERR std.database.insert: database error 23505: duplicate key value violates unique constraint", out)
        self.assertIn("query named missing ERR std.database.query: database error: query parameter missing: b", out)
        self.assertIn("atomic aborted tx", out)
        self.assertIn("query array roundtrip [{a: [1, 2, 3]}]", out)
        self.assertGreaterEqual(out.count("\n"), 100)

    def test_value_types_match_the_reference(self):
        done = self.same(TYPES, "pg_types")
        self.assertIn("a: [1, 2, 3]", done.stdout)
        self.assertIn("long text 1000000", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 26)

    def test_orm_and_migrations_match_the_reference(self):
        done = self.same(ORM_MIGRATIONS, "pg_orm", stress=False)
        self.assertIn("migrate rest [2, 3]", done.stdout)
        self.assertIn("was changed after it was applied", done.stdout)
        self.assertIn("failing migration ERR std.database.migrate: database error 42601: syntax error at end of input", done.stdout)

    def test_open_urls_and_connection_errors_match_the_reference(self):
        done = self.same(OPEN, "pg_open", stress=False)
        self.assertIn("refused ERR std.database.open: database error: connection failed: connection to server at \"127.0.0.1\", port 1 failed: Connection refused", done.stdout)
        self.assertIn('failed: FATAL:  database "nodb" does not exist', done.stdout)
        self.assertIn("ok postgres scheme [{n: 1}]", done.stdout)

    def test_url_errors_are_explicit(self):
        # libpq's own texts differ (and libpq accepts more: unix sockets, application_name ...): the native texts are fixed here
        source = self.snippet(self.fill(OPEN_ERRORS, self.plain, "postgres", self.tmp), "pg_open_errors")
        binary = self.build_v3(source, "pg_open_errors")
        done = self.run_native(binary, helpers=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        # each failure carries the call site of database.open; checked against the snippet and removed (tests/call_sites.py)
        done.stdout = strip_checked(done.stdout, {source.name: source.read_text()})
        self.assertIn('bad port ERR std.database.open: database error: connection is bad: invalid integer value "x" for connection option "port"', done.stdout)
        self.assertIn('bad sslmode ERR std.database.open: database error: connection is bad: invalid sslmode value: "sometimes"', done.stdout)
        self.assertIn('bad timeout ERR std.database.open: database error: invalid connect_timeout value: "x"', done.stdout)
        self.assertIn('unknown parameter ERR std.database.open: database error: unsupported connection parameter "application_name" in the URL', done.stdout)
        self.assertIn("no host ERR std.database.open: database error: the URL needs a host (unix sockets are not supported by the native std.database)", done.stdout)

    def test_long_values(self):
        # a value of megabytes comes back whole; one over 64 MB is an error of its own query, and in a transaction the later ones say that it is lost
        source = self.snippet(self.fill(LONG_VALUES, self.plain, "pg_long", self.fresh(self.plain, "pg_long")), "pg_long")
        done = self.run_native(self.build_v3(source, "pg_long"))
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        row = "a row of the answer has 70000006 bytes, more than the limit of 67108864: ask for fewer columns, or for parts with substr()"
        said = strip_positions(done.stdout).splitlines()
        self.assertEqual(said[:7], ["text 32768 true", "bytes 32768 true", "text 65536 true", "bytes 65536 true", "text 5000000 true", "bytes 5000000 true", "too long ERR std.database.query: database error: " + row], said)
        self.assertEqual(said[7:], ["after 1", "part xxx", "rows [{a: kept}]"], said)

    def test_authentication_methods_match_the_reference(self):
        done = self.same(AUTH, "pg_auth", stress=False)
        self.assertIn("scram [{u: scram_user}]", done.stdout)
        self.assertIn("md5 [{u: md5_user}]", done.stdout)
        self.assertIn("clear [{u: clear_user}]", done.stdout)
        self.assertIn("scram none ERR std.database.open: database error: connection failed: connection to server at \"127.0.0.1\", port %d failed: fe_sendauth: no password supplied" % self.plain.port, done.stdout)
        self.assertIn("password authentication failed", done.stdout)

    def test_backup_and_restore_match_the_reference(self):
        if shutil.which("pg_dump", path=self.bindir) is None or shutil.which("pg_restore", path=self.bindir) is None:
            self.skipTest("pg_dump / pg_restore are not installed")
        done = self.same(BACKUP, "pg_backup", stress=False)
        self.assertIn("rows after restore [{a: 1, b: x}, {a: 2, b: \u00e9}]", done.stdout)
        self.assertIn("backup exists ERR std.database.backup: backup target already exists", done.stdout)
        self.assertIn("restore no replace ERR std.database.restore: restoring into PostgreSQL drops existing objects; pass replace=true", done.stdout)

    def test_backup_without_the_client_tools_is_the_reference_error(self):
        text = BACKUP.split('show("backup missing parent"')[0] + 'show("backup", fn() => database.backup(db, D + "/b.dump"))\nshow("restore", fn() => database.restore(db, D + "/c.dump", true))\n'
        directory = self.fresh(self.plain, "pg_backup_none")
        (directory / "c.dump").write_text("not a dump")
        source = self.snippet(self.fill(text, self.plain, "pg_backup_none", directory), "pg_backup_none")
        env = dict(os.environ)
        env["PATH"] = "/nonexistent"
        reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=300)
        binary = self.build_v3(source, "pg_backup_none")
        directory = self.fresh(self.plain, "pg_backup_none")
        (directory / "c.dump").write_text("not a dump")
        done = subprocess.run([str(binary)], capture_output=True, text=True, env={"PATH": "/nonexistent"}, cwd="/", timeout=300)
        self.assertEqual(same_text(done.stdout), same_text(reference.stdout))
        self.assertIn("pg_dump is not installed (install the PostgreSQL client tools)", done.stdout)
        self.assertIn("pg_restore is not installed (install the PostgreSQL client tools)", done.stdout)

    def test_prefer_uses_plain_when_the_server_has_no_tls(self):
        if self.helpers is None:
            self.skipTest(self.skip_reason)
        source = self.snippet(self.fill(PREFER_FALLBACK, self.plain, "postgres", self.tmp), "pg_prefer_fallback")
        binary = self.build_v3(source, "pg_prefer_fallback")
        done = self.run_native(binary)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.count("[{ssl: false}]"), 2, done.stdout)


class NativePostgresTlsTests(PgCase):
    def setUp(self):
        super().setUp()
        if self.helpers is None:
            self.skipTest(self.skip_reason)
        if self.tls_reason:
            self.skipTest(self.tls_reason)

    def test_tls_through_the_helper_with_a_verified_certificate(self):
        source = self.snippet(self.fill(TLS, self.secure, "postgres", self.tmp), "pg_tls")
        binary = self.build_v3(source, "pg_tls")
        done = self.run_native(binary)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = dict(l.split(" [", 1) if " [" in l else (l.split(" ERR", 1)[0], "ERR" + l.split(" ERR", 1)[1]) for l in done.stdout.splitlines())
        for label in ("verify-full ca", "verify-ca ca", "require ca", "prefer ca"):
            self.assertTrue(lines[label].startswith("{ssl: true, version: TLSv1."), (label, lines[label]))
        self.assertTrue(lines["disable"].startswith("{ssl: false"), lines["disable"])
        self.assertIn("x509: certificate signed by unknown authority", lines["wrong ca"])
        self.assertIn("no such file", lines["no ca file"])
        self.assertIn("x509: certificate signed by unknown authority", lines["untrusted default roots"])
        self.assertIn("x509: certificate signed by unknown authority", lines["prefer untrusted"])

    def test_without_the_helper_nothing_is_downgraded(self):
        source = self.snippet(self.fill(NO_HELPER, self.secure, "postgres", self.tmp), "pg_no_helper")
        binary = self.build_v3(source, "pg_no_helper")
        done = self.run_native(binary, helpers=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        done.stdout = strip_checked(done.stdout, {source.name: source.read_text()})
        self.assertIn("plain server, prefer [{ssl: false}]", done.stdout)
        self.assertIn("plain server, disable [{ssl: false}]", done.stdout)
        self.assertIn("tls server, prefer ERR std.database.open: database error: the server offers TLS but the yhp-tls helper was not found", done.stdout)
        self.assertIn("tls server, require ERR std.database.open: database error: sslmode=require needs the yhp-tls helper", done.stdout)
        self.assertIn("tls server, verify-full ERR std.database.open: database error: sslmode=verify-full needs the yhp-tls helper", done.stdout)
        self.assertIn("tls server, disable [{ssl: false}]", done.stdout)


if __name__ == "__main__":
    unittest.main()
