# How native YumiScript programs use proven system libraries (SQLite, TLS, HTTP, PostgreSQL)

Status: prototype, measured on 2026-12-06 in the development sandbox (2 shared vCPUs, Linux 6.x, gcc 13, go 1.24). Nothing here is a release claim: the
sections "Proven" and "Not proven" say exactly what is covered by `tests/test_native_process.py`.

## 1. Decision

The native ELF is static: no libc, no dynamic loader (`check_elf` in the tests asserts it). Since 1.0 a program with `std.clib` is the exception, and with it the optional helper `yhp-sqlite-lib` (section 5). The application stack needs SQLite, HTTPS, Telegram, PostgreSQL.

Chosen mechanism (minimal and safe), in this order:

1. **`std.net` in the native runtime** (TCP client and server, IPv4, blocking, timeouts) for everything that is plain TCP: HTTP servers (the web
   side of an application behind a reverse proxy), HTTP to localhost, the PostgreSQL wire protocol (plain TCP; implemented in YumiScript later, section 8).
2. **`std.process` in the native runtime** (fork / execve / pipes / wait4 / kill, no shell) to talk to **prebuilt static helper programs** over pipes with a
   documented line protocol:
   * `yhp-sqlite` - SQLite (the real SQLite C library, statically linked), protocol YHP1-TSV (section 5);
   * `yhp-tls` - a TLS 1.2/1.3 client pipe (Go standard library `crypto/tls`, certificate and host verification always on), protocol YHP1-TLS (section 6).
3. Temporary adapters only: each helper has a replacement plan and a removal criterion (section 8). Users need no Python, Rust, C compiler or Go: helpers
   are built at release time and shipped as static executables.

Rejected for now: a dynamic-library loader (cost and risk, section 3c), native TLS written in YumiScript (own crypto, security risk, section 3d).

## 2. Facts measured in this sandbox

Available offline: gcc 13.3 (static glibc `libc.a`), `libsqlite3.a` + `sqlite3.h` (Ubuntu build 3.45.1), `libssl.a`/`libcrypto.a` (OpenSSL 3.0.13),
go 1.24.7 (standard library only; no module downloads needed), rustc 1.97 (no crates for sqlite/tls vendored: `native_runtime/vendor` has only num-*),
openssl CLI, Python 3.13. Not available: musl-gcc, zig, tcc, the `sqlite3` CLI.

Real prototype helpers built here with `experiments/syslib/helpers/build.sh`:

| helper | source | build | size | needs at run time |
|---|---|---|---|---|
| `yhp-sqlite` | `sqlite_helper.c` (200 lines of C) + libsqlite3.a | `gcc -O2 -static ... -lsqlite3 -lm -ldl -lpthread` | 2.7 MiB | nothing (static, no PT_INTERP) |
| `yhp-tls` | `tls_pipe.go` (100 lines of Go) | `CGO_ENABLED=0 go build -trimpath -ldflags="-s -w"` | 4.3 MiB | nothing (static); system CA bundle unless `--ca` is given |

Measurements (`python3 experiments/syslib/bench.py YUMIC HELPER_DIR`; wall clock around the whole native program, per-call cost = (T(N) - T(0)) / N;
single runs of the script on a shared 2-vCPU machine, so read them as orders of magnitude, not as benchmarks):

| what | cost |
|---|---|
| pipe round trip native program <-> `cat` (one 5-byte line) | 1.9 us |
| `yhp-sqlite`: one `exec` (insert, inside a transaction) or one `query` (select by primary key), through the YumiScript client | 12.9 us per call |
| `yhp-sqlite` start + exit (empty stdin) | 1.2 ms |
| `spawn` + `wait` of `/bin/true` from the native program | 0.74 ms |
| localhost HTTP GET, native client + native server, fresh connection each | 49.6 us |
| HTTPS GET to a local TLS server through `yhp-tls`, fresh helper + handshake each (RSA-2048 self-signed, TLS 1.3) | 3.9 ms |

So a SQLite call through the helper costs about 13 us of which the pipe itself is 2 us; one process lives for the whole program, so the 1.2 ms start is paid once.
An HTTPS request pays the helper start and the handshake (a few ms); a connection kept open amortises both (the pipe stays open for several requests; the demo opens one
per request on purpose).

Facts used for the cost estimates of the alternatives (read from `libsqlite3.a` and the shared libraries with `nm` / `readelf`):

