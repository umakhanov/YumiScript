"""Round 10 of stage H: the rest of the reference's std.database in the native program, over SQLite (selfhost/std/database.yus).

Each program below is run by the Python reference (`yumiscript run`) and natively (normal, GC stress, --no-opt) and the printed lines must be identical: named SQL parameters
(map parameters, every error sqlite3 raises for them), blob, the simple ORM (model, save, load, all, remove; json / bool / optional columns), migrations (a directory
with .down.sql files and a list; checksums, ordering and change errors, rollback, status), backup and restore (path and handle, missing and damaged files).  The
programs make a fresh directory per run (run0, run1, ...) because the four runs share one base directory, and print error texts with that directory replaced.
What cannot be the same is listed in the head of selfhost/std/database.yus and in docs/stages/h.md.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_database_full
"""
import sys
import unittest

from test_native_sqlite import SqliteCase

NAMED_BLOB = r'''import std.database as database
import std.files as files
import std.string as string
var run = 0
while files.exists("@BASE@/run" + str(run)) { run = run + 1 }
let D = "@BASE@/run" + str(run)
let db = database.open(D + "/a.sqlite")
fn clean(e) { return string.replace(str(e), D, "<D>") }
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", clean(e)) }
}
database.execute(db, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, n INTEGER, f REAL, c BLOB)")
show("named insert", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:name, :n)", {"name": "a", "n": 1}))
show("named twice", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:x, :x)", {"x": 7}))
show("named missing", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:name, :n)", {"name": "a"}))
show("named extra", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:name, :n)", {"name": "b", "n": 2, "zzz": 9}))
show("named at dollar", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (@name, $n)", {"name": "c", "n": 3}))
show("named mixed q first", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (?, :n)", {"n": 3}))
show("named mixed q second", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:name, ?)", {"name": "x"}))
show("named plain with map", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (?, ?)", {"a": 1}))
show("named with list", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:name, :n)", ["l", 4]))
show("named with short list", fn() => database.execute(db, "INSERT INTO t (name, n) VALUES (:name, :n)", ["l"]))
show("map no params", fn() => database.query(db, "SELECT 1 AS x", {"a": 1}))
show("map empty", fn() => database.query(db, "SELECT 1 AS x", {}))
show("map list value", fn() => database.query(db, "SELECT :a AS x", {"a": [1]}))
show("map numbered", fn() => database.query(db, "SELECT ?1 AS x, :n AS y", {"n": 1}))
show("map numbered ok", fn() => database.query(db, "SELECT ?1 AS x, ?2 AS y", {"1": 10, "2": 20}))
show("map int keys", fn() => database.query(db, "SELECT :a AS x", {1: 2}))
show("named query", fn() => database.query(db, "SELECT name, n FROM t WHERE n >= :lo AND n <= :hi ORDER BY n", {"lo": 2, "hi": 4}))
show("named in string", fn() => database.query(db, "SELECT ':a' AS x, \"@b\" AS y, 'it''s :c' AS z", {}))
show("named in comment", fn() => database.query(db, "SELECT 1 AS x -- :nope\n", {}))
show("named null", fn() => database.query(db, "SELECT :a IS NULL AS x", {"a": null}))
show("named bool", fn() => database.query(db, "SELECT :a AS x, :b AS y", {"a": true, "b": false}))
show("named big int", fn() => database.query(db, "SELECT :a AS x", {"a": 2 ** 70}))
show("named two errors", fn() => database.query(db, "SELECT :a AS x, :b AS y", {"a": [1]}))
show("named transaction", fn() => database.transaction(db, [["INSERT INTO t (name, n) VALUES (:a, :b)", {"a": "tx", "b": 9}], ["DELETE FROM t WHERE name = :a", {"a": "tx"}]]))
show("named atomic", fn() => database.atomic(db, fn(tx) => database.execute(tx, "UPDATE t SET n = :n WHERE name = :name", {"n": 100, "name": "a"})))
show("named after", fn() => database.get(db, "t", {"name": "a"}))
show("named params number", fn() => database.query(db, "SELECT :a AS x", 5))

show("blob ok", fn() => database.execute(db, "INSERT INTO t (name, c) VALUES (?, ?)", ["blob1", database.blob([0, 1, 2, 255])]))
show("blob empty", fn() => database.execute(db, "INSERT INTO t (name, c) VALUES (?, ?)", ["blob2", database.blob([])]))
show("blob named", fn() => database.execute(db, "INSERT INTO t (name, c) VALUES (:n, :b)", {"n": "blob3", "b": database.blob([9, 8, 7])}))
show("blob insert helper", fn() => database.insert(db, "t", {"name": "blob4", "c": database.blob([4, 4])}))
show("blob read", fn() => database.query(db, "SELECT name, c, length(c) AS len, typeof(c) AS ty FROM t WHERE c IS NOT NULL ORDER BY id"))
show("blob find", fn() => database.find(db, "t", {"c": database.blob([9, 8, 7])}, null, null, 0, ["name"]))
show("blob update", fn() => database.update(db, "t", {"c": database.blob([5])}, {"name": "blob1"}))
show("blob read again", fn() => database.get(db, "t", {"name": "blob1"}))
show("blob bad range", fn() => database.blob([256]))
show("blob negative", fn() => database.blob([-1]))
show("blob bool", fn() => database.blob([true]))
show("blob float", fn() => database.blob([1.0]))
show("blob text", fn() => database.blob("ab"))
show("blob null", fn() => database.blob(null))
show("blob int", fn() => database.blob(5))
show("list param", fn() => database.query(db, "SELECT ?", [[1, 2]]))
database.close(db)
'''

