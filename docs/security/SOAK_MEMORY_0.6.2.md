# The memory reading of the 0.6.2 soak: cause, leak check, fix (SEC-19), repeat

The first 60-minute soak of the 0.6.2 release candidate with limits (`web.cpu_limit(app, 2)`, `web.timeout(app, 10)`, the notes server of
`tests/load/webnotes.yus`) served 3 947 821 requests without a failure, but its memory criterion reported FAIL: the resident set (RSS) at the
last sample of the second half was 30 % above the first sample of the second half (limit 20 %). This page records the cause, the check that
there is no leak, the fix and the repeat. The criterion was not changed.

## 1. What the criterion measures

`tests/load/soak.py` samples the RSS every 30 s and compares two single samples: the first and the last of the second half. A short-lived
peak at either moment decides the verdict.

## 2. Diagnosis (diagnostic builds of the candidate; never part of a release)

| Run (soak client mix unless noted) | Sampled every 5 s | Result |
|---|---|---|
| A. 12.5 min, `native_mem_stats()` through an extra route | heap counters and RSS | `live_bytes` (allocated − freed, garbage included) between ≈ 4 MB and 20–63 MB in phases of minutes; RSS follows |
| B. 20 min, a full collection before each sample | what survives a full collection | 3–5 MB nearly always; single samples of 11, 21 and 59 MB, gone 5 s later |
| C. 10 min, B without the hostile clients | same | 2–3 MB after every collection, RSS 8–12 MB flat; soak verdict PASS |
| D. B plus a census of the large objects (> 12 KiB) | same | every spike is large objects of kind *word array* (list storage); the largest 16.5 MB |
| E. 60 min, D | same | objects other than large ones after a full collection: 0.9–2.2 MB, median 2.07 MB in both halves; no growth |

A 16.5 MB word array is a list of about 2 million items: one machine word per byte of a 2 MB request body. Among its payloads the hostile
clients of the soak send `POST /api/notes` with `Content-Length: 2000000`. `std.web` accepts bodies up to the upload limit plus 1 MiB
(9 MiB by default) before answering 413, so that its answers equal the reference, and `ecosystem/http` kept the received bytes in a list
builder: 8 bytes of heap per byte of body, more while the builder grew.

**Cause:** the RSS swings were the bodies in flight at the sample and their garbage until the next collection. **Not a leak:** after a full
collection the server holds the same 2 MB of its own data for the whole hour (run E). The repeat of the same check on the same candidate
build gave PASS by a hair (+19.6 % against 20 %), which shows how much the two-sample reading depends on chance with this workload.

## 3. The fix (SEC-19)

The memory cost of a request body was a finding of its own (present since 0.6.0): measured on the candidate, one 9 MB body raised the
server to 170 MB, ten parallel ones to 1.06 GB, thirty to 1.49 GB (connections were then dropped at the 2 GiB heap limit; the server kept
running). Changes:

* `ecosystem/http` keeps received bytes in byte buffers (one byte per byte) for server connections and outbound jobs;
* `limits["body_cap"]`: a Content-Length body larger than the application will take for that request is read and dropped as it arrives;
  the request is delivered with its head only and `std.web` answers it with the same 413 as before (same bytes on the wire, the
  connection stays usable, `Expect: 100-continue` unchanged);
* `limits["body_as_text"]`: a valid UTF-8 JSON or form body goes from the byte buffer straight to text, without a list of integers;
* `limits["body_text"]`: false — `std.web` decodes the body once, the server no longer makes a second text copy;
* multipart parts are built with exact capacity (no growth copies).

## 4. Before and after (peak RSS of the server; `std.web` app with a JSON route and an upload route)

| Load | Before | After |
|---|---|---|
| 1 × 2 MB JSON body (over the limit, 413) | 27.6 MB | 5.1 MB |
| 1 × 9 MB JSON body (413) | 170 MB | 5.1 MB |
| 10 × 9 MB JSON bodies at once (413) | 1 058 MB, 6.9 s | 6.1 MB, 2.1 s |
| 50 × 200 KB JSON bodies at once (201) | 118 MB | 29 MB |
| 1 × 8 MB upload (200) | 197 MB | 134 MB |
| 5 × 8 MB uploads at once (200) | 648 MB | 482 MB |

What remains for uploads is the representation of bytes in YumiScript itself: a list of integers, 8 bytes per byte (the request body and the
file data are each such a list). A compact representation of byte lists in the runtime is proposed for stage H.

## 5. The repeat of the affected check (same script, same criteria)

| Soak, 60 min, notes server with `cpu_limit(2)` and `timeout(10)` | Requests | Failed | Hostile bad answers | RSS over the hour | Memory criterion |
|---|---|---|---|---|---|
| candidate, first run | 3 947 821 | 0 | 0 | 13–75 MB | +30 % FAIL |
| candidate, repeat | 3 702 659 | 0 | 0 | — | +19.6 % PASS |
| with the fix | 3 268 475 | 0 | 0 | 9–15 MB | +9.8 % PASS |
| with the fix, a full collection every 5 s (leak check) | 3 252 460 | 0 | 0 | max 16 MB | −0.03 % PASS; after-collection heap median 3.41 MB / 3.47 MB (halves), max 5.9 MB |

The runs with the fix ran in parallel with each other and with the re-recording of the test expectations, which explains the lower request
count. Throughput was compared separately, before and after alternately, three 1-minute soaks each on the same
busy machine: 53 954 / 55 230 / 55 188 requests before, 60 689 / 56 270 / 56 901 after (+6 % on average, within the noise of a shared
machine): no loss.