* SQLite objects need **90 undefined libc/libm symbols** (malloc family, memcpy family, file I/O: open/read/write/pread/pwrite/fstat/ftruncate/fsync, mmap, getcwd, time,
  pthread mutexes, dlopen family, math functions).
* Relocation types in all SQLite objects: PLT32 14371, PC32 9049, R_X86_64_64 1755, REX_GOTPCRELX 65, GOTPCREL 12. **No TLS sections.**
* `libsqlite3.so` as shipped needs `libc.so.6` (3136 exported symbols) and `libm.so.6`; its dynamic relocations: 1717 RELATIVE, 51 64, 49 JUMP_SLOT, 23 GLOB_DAT.
* OpenSSL's `libssl.so` imports 520 and `libcrypto.so` 142 libc symbols (stdio, pthread TLS/once, dlsym, getenv, sockets, ...), i.e. TLS is a far larger libc surface than SQLite.

## 3. Comparison

| | mechanism | needs | cost to build | per-call cost | risks |
|---|---|---|---|---|---|
| (a) | helper processes over pipes | fork/execve/pipe2/wait4/kill/poll in the runtime (done, about 1000 lines of YumiScript in proc.yus), prebuilt static helpers | done for SQLite and TLS in this branch | 2 us pipe + helper work | one more binary to ship and pin; Linux only; helpers are C/Go code (proven libraries, but our 200+100 lines of glue are new) |
| (b) | sockets in the runtime for plain HTTP/localhost, helper only for TLS | socket/bind/listen/accept4/connect/shutdown (done, 240 lines) | done | 50 us per HTTP request | no DNS, IPv4 only, blocking only (section 7) |
| (c) | minimal ELF loader for dynamic libraries | see below | estimate: 6-10 kLOC and months | in-process, ~0 | highest: a libc must be loaded too |
| (c') | emit a dynamically linked ELF (PT_INTERP + DT_NEEDED + GOT) and let the system `ld.so` load libsqlite3 / libssl | an ELF writer extension plus a C-ABI call bridge | estimate: 1.5-3 kLOC, 2-3 weeks (not built) | in-process, ~0 | the binary is no longer static; libraries must exist on the user's machine (versions!); loses reproducibility; `check_elf` invariants change |
| (d) | cheaper variants | | | | |
| (d1) | PostgreSQL wire protocol written in YumiScript over `std.net` | HMAC-SHA256/PBKDF2 on top of `std.crypto.sha256` | estimate 600-900 lines | native | only SCRAM-SHA-256/plain-password servers; TLS to a remote server needs `yhp-tls` with a STARTTLS mode (not built) |
| (d2) | native TLS 1.3 client in YumiScript | AES-GCM/ChaCha20-Poly1305, X25519, ECDSA/RSA verification, X.509 parsing, system roots | estimate 6-10 kLOC | native | own cryptography; rejected until there is a security review budget |
| (e) | link SQLite as a relocatable object into the YumiScript ELF (release builds the amalgamation with a C compiler; the YumiScript compiler links the `.o` and a libc shim) | an ELF `.o` reader/linker for 5 relocation types (measured above), a shim of ~70-90 libc functions in YumiScript, a C-ABI call bridge | estimate: 2-3 kLOC, 3-5 weeks (not built) | in-process, ~0 | the only route that keeps the output static and single-file; needs care for stack alignment, signal safety, `errno` |

Why not (c): a "minimal ELF loader" cannot load `libsqlite3.so` alone: it needs `libc.so.6` and `libm.so.6`, and glibc cannot run without the machinery of its own
`ld.so` (TLS setup through `arch_prctl`, IRELATIVE ifunc resolution, `__libc_early_init`, `_rtld_global`), so the loader would have to reimplement the bootstrap of glibc's
dynamic linker. Estimate: ELF parsing, mmap of segments with page rights, symbol lookup with GNU hash and versioning, five relocation families, init/fini ordering,
TLS, ifunc, plus the glibc-specific start-up: 6-10 kLOC and a permanent compatibility burden against glibc releases. Shipping musl instead only moves the work. This is an estimate,
not a measurement; I did not build any of it.

Why (a)+(b) now: the protocol is the same for every library (a new helper is a new line protocol, not a new compiler feature), failure is contained in another
process (a SQLite crash cannot corrupt the YumiScript heap), the helpers are proven code, and both native modules are small and testable against the operating system.

## 4. Native side: `std.process` and `std.net` (profile v3)

Written in the raw subset of the runtime: `selfhost/native/rt/proc.yus` (processes, handle table, buffered reads), `selfhost/native/rt/net.yus` (sockets).
System calls: fork 57, execve 59, wait4 61, kill 62, pipe2 293, dup2 33, fcntl 72, chdir 80, rt_sigaction 13, poll 7, nanosleep 35, clock_gettime 228, socket 41,
connect 42, bind 49, listen 50, accept4 288, shutdown 48, getsockname 51, setsockopt 54.

Handles are small ints (ids that are never reused) into a fixed table of 256 records. Every descriptor the runtime creates is close-on-exec, so a child never inherits
a sibling's pipe end or a socket (EOF detection depends on it; tested). SIGPIPE is ignored on first use (a dead reader is an error text, not a kill) and restored to the
default in each child before exec. exec and chdir failures travel from the child through a close-on-exec pipe, the child is reaped, and spawn throws: no zombie on any path.

### std.process

| call | meaning |
|---|---|
| `spawn(argv, options = null) -> handle` | start `argv[0]` (no shell). Without `/` the name is searched in `PATH` of the child's environment (default `/bin:/usr/bin`). Options: `"stdin"`/`"stdout"`: `"pipe"` (default), `"null"`, `"inherit"`; `"stderr"`: `"inherit"` (default), `"pipe"`, `"null"`, `"stdout"` (same pipe as stdout); `"env"`: map, replaces the environment; `"env_extra"`: map, added to the inherited environment; `"cwd"`: text. Unknown options are an error. |
| `write(h, data)` | all of `data` (text, or a list of ints 0..255) to the child's stdin |
| `close_stdin(h)` | end of input for the child |
| `read_line(h, stream = 1)` | one line without `"\n"`; `null` at end of stream; `stream` 2 = stderr (needs `"stderr": "pipe"`) |
| `read_exact(h, n, stream = 1)` | exactly `n` bytes as text; early end of stream is an error |
| `read_bytes(h, max, stream = 1)` | 1..`max` bytes as a list of ints; `[]` at end of stream |
| `wait(h, timeout_ms = null)` | exit code, or minus the signal number (like Python); releases the handle. With a timeout: `null` while still running (handle stays valid) |
| `poll(h)` | `null` while running, else like `wait` |
| `kill(h, signal)` | `kill(2)`; the child must still be waited for |
| `close(h)` | close our pipe ends only (the child must still be waited for) |
| `pid(h)` | process id |
| `run(argv, timeout = 10)` | **the reference's call**: `{"code", "stdout", "stderr"}`, stdin is `/dev/null`, 8 MiB limit per stream, timeout in (0, 120] seconds (int or float) |

Text read from a child is decoded leniently (invalid UTF-8 becomes U+FFFD, like program arguments); `read_bytes` is exact. Texts of `spawn` and friends are
`std.process.NAME: [Errno N] text` (glibc `strerror` wording) or a plain sentence for misuse; the texts of `run` are the reference's (the bare Python exception class name:
`FileNotFoundError`, `PermissionError`, `NotADirectoryError`, `TimeoutExpired`, `ValueError`, `UnicodeDecodeError`, `OSError`).