ORM = r'''import std.database as database
import std.files as files
import std.string as string
var run = 0
while files.exists("@BASE@/run" + str(run)) { run = run + 1 }
let D = "@BASE@/run" + str(run)
let db = database.open(D + "/a.sqlite")
fn clean(e) { return string.replace(str(e), D, "<D>") }
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", clean(e)) }
}
show("model empty", fn() => database.model(db, "post", {}))
show("model not map", fn() => database.model(db, "post", [1]))
show("model bad type", fn() => database.model(db, "post", {"title": "string"}))
show("model id column", fn() => database.model(db, "post", {"id": "int"}))
show("model non-str type", fn() => database.model(db, "post", {"title": 5}))
show("model bad name", fn() => database.model(db, "post", {"ti tle": "text"}))
show("model bad table", fn() => database.model(db, "po st", {"title": "text"}))
show("model bad target", fn() => database.model(5, "post", {"title": "text"}))
let Post = database.model(db, "post", {"title": "text", "views": "int?", "score": "float?", "live": "bool?", "meta": "json?", "at": "time?"})
print(database.query(db, "SELECT name, type, \"notnull\" AS nn FROM pragma_table_info('post') ORDER BY cid"))
let Again = database.model(db, "post", {"title": "text", "views": "int?", "score": "float?", "live": "bool?", "meta": "json?", "at": "time?"})
show("save insert", fn() => database.save(Post, {"title": "first", "views": 3, "score": 1.5, "live": true, "meta": {"tags": ["a", "b"], "n": 1, "s": "x, y: z"}, "at": "2026-01-02T03:04:05"}))
show("save insert min", fn() => database.save(Post, {"title": "second"}))
show("save unknown keys", fn() => database.save(Post, {"title": "third", "nope": 1, "also": 2}))
show("save update", fn() => database.save(Post, {"id": 2, "title": "second!", "views": 10}))
show("save update only id", fn() => database.save(Post, {"id": 2}))
show("save empty", fn() => database.save(Post, {}))
show("save null id", fn() => database.save(Post, {"id": null, "title": "viaid"}))
show("save missing title", fn() => database.save(Post, {"views": 1}))
show("save not map", fn() => database.save(Post, [1]))
show("save not model", fn() => database.save(db, {"title": "x"}))
show("save null json", fn() => database.save(Post, {"title": "nj", "meta": null}))
show("save json list", fn() => database.save(Post, {"title": "jl", "meta": [1, 2.5, "é", null, true, {}]}))
show("load", fn() => database.load(Post, 1))
show("load bool false", fn() => database.save(Post, {"title": "lf", "live": false}))
show("load 2", fn() => database.load(Post, 2))
show("load missing", fn() => database.load(Post, 99))
show("load bad id", fn() => database.load(Post, [1]))
show("load not model", fn() => database.load(5, 1))
show("raw json text", fn() => database.query(db, "SELECT id, meta FROM post WHERE meta IS NOT NULL ORDER BY id"))
show("all", fn() => database.all(Post))
show("all where", fn() => database.all(Post, {"views": database.more(2)}))
show("all order", fn() => database.all(Post, null, "-id"))
show("all order empty", fn() => database.all(Post, null, ""))
show("all limit", fn() => database.all(Post, null, null, 2))
show("all offset", fn() => database.all(Post, null, null, 2, 2))
show("all limit null", fn() => database.all(Post, null, null, null))
show("all offset no limit", fn() => database.all(Post, null, null, null, 1))
show("all bad where", fn() => database.all(Post, 5))
show("all bad order", fn() => database.all(Post, null, 5))
show("all not model", fn() => database.all(db))
show("remove", fn() => database.remove(Post, 2))
show("remove again", fn() => database.remove(Post, 2))
show("remove not model", fn() => database.remove(db, 1))
show("count after", fn() => database.count(db, "post"))
show("model in atomic", fn() => database.atomic(db, fn(tx) => database.save(database.model(tx, "note", {"body": "text"}), {"body": "inside"})))
let Note = database.model(db, "note", {"body": "text"})
show("note", fn() => database.all(Note))
fn boom(tx) {
    database.save(database.model(tx, "note", {"body": "text"}), {"body": "gone"})
    throw "boom"
}
show("atomic rollback", fn() => database.atomic(db, fn(tx) => boom(tx)))
show("note after rollback", fn() => database.count(db, "note"))
let Via = database.atomic(db, fn(tx) => database.model(tx, "via", {"a": "int"}))
show("model on finished tx", fn() => database.save(Via, {"a": 1}))
database.close(db)
show("model on closed", fn() => database.save(Post, {"title": "x"}))
show("model on closed load", fn() => database.load(Post, 1))
'''

