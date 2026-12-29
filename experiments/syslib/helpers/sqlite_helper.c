/* yhp-sqlite: SQLite helper for YumiScript native programs (prototype of the "helper process" mechanism, docs/SYSLIB_MECHANISM.md).
 * Protocol YHP1-TSV: one message per line, fields separated by TAB, escapes inside a field: \\ \t \n \r \0 .
 * Request:  ID TAB VERB TAB args...        Response lines carry the same ID:  ID TAB ok|err|cols|row TAB ...
 * Values (parameters and results) are typed by their first character: n (null) i<int> f<float> t<text> x<hex blob>.
 * Build:  gcc -O2 -static -o yhp-sqlite sqlite_helper.c -lsqlite3 -lm -ldl -lpthread   (static libsqlite3 + libc; no run-time dependency) */
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static sqlite3 *db = NULL;
static char *line = NULL;
static size_t cap = 0;

static void put_escaped(const char *s, int n) {
    for (int i = 0; i < n; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c == '\\') fputs("\\\\", stdout);
        else if (c == '\t') fputs("\\t", stdout);
        else if (c == '\n') fputs("\\n", stdout);
        else if (c == '\r') fputs("\\r", stdout);
        else if (c == 0) fputs("\\0", stdout);
        else fputc(c, stdout);
    }
}

static void put_value(sqlite3_stmt *st, int i) {
    switch (sqlite3_column_type(st, i)) {
    case SQLITE_NULL: fputc('n', stdout); break;
    case SQLITE_INTEGER: fprintf(stdout, "i%lld", (long long)sqlite3_column_int64(st, i)); break;
    case SQLITE_FLOAT: fprintf(stdout, "f%.17g", sqlite3_column_double(st, i)); break;
    case SQLITE_BLOB: {
        const unsigned char *b = sqlite3_column_blob(st, i);
        int n = sqlite3_column_bytes(st, i);
        fputc('x', stdout);
        for (int k = 0; k < n; k++) fprintf(stdout, "%02x", b[k]);
        break;
    }
    default: {
        const char *t = (const char *)sqlite3_column_text(st, i);
        fputc('t', stdout);
        put_escaped(t, sqlite3_column_bytes(st, i));
    }
    }
}

/* split the line (without "\n") in place at TABs and unescape every field; returns the field count; lens[i] is the length of field i in bytes
   (a field may contain NUL bytes after unescaping \0: text parameters are bound with this length, not as C strings; KL-43) */
static int split(char *s, char **fields, int *lens, int max) {
    int n = 0, over = 0;
    char *w = s;
    fields[n++] = w;
    for (char *r = s; *r; r++) {
        if (*r == '\t') {
            if (!over) lens[n - 1] = (int)(w - fields[n - 1]);
            *w++ = 0;
            if (n < max) fields[n++] = w; else over = 1;      /* fields beyond `max` are merged into the last one, which ends at the first TAB as before */
        }
        else if (*r == '\\' && r[1]) {
            r++;
            *w++ = *r == 't' ? '\t' : *r == 'n' ? '\n' : *r == 'r' ? '\r' : *r == '0' ? '\0' : *r;
        } else *w++ = *r;
    }
    *w = 0;
    if (!over) lens[n - 1] = (int)(w - fields[n - 1]);
    return n;
}

static void fail(const char *id, int code, const char *msg) {
    fprintf(stdout, "%s\terr\t%d\t", id, code);
    put_escaped(msg, (int)strlen(msg));
    fputc('\n', stdout);
}

static int hexval(int c) { return c <= '9' ? c - '0' : (c | 32) - 'a' + 10; }

/* text parameters keep NUL bytes (bound with their length, like Python's sqlite3); SQL text and paths are still C strings */
static int bind_all(sqlite3_stmt *st, char **f, int *lens, int n) {
    for (int i = 0; i < n; i++) {
        char *v = f[i];
        int rc = SQLITE_OK;
        switch (v[0]) {
        case 'n': rc = sqlite3_bind_null(st, i + 1); break;
        case 'i': rc = sqlite3_bind_int64(st, i + 1, strtoll(v + 1, NULL, 10)); break;
        case 'f': rc = sqlite3_bind_double(st, i + 1, strtod(v + 1, NULL)); break;
        case 'x': {
            int len = (int)strlen(v + 1) / 2;
            unsigned char *b = malloc(len ? len : 1);
            for (int k = 0; k < len; k++) b[k] = (unsigned char)(hexval(v[1 + 2 * k]) * 16 + hexval(v[2 + 2 * k]));
            rc = sqlite3_bind_blob(st, i + 1, b, len, free);
            break;
        }
        default: rc = sqlite3_bind_text(st, i + 1, v + 1, lens[i] - 1, SQLITE_TRANSIENT);
        }
        if (rc != SQLITE_OK) return rc;
    }
    return SQLITE_OK;
}