### std.net (IPv4, blocking)

| call | meaning |
|---|---|
| `listen(host, port, backlog = 128) -> handle` | port 0 picks a free port (`local_port`); `SO_REUSEADDR` is set |
| `local_port(h)` | the bound port of a listener or connection |
| `accept(h) -> handle` | blocking; see `set_timeout` |
| `connect(host, port, timeout_ms = null) -> handle` | blocking connect |
| `set_timeout(h, ms)` | receive / send / accept timeout in milliseconds, 0 = none; expiry is `std.net.NAME: timed out` |
| `send(h, data)` | all of `data` (text or bytes) |
| `read_line(h)`, `read_exact(h, n)`, `read_bytes(h, max)` | as for processes |
| `shutdown_write(h)` | half-close |
| `close(h)` | listener or connection |
| `reset(c)` | abortive close of a connection (SO_LINGER 0, then close): the peer gets an RST (`Connection reset by peer`), unsent data is dropped; a native-only extension (the reference has no std.net); used by `selfhost/build/replay_net.yus` to replay a test peer's reset |

`host` is a dotted IPv4 literal or `localhost`: **there is no name resolution** in the static ELF (names of remote servers are resolved by `yhp-tls`, which also relays plain TCP with
`--plain`). `TCP_NODELAY` is set on connections.

## 5. Helper protocol YHP1-TSV (used by `yhp-sqlite`; the template for further data helpers)