MIGRATIONS = r'''import std.database as database
import std.files as files
import std.string as string
var run = 0
while files.exists("@BASE@/run" + str(run)) { run = run + 1 }
let D = "@BASE@/run" + str(run)
let db = database.open(D + "/a.sqlite")
fn clean(e) { return string.replace(str(e), D, "<D>") }
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", clean(e)) }
}
fn applied_rows(h) {
    var out = []
    for r in database.query(h, "SELECT version, name, checksum, length(applied_at) >= 25 AS stamp, substr(applied_at, 1, 2) AS century FROM yumiscript_migrations ORDER BY version") { out = out + [r] }
    return out
}
// a migration directory (made by opening a database in it)
let M = D + "/mig"
database.close(database.open(M + "/scratch.sqlite"))
files.write_text(M + "/001_create_users.sql", "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\nINSERT INTO users (name) VALUES ('a;b');\n-- a comment; with semicolon\nINSERT INTO users (name) VALUES (\"it's\");")
files.write_text(M + "/001_create_users.down.sql", "DROP TABLE users;")
files.write_text(M + "/002_add_email.sql", "ALTER TABLE users ADD COLUMN email TEXT;\r\nCREATE INDEX users_email ON users (email);\r\n")
files.write_text(M + "/002_add_email.down.sql", "DROP INDEX users_email;\nALTER TABLE users DROP COLUMN email;")
files.write_text(M + "/003_posts.sql", "CREATE TABLE posts (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), body TEXT);")
files.write_text(M + "/readme.txt", "ignored")
files.write_text(M + "/bad name.sql", "ignored")
files.write_text(M + "/1234567_toolong.sql", "ignored")

show("version before", fn() => database.schema_version(db))
show("status before", fn() => database.migration_status(db, M))
show("migrate to 1", fn() => database.migrate(db, M, 1))
show("version 1", fn() => database.schema_version(db))
show("migrate rest", fn() => database.migrate(db, M))
show("migrate again", fn() => database.migrate(db, M))
show("version 3", fn() => database.schema_version(db))
show("applied", fn() => applied_rows(db))
show("users", fn() => database.query(db, "SELECT * FROM users ORDER BY id"))
show("status after", fn() => database.migration_status(db, M))
show("rollback bad steps", fn() => database.rollback(db, M, 0))
show("rollback str steps", fn() => database.rollback(db, M, "1"))
show("rollback bool steps", fn() => database.rollback(db, M, true))
show("rollback no down", fn() => database.rollback(db, M))
files.write_text(M + "/003_posts.down.sql", "DROP TABLE posts;")
show("rollback 1", fn() => database.rollback(db, M))
show("version after rollback", fn() => database.schema_version(db))
show("tables", fn() => database.query(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"))
show("rollback 2", fn() => database.rollback(db, M, 5))
show("tables 2", fn() => database.query(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"))
show("rollback none", fn() => database.rollback(db, M))
show("migrate all again", fn() => database.migrate(db, M))
files.write_text(M + "/002_add_email.sql", "ALTER TABLE users ADD COLUMN email2 TEXT;")
show("changed", fn() => database.migrate(db, M))
show("status changed", fn() => database.migration_status(db, M))
files.write_text(M + "/002_add_email.sql", "ALTER TABLE users ADD COLUMN email TEXT;\r\nCREATE INDEX users_email ON users (email);\r\n")
files.write_text(M + "/0_zero.sql", "CREATE TABLE zero (a);")
show("older", fn() => database.migrate(db, M))
files.write_text(M + "/0_zero.sql", "CREATE TABLE zero (a);")
show("missing dir", fn() => database.migrate(db, D + "/nodir"))
show("bad source", fn() => database.migrate(db, 5))
show("bad source status", fn() => database.migration_status(db, null))
show("bad target", fn() => database.migrate(5, M))
show("bad target version", fn() => database.schema_version(5))

// a list of migrations on a second database
let db2 = database.open(D + "/b.sqlite")
let L = [{"version": 2, "name": "second", "sql": "CREATE TABLE two (a INTEGER); INSERT INTO two VALUES (2)", "down": "DROP TABLE two"}, {"version": 1, "name": "first", "sql": "CREATE TABLE one (a INTEGER)"}]
show("list migrate", fn() => database.migrate(db2, L))
show("list status", fn() => database.migration_status(db2, L))
show("list version", fn() => database.schema_version(db2))
show("list rollback 1", fn() => database.rollback(db2, L))
show("list rollback 2", fn() => database.rollback(db2, L))
show("list dup", fn() => database.migrate(db2, [{"version": 1, "sql": "SELECT 1"}, {"version": 1, "sql": "SELECT 2"}]))
show("list bad entry", fn() => database.migrate(db2, [{"version": "1", "sql": "SELECT 1"}]))
show("list bad entry 2", fn() => database.migrate(db2, [{"version": 1}]))
show("list bad entry 3", fn() => database.migrate(db2, [5]))
show("list bool version", fn() => database.migrate(db2, [{"version": true, "sql": "SELECT 1"}]))
show("list default name", fn() => database.migrate(db2, [{"version": 9, "sql": "SELECT 1"}]))
show("list name types", fn() => database.migrate(db2, [{"version": 10, "name": 5, "sql": "SELECT 1"}, {"version": 11, "name": null, "sql": "SELECT 1"}, {"version": 12, "name": true, "sql": "SELECT 1"}]))
show("list names", fn() => database.query(db2, "SELECT version, name FROM yumiscript_migrations ORDER BY version"))
show("failing migration", fn() => database.migrate(db2, [{"version": 20, "name": "bad", "sql": "CREATE TABLE ok20 (a); INSERT INTO nope VALUES (1)"}]))
show("failing left nothing", fn() => database.query(db2, "SELECT name FROM sqlite_master WHERE name = 'ok20'"))
show("version unchanged", fn() => database.schema_version(db2))
show("empty list", fn() => database.migrate(db2, []))
show("down only", fn() => database.migrate(db2, M + "x"))
files.write_text(M + "/005_onlydown.down.sql", "SELECT 1")
show("down only file", fn() => database.migrate(db2, M))
show("migrate in tx", fn() => database.atomic(db2, fn(tx) => database.migrate(tx, [{"version": 30, "name": "intx", "sql": "CREATE TABLE intx (a)"}])))
show("intx", fn() => database.query(db2, "SELECT name FROM sqlite_master WHERE name = 'intx'"))
database.close(db)
show("closed", fn() => database.schema_version(db))
'''