int main(void) {
    char *f[64];
    int flen[64];
    printf("HELLO\tyhp-sqlite\tYHP1\tsqlite %s\n", sqlite3_libversion());
    fflush(stdout);
    ssize_t got;
    while ((got = getline(&line, &cap, stdin)) > 0) {
        if (line[got - 1] == '\n') line[--got] = 0;
        int n = split(line, f, flen, 64);
        if (n < 2) { fail("?", 1, "malformed request"); fflush(stdout); continue; }
        const char *id = f[0], *verb = f[1];
        if (!strcmp(verb, "open")) {
            if (db) { fail(id, 21, "database already open"); }
            else if (n != 3) fail(id, 1, "open needs a path");
            else if (sqlite3_open_v2(f[2], &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, NULL) != SQLITE_OK) {
                fail(id, sqlite3_extended_errcode(db), sqlite3_errmsg(db));
                sqlite3_close(db);
                db = NULL;
            } else fprintf(stdout, "%s\tok\n", id);
        } else if (!strcmp(verb, "close")) {
            if (db) sqlite3_close(db);
            db = NULL;
            fprintf(stdout, "%s\tok\n", id);
            fflush(stdout);
            return 0;
        } else if (!db) {
            fail(id, 21, "no database open");
        } else if (!strcmp(verb, "script")) {
            char *err = NULL;
            if (n != 3) fail(id, 1, "script needs SQL");
            else if (sqlite3_exec(db, f[2], NULL, NULL, &err) != SQLITE_OK) { fail(id, sqlite3_extended_errcode(db), err ? err : "error"); sqlite3_free(err); }
            else fprintf(stdout, "%s\tok\n", id);
        } else if (!strcmp(verb, "exec") || !strcmp(verb, "query")) {
            sqlite3_stmt *st = NULL;
            int q = verb[0] == 'q';
            if (n < 3) { fail(id, 1, "missing SQL"); fflush(stdout); continue; }
            if (sqlite3_prepare_v2(db, f[2], -1, &st, NULL) != SQLITE_OK) { fail(id, sqlite3_extended_errcode(db), sqlite3_errmsg(db)); fflush(stdout); continue; }
            if (!st) { fprintf(stdout, "%s\tok\t0\t0\n", id); fflush(stdout); continue; }
            if (bind_all(st, f + 3, flen + 3, n - 3) != SQLITE_OK) { fail(id, sqlite3_extended_errcode(db), sqlite3_errmsg(db)); sqlite3_finalize(st); fflush(stdout); continue; }
            int cols = sqlite3_column_count(st), rows = 0, rc;
            if (q) {
                fprintf(stdout, "%s\tcols", id);
                for (int i = 0; i < cols; i++) { fputc('\t', stdout); put_escaped(sqlite3_column_name(st, i), (int)strlen(sqlite3_column_name(st, i))); }
                fputc('\n', stdout);
            }
            while ((rc = sqlite3_step(st)) == SQLITE_ROW) {
                if (q) {
                    fprintf(stdout, "%s\trow", id);
                    for (int i = 0; i < cols; i++) { fputc('\t', stdout); put_value(st, i); }
                    fputc('\n', stdout);
                }
                rows++;
            }
            if (rc != SQLITE_DONE) {
                /* a query that failed midway: the client sees cols/row lines then err with the same ID */
                fail(id, sqlite3_extended_errcode(db), sqlite3_errmsg(db));
            } else if (q) fprintf(stdout, "%s\tok\t%d\n", id, rows);
            else fprintf(stdout, "%s\tok\t%d\t%lld\n", id, sqlite3_changes(db), (long long)sqlite3_last_insert_rowid(db));
            sqlite3_finalize(st);
        } else fail(id, 1, "unknown verb");
        fflush(stdout);
    }
    return 0;
}