One message per line (`\n`), fields separated by TAB. Inside a field: `\\` backslash, `\t` tab, `\n` newline, `\r` carriage return, `\0` NUL. Why this and not length
prefixes or JSON: YumiScript strings count code points while a prefix counts bytes, `std.json.encode` does not exist in the native profile yet, and a line protocol can be read and debugged by hand.

* The helper's first line: `HELLO TAB name TAB YHP1 TAB library version`. The client must check `YHP1` (protocol version) before sending anything.
* Request: `ID TAB VERB TAB args...`. `ID` is chosen by the client (decimal) and repeated on every response line of that request; a mismatch means the client is out of step and must stop.
* Values (parameters and result cells) start with a type character: `n` NULL, `i<int>`, `f<float, 17 digits>`, `t<text>`, `x<hex bytes>` (blob).
* `sqlite` verbs: `open PATH` (once per helper), `close` (answers, then the helper exits), `script SQL` (several statements, no parameters), `exec SQL params...` (one statement),
  `query SQL params...`.
* Responses: `ID ok` (open, script, close); `ID ok CHANGES ROWID` (exec); for `query`: `ID cols NAME...`, then `ID row VALUE...` per row, then `ID ok ROWCOUNT`;
  any failure: `ID err CODE MESSAGE` (the SQLite extended result code and message; a failure after some rows ends the response with `err` instead of `ok`). A malformed line
  answers `? err 1 malformed request`. Errors never end the session; protocol errors are tested.
* Limits of this prototype: text parameters keep NUL bytes since round 7 K/L (KL-43; the helper bound them as C strings and truncated at the first NUL, `tests/test_native_sqlite.py::test_nul_bytes_in_text_parameters_are_kept`), SQL text and paths still end at the first NUL, at most 61 parameters, one database per helper, one statement per `exec`/`query`, no streaming
  cursor (rows are produced to the end), no interrupt. The release helper must lift these or document them.

**Two helpers speak it (2026-12-26).** `yhp-sqlite-lib` (`selfhost/helpers/yhp_sqlite_lib.yus`) calls the SQLite library of the system through `std.clib`: `libsqlite3.so.0`, `/usr/lib/libsqlite3.dylib`, or
`winsqlite3.dll` from the system folder of Windows by its full path; `$YUMI_SQLITE_LIBRARY` names another one. `yhp-sqlite` drives the program `sqlite3`. The client (`ecosystem/sqlite/sqlite.yus`,
`library_commands`) starts the first one when it stands beside the second, on musl through the loader of the system. When it does not start, or greets with `none` in the place of the version, the client takes the
second one and remembers that. `$YUMI_SQLITE` names the program and asks for it. `yumiscript doctor` says which way works.
A row has at most 64 MB on its way. A longer one is an error 18 of its query; the rest of the line is read and dropped. Rows of `yhp-sqlite-lib` come in pieces of about 30 KB while the next ones are made.

Client: `experiments/syslib/sqlite_client.yus` (`open`, `script`, `exec`, `query`, `close`), demo `experiments/syslib/probes/sqlite_demo.yus`:

```yumiscript fragment
let db = sqlite.open(HELPER, "app.db")
sqlite.script(db, "create table items (id integer primary key, name text, qty integer)")
sqlite.exec(db, "insert into items (name, qty) values (?, ?)", ["apple", 3])    # {changes: 1, rowid: 1}
sqlite.query(db, "select id, name from items where qty > ?", [2])              # {columns: [id, name], rows: [[1, apple]]}
```

## 6. Helper protocol YHP1-TLS (`yhp-tls HOST PORT`)

`yhp-tls [--plain] [--ca FILE] [--sni NAME] [--timeout S] HOST PORT`. The helper resolves HOST, connects, performs the TLS handshake with certificate chain and host name verification
(system roots, or the PEM file of `--ca`; **there is no switch to disable verification**), then:

* first line on stdout (on stderr with `--greeting err`, for protocols where the server speaks first): `OK <tls version> <cipher>` (or `OK plain`), or `ERR <message>` followed by exit status 2;
* then the byte stream is opaque and full duplex: stdin -> TLS, TLS -> stdout; end of stdin half-closes the connection (close_notify + FIN); the helper exits as soon as the peer closes (everything the peer sent is written to stdout first; round 15: before that fix it kept waiting for the client to close stdin, so a client that read until the end of the stream waited for its own time-out).