BACKUP_RESTORE = r'''import std.database as database
import std.files as files
import std.string as string
var run = 0
while files.exists("@BASE@/run" + str(run)) { run = run + 1 }
let D = "@BASE@/run" + str(run)
let db = database.open(D + "/a.sqlite")
fn clean(e) {
    var s = string.replace(str(e), D, "<D>")
    // the random name of the staging file
    let at = string.split(s, ".restore-", 1)
    if len(at) == 2 { s = at[0] + ".restore-XXXX" + string.slice(at[1], 8, len(at[1])) }
    return s
}
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", clean(e)) }
}
database.execute(db, "CREATE TABLE t (a INTEGER, b TEXT, c BLOB)")
database.execute(db, "INSERT INTO t VALUES (1, 'x', ?)", [database.blob([1, 2, 3])])
database.execute(db, "INSERT INTO t VALUES (2, 'é', null)")
files.write_text(D + "/notdb.txt", "this is not a database, it is just a long enough text file to be read as a page of one hundred bytes or more. 0123456789")
files.write_text(D + "/empty.sqlite", "")
fn rows(path) {
    let h = database.open(path)
    let r = database.query(h, "SELECT * FROM t ORDER BY a")
    database.close(h)
    return r
}
show("backup missing parent", fn() => database.backup(db, D + "/nodir/b.sqlite"))
show("backup ok", fn() => database.backup(db, D + "/b.sqlite"))
show("backup rows", fn() => rows(D + "/b.sqlite"))
show("backup exists", fn() => database.backup(db, D + "/b.sqlite"))
show("backup path missing src", fn() => database.backup(D + "/nosuch.sqlite", D + "/c.sqlite"))
show("backup missing src left nothing", fn() => files.exists(D + "/nosuch.sqlite") or files.exists(D + "/c.sqlite"))
show("backup path ok", fn() => database.backup(D + "/a.sqlite", D + "/c.sqlite"))
show("backup path rows", fn() => rows(D + "/c.sqlite"))
show("backup bad dest", fn() => database.backup(db, 5))
show("backup bad target", fn() => database.backup(5, D + "/z.sqlite"))
show("backup null target", fn() => database.backup(null, D + "/z.sqlite"))
show("backup notdb", fn() => database.backup(D + "/notdb.txt", D + "/d.sqlite"))
show("backup notdb left nothing", fn() => files.exists(D + "/d.sqlite"))
show("backup after more rows", fn() => database.execute(db, "INSERT INTO t VALUES (3, 'later', null)"))
show("backup second", fn() => database.backup(db, D + "/e.sqlite"))
show("backup second rows", fn() => rows(D + "/e.sqlite"))
show("backup in atomic", fn() => database.atomic(db, fn(tx) => database.backup(tx, D + "/f.sqlite")))
show("backup in atomic rows", fn() => rows(D + "/f.sqlite"))
show("backup uncommitted not included", fn() => database.atomic(db, fn(tx) => database.execute(tx, "INSERT INTO t VALUES (4, 'pending', null)")))
show("restore missing", fn() => database.restore(db, D + "/nosuch.sqlite"))
show("restore bad source", fn() => database.restore(db, 5))
show("restore no replace", fn() => database.restore(D + "/a.sqlite", D + "/b.sqlite"))
show("restore notdb", fn() => database.restore(D + "/new1.sqlite", D + "/notdb.txt"))
show("restore notdb left nothing", fn() => files.exists(D + "/new1.sqlite"))
show("restore empty file", fn() => database.restore(D + "/new1.sqlite", D + "/empty.sqlite"))
show("restore new", fn() => database.restore(D + "/new2.sqlite", D + "/b.sqlite"))
show("restore new rows", fn() => rows(D + "/new2.sqlite"))
show("restore missing parent", fn() => database.restore(D + "/nodir/q.sqlite", D + "/b.sqlite"))
show("restore bad target", fn() => database.restore(5, D + "/b.sqlite"))
show("restore bad replace", fn() => database.restore(D + "/new2.sqlite", D + "/e.sqlite", "yes"))
show("restore bad replace rows", fn() => rows(D + "/new2.sqlite"))
show("restore path replace", fn() => database.restore(D + "/new2.sqlite", D + "/b.sqlite", true))
show("restore path replace rows", fn() => rows(D + "/new2.sqlite"))
show("restore handle before", fn() => database.count(db, "t"))
show("restore handle", fn() => database.restore(db, D + "/b.sqlite", true))
show("restore handle rows", fn() => database.query(db, "SELECT * FROM t ORDER BY a"))
show("restore handle writes", fn() => database.insert(db, "t", {"a": 9, "b": "after"}))
show("restore handle again", fn() => database.restore(db, D + "/e.sqlite", true))
show("restore handle count", fn() => database.count(db, "t"))
fn names(dir) {
    var out = []
    for n in files.list(dir) {
        if not string.ends_with(n, "-wal") and not string.ends_with(n, "-shm") { out = out + [n] }
    }
    return out
}
show("restore keeps list clean", fn() => names(D))
database.close(db)
show("restore closed", fn() => database.restore(db, D + "/b.sqlite", true))
show("backup closed", fn() => database.backup(db, D + "/g.sqlite"))
'''


MANY_ROWS = r'''import std.database as database
import std.decimal as decimal
import std.files as files
import std.string as string
var run = 0
while files.exists("@BASE@/many" + str(run)) { run = run + 1 }
let D = "@BASE@/many" + str(run)
let db = database.open(D + "/a.sqlite")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", string.replace(str(e), D, "<D>")) }
}
fn all() { return database.query(db, "SELECT *, typeof(a) AS ta, typeof(b) AS tb, length(a) AS la FROM t ORDER BY id") }
fn many() { return database.query(db, "SELECT count(*) AS n, sum(b) AS s FROM t") }
database.execute(db, "CREATE TABLE t (id INTEGER PRIMARY KEY, a, b, u TEXT UNIQUE)")
show("empty list", fn() => database.insert(db, "t", []))
show("kinds", fn() => database.insert(db, "t", [
    {"a": 1, "b": 1.0}, {"a": -9223372036854775807 - 1, "b": 9223372036854775807}, {"a": true, "b": false}, {"a": null, "b": -0.0},
    {"a": "it's \"q\" \\ ? :x", "b": 0.1}, {"a": "Привет, \U0001F600\n\t\r", "b": float("1e300")}, {"a": "", "b": float("5e-324")}, {"a": "null", "b": "12"}, {"a": "[1]", "b": "true"}
]))
show("other order", fn() => database.insert(db, "t", [{"a": 1, "b": 2}, {"b": 3, "a": 4}]))
show("character 0", fn() => database.insert(db, "t", [{"a": "x", "b": 1}, {"a": "p\u0000q", "b": 2}, {"a": "y", "b": 3}]))
show("bytes", fn() => database.insert(db, "t", [{"a": database.blob([0, 1, 255]), "b": 1}, {"a": "z", "b": 3}]))
show("decimals", fn() => database.insert(db, "t", [{"a": decimal.parse("10.50"), "b": 1}, {"a": decimal.parse("0.1"), "b": 3}]))
show("not finite", fn() => database.insert(db, "t", [{"a": float("inf"), "b": 1}, {"a": float("-inf"), "b": 2}]))
for row in all() { print(row) }
show("other names", fn() => database.insert(db, "t", [{"a": 1}, {"b": 1}]))
show("one name more", fn() => database.insert(db, "t", [{"a": 1}, {"a": 1, "b": 1}]))
show("empty row", fn() => database.insert(db, "t", [{"a": 1}, {}]))
show("no map", fn() => database.insert(db, "t", [{"a": 1}, 5]))
show("list in a cell", fn() => database.insert(db, "t", [{"a": 1}, {"a": [1]}]))
show("too big", fn() => database.insert(db, "t", [{"a": 1}, {"a": 2 ** 70}]))
show("no column", fn() => database.insert(db, "t", [{"nope": 1}]))
show("no table", fn() => database.insert(db, "nope", [{"a": 1}]))
show("bad name", fn() => database.insert(db, "t; DROP TABLE t", [{"a": 1}]))
show("count", many)
var rows = []
for i in range(600) { rows = rows + [{"a": "row " + str(i), "b": i, "u": "u" + str(i)}] }
show("600", fn() => database.insert(db, "t", rows))
show("in order", fn() => database.query(db, "SELECT count(*) AS n FROM t x JOIN t y ON y.id = x.id + 1 WHERE x.u IS NOT NULL AND y.b <> x.b + 1"))
show("after", many)
// the last row breaks the rule: none of them stays
for i in range(600) { rows[i] = {"a": "again", "b": i, "u": if i == 599 { "u5" } else { "v" + str(i) }} }
show("unique", fn() => database.insert(db, "t", rows))
show("none stayed", many)
fn both(tx) {
    print("inside", database.insert(tx, "t", [{"a": "i", "b": 1}, {"a": "j", "b": 1}]))
    try { database.insert(tx, "t", [{"u": "w1"}, {"u": "u5"}]) } catch e { print("caught", e) }
    return database.count(tx, "t", {"u": "w1"})
}
show("atomic", fn() => database.atomic(db, both))
show("after atomic", many)
fn undone(tx) {
    database.insert(tx, "t", [{"a": "i", "b": 1}, {"a": "j", "b": 1}])
    throw "back"
}
show("undone", fn() => database.atomic(db, undone))
show("after undone", many)
let long = "щ" * 150000
show("long texts", fn() => database.insert(db, "t", [{"a": long}, {"a": long}, {"a": long}]))
show("lengths", fn() => database.query(db, "SELECT length(a) AS n FROM t ORDER BY id DESC LIMIT 4"))
// numbers with a point come back as the same numbers
var x = 0.123456789
var floats = []
for i in range(150) {
    x = x * 1103.515245 + 0.12345
    x = x - int(x)
    floats = floats + [{"a": i, "b": x * 10.0 ** (i % 60 - 30)}]
}
database.execute(db, "DELETE FROM t")
show("floats", fn() => database.insert(db, "t", floats))
var other = 0
for i, row in database.query(db, "SELECT b FROM t ORDER BY id") { if row["b"] != floats[i]["b"] { other = other + 1 } }
print("other numbers", other)
database.close(db)
'''