HTTP is written in YumiScript over this pipe (`experiments/syslib/http_min.yus`: request line, headers, `Content-Length` bodies, `Connection: close`). Telegram Bot API, REST clients and
any HTTPS API need this one helper; a PostgreSQL TLS tunnel needs a STARTTLS option (8-byte SSLRequest, answer `S`, then handshake) that is not built yet.
Blocking write-then-read request/response patterns are safe; a protocol that needs simultaneous reads and writes of large data needs `poll` (section 7).

## 7. Known limits of the native side

* Blocking only: no `poll`/`select` exposed to YumiScript programs, no threads: a server serves one connection at a time. A request that waits for the helper blocks the program.
  Large simultaneous writes in both directions to one child can deadlock on full pipes (same as Python's `Popen` without `communicate`).
* IPv4 only, no DNS, no UDP, no TLS server (a TLS-terminating reverse proxy is assumed in front of the application), no Unix sockets.
* Handle table of 256 entries; descriptors are the process limit (`ulimit -n`).
* HTTP layer (`http_min.yus`) has no chunked transfer decoding, keep-alive, redirects or proxies; Telegram's long polling and gzip are not handled.
* The native `run` differs from the reference only where the reference's mechanism differs: it reads pipes, the reference uses temporary files (a grandchild holding the pipe
  open delays the end of `run`), and the native one stops a child that exceeds 8 MiB of output early while the reference lets it finish first.
* Linux x86-64 only (raw system call numbers).

## 8. Replacement plan and removal criterion (required for every temporary component)