class FullDatabaseCase(SqliteCase):
    def program(self, source, name):
        return source.replace("@BASE@", str(self.tmp / ("db_" + name)))

    @unittest.skipIf(sys.version_info >= (3, 14), "the reference side runs on Python's sqlite3: since 3.14 it refuses a sequence for named parameters (the native build keeps the behaviour of 3.13 and earlier); not measured, not passed")
    def test_named_parameters_and_blob_match_the_reference(self):
        done = self.same(self.program(NAMED_BLOB, "named_blob"), "database_named_blob")
        self.assertIn("std.database.execute: database error: You did not supply a value for binding parameter :n.", done.stdout)
        self.assertIn("c: [0, 1, 2, 255]", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 40)

    def test_a_list_of_rows_matches_the_reference(self):
        done = self.same(self.program(MANY_ROWS, "many_rows"), "database_many_rows", stress=(None, 301))
        self.assertIn("600 600\n", done.stdout)
        self.assertIn("other numbers 0\n", done.stdout)

    def test_simple_orm_matches_the_reference(self):
        done = self.same(self.program(ORM, "orm"), "database_orm")
        self.assertIn("std.database.save: database error SQLITE_CONSTRAINT_NOTNULL", done.stdout)
        self.assertIn("meta: {tags: [a, b], n: 1, s: x, y: z}", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 48)

    def test_migrations_match_the_reference(self):
        done = self.same(self.program(MIGRATIONS, "migrations"), "database_migrations")
        self.assertIn("migrate rest [2, 3]", done.stdout)
        self.assertIn("was changed after it was applied", done.stdout)
        self.assertIn("is older than applied version 3; renumber it", done.stdout)
        self.assertIn("checksum: 433f9f6136b282798afb758d5fffc903dc02e16b0b44c85bb82e938d95460bfd", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 50)

    def test_backup_and_restore_match_the_reference(self):
        done = self.same(self.program(BACKUP_RESTORE, "backup_restore"), "database_backup_restore")
        self.assertIn("std.database.backup: backup target already exists", done.stdout)
        self.assertIn("std.database.restore: file is not a database", done.stdout)
        self.assertIn("std.database.restore: target exists; pass replace=true to overwrite it", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 40)

    def test_every_function_of_the_reference_is_native(self):
        # a function value of a module cannot be taken (calls only): one never-executed call of each name with its smallest argument list
        calls = {"open": "'x'", "close": "1", "kind": "1", "query": "1, 'x'", "execute": "1, 'x'", "transaction": "1, []", "atomic": "1, 1", "find": "1, 't'", "get": "1, 't', {}",
                 "count": "1, 't'", "insert": "1, 't', {}", "update": "1, 't', {}, {}", "delete": "1, 't', {}", "model": "1, 't', {}", "save": "1, {}", "load": "1, 1", "all": "1",
                 "remove": "1, 1", "migrate": "1, []", "rollback": "1, []", "schema_version": "1", "migration_status": "1, []", "backup": "1, 'x'", "restore": "1, 'x'", "blob": "[]"}
        body = "".join("if false { database.%s(%s) }\n" % (n, a) for n, a in calls.items())
        text = "import std.database as database\n" + body + "print(%d)\n" % len(calls)
        binary = self.build_v3(self.snippet(text, "database_all_names"), "database_all_names")
        done = self.run_with_stress(binary, None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), str(len(calls)))


if __name__ == "__main__":
    unittest.main()