| component | replaced by | removal criterion (all must hold) |
|---|---|---|
| `yhp-sqlite` (C glue + libsqlite3.a) | SQLite compiled from the amalgamation at release time and linked into the YumiScript ELF (option (e)), same YumiScript API (`std.sqlite`), same behaviour | the linked-in SQLite passes the same tests as the helper (this file's SQLite tests plus the reference differential tests of `std.sqlite`); no helper process and no external file are needed to run; per-call latency is not worse than the helper's (13 us); the output ELF still passes the static-binary invariants or the lead has accepted a written exception |
| `yhp-tls` (Go glue + crypto/tls) | either kept as a pinned, checksummed, reproducibly built component with an owner, or a native TLS 1.3 client written in YumiScript after a security review | for native TLS: interop tests against OpenSSL and Go servers (certificate failures, expired, wrong host, TLS 1.2 and 1.3), constant-time primitives reviewed, fuzzing run; until then the helper is **not** temporary-by-default and must not be removed |
| PostgreSQL | PostgreSQL wire protocol (v3, SCRAM-SHA-256) implemented in YumiScript over `std.net` (no helper needed for plain TCP) | passes the tests of `std.sql` for PostgreSQL against a real server in the lead's environment; TLS through `yhp-tls --starttls postgres` |
| `http_min.yus` | `selfhost/std/http.yus` (`std.http.request/json/quote/unquote`, round 15: chunked, time-outs, urllib's request headers, the reference's error classes; no keep-alive, redirects are returned like the reference does) | done: `tests/test_native_http.py` (differential tests against the reference over a loopback server and a loopback TLS server) |

Release build requirements for the helpers (release machine only, never the user's): a C compiler and static glibc or musl; the SQLite amalgamation (pin the version and hash;
build with `-DSQLITE_THREADSAFE=0 -DSQLITE_OMIT_LOAD_EXTENSION` to drop dlopen and pthread from the helper); Go >= 1.21 with `CGO_ENABLED=0 -trimpath` (pin the Go version);
SHA256 of every helper in the release checksums; the YumiScript program finds helpers through a path it is given (argument, environment variable or a directory next to the program):
the discovery convention is a decision for the lead, the prototype takes the path as an argument.

## 9. Proven and not proven

Proven by `tests/test_native_process.py` (37 tests, run on 2026-12-06, 0 skipped; command in the module docstring):

* spawn with pipes, text and binary round trips, 1 MiB through a pipe, 20 children at once, exit codes 0/1/7/255, kill by signal (`-15`, `-9`), `poll`, `wait` with a timeout;
* the failure texts (missing program, permission, `ENOEXEC`, `ENOTDIR`, bad arguments, bad handles, double wait, closed stdin, broken pipe is an error and not a kill);
* environment (inherit, add, replace), working directory, `PATH` lookup of the child's environment, stderr modes, inherited stdout;
* no descriptor leak (equal counts before and after 500 spawns, failed spawns and early closes; the same program under `RLIMIT_NOFILE` 24), no zombie (read from `/proc` while a
  program with failed and finished spawns is alive; a waited child's `/proc` entry is gone), sockets not inherited by children, bounded handle table that recovers;
* `std.process.run` differential against the Python reference: 26 cases (exit codes, signals, stdout/stderr, binary and UTF-8, missing/permission errors, every invalid timeout, 200 KB on both
  streams, the 8 MiB limit, timeout 1 s), identical stdout and status; a timed-out child is killed and reaped;
* sockets: loopback, backlog, half-close, 768 KiB echo, a native HTTP server against `urllib`, a native HTTP client against `http.server`, refused/in-use/timeout/short-read/peer-gone texts,
  no descriptor leak over 300 connections;
* SQLite helper: static, no PT_INTERP; the demo creates a table, inserts (text with tab/newline/non-ASCII, blob, NULL, float), selects, updates, reports errors (no such table, syntax,
  unique violation) without ending the session; the database file is then read by Python's `sqlite3` (independent oracle); 500-row bulk; protocol error handling checked line by line;
* TLS helper: a real TLS 1.3 handshake and HTTPS GET against a local Python TLS server; an unknown certificate, a wrong host name and a refused connection are reported and verification cannot be skipped.

Not proven: any use of the public internet (no real Telegram, no real CA chain); PostgreSQL (nothing built); `std.sqlite` API compatibility with the reference (the demo client has its own small API);
chunked HTTP; Windows/macOS; the cost of option (c), (c') and (e) (estimates only); behaviour under memory pressure or with more than 256 children; helper reproducible builds; the helper binaries
themselves are not committed (built by `experiments/syslib/helpers/build.sh`); non-ASCII `"cwd"`/argv edge cases beyond one UTF-8 environment value; the merge with the other branches (the stage-F self-rebuild was re-measured on this branch only: `python3 scripts/native_bootstrap.py --quick` reported ALL CHECKS PASSED on 2026-12-06, with the runtime files added; it has to be repeated on the merged tree).

## 10. Files

* `selfhost/native/rt/proc.yus`, `selfhost/native/rt/net.yus` - the native modules; registration: `RUNTIME_FILES` in `selfhost/native/driver.yus`, `SYS_LIBRARY` in `selfhost/native/ir3.yus`, regenerated `selfhost/native/rtbundle.yus`.
* `experiments/syslib/helpers/{sqlite_helper.c,tls_pipe.go,build.sh}`, `experiments/syslib/{sqlite_client.yus,http_min.yus}`, `experiments/syslib/probes/*.yus`, `experiments/syslib/bench.py`.
* `tests/test_native_process.py`.


## 11. System-program backend (stage G, G.7): the helpers are written in YumiScript

Since 2026-12-08 the default `yhp-sqlite`, `yhp-tls` and the package-signature tool are programs in `selfhost/helpers/*.yus` (and `selfhost/ypm/sigtool.yus`), compiled by `yumic`, that
drive UNMODIFIED system programs; the protocols of sections 5 and 6, the discovery order and the clients are unchanged. No C, no Go, no own SQL engine, TLS or cryptography.

| helper | drives | required version | environment override | named error when missing |
|---|---|---|---|---|
| `yhp-sqlite` | the `sqlite3` shell (`.mode quote`, `.parameter set`, one process per open database) | 3.35 | `YUMI_SQLITE` | `sqlite3 program not found: install the sqlite3 package ...` (answer to `open`) |
| `yhp-tls` | `openssl s_client` (verification of chain and host name always on, `-starttls postgres`) | OpenSSL 3.0 | `YUMI_OPENSSL` | `ERR openssl program not found: install OpenSSL 3.x ...` (greeting) |
| ypm signatures | `openssl genpkey / pkey / pkeyutl -sign|-verify -rawin` (Ed25519; on Windows only verifying) | OpenSSL 3.0 | `YUMI_OPENSSL` | `openssl program not found ...` (ypm status 3) |

Search order for the programs: the environment variable, then `/usr/bin`, `/bin`, `/usr/local/bin`, `/opt/homebrew/bin`, then `PATH` (programs run with an empty environment must still find them).
Differences from the old static helpers are listed in `reports/DEPENDENCIES_G_INDEPENDENCE.md`, section 5 (error codes, the remaining PRAGMA/EXPLAIN/RETURNING cases of empty-result column names and NUL in result text, `--plain`,
no TLS half-close). The old C / Go helpers stay in `experiments/syslib/helpers` as an optional static backend (the `--helpers DIR` option of the native `dist` command); they are not built by `dist`, `artifacts` or the tests unless
`YUMI_TEST_HELPERS=c`. Sections 1, 2 and 8 describe that earlier design.
