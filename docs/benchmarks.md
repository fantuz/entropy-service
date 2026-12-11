# Performance

See the [Linux v2.0.3 assessment](linux-performance-v2.0.3.md) for the controlled
comparison with the last pre-Windows revision and its raw measurements. The
[client terminal guide](client-terminal.md#waterfall-rendering-cost) records the
subsequent waterfall optimization, including varying-input benchmarks.

## Headless WebSocket throughput by client version

Five clients from v2.10.1 through the v2.12.1 candidate received the same binary streams from a v2.12.0 server. The 30 Linux loopback trials cover one 8 MiB stream with default diagnostics and eight 1 MiB streams with minimal analysis. Each CSV row records the client commit, run order, frame count, payload bytes and elapsed seconds. Divide payload bytes by elapsed seconds and 1,048,576 to recover aggregate MiB/s. [Release comparison](releases/v2.12.1.md#five-versions-of-headless-websocket-push) · [Download trial CSV](benchmark-results/headless-push-2026-12-07.csv) · [Reproduction instructions](https://github.com/fantuz/entropy-service/issues/156#issuecomment-7489787389)

## Mixed HTTP and WebSocket audit

Use the same workload when comparing releases or considering a WebSocket
budget change. On a dedicated Linux host, build the two binaries to compare
and run the following from the repository root with Python 3.11 or later.
Each run uses one server, a 50 ms target cadence and all six combinations
of 1, 8 and 32 MiB payloads with one or four clients **per transport**.
The largest case starts four HTTP clients and four raw WebSocket clients together.

```sh
make build
(
./bin/entropy-server -http=127.0.0.1:8080 -enable-https=false -debug=true \
  -device=/dev/urandom -require-device=true -drbg=aes-256-ctr > server-audit.log 2>&1 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true' EXIT
curl --fail --retry 10 --retry-connrefused http://127.0.0.1:8080/ready
python3 scripts/benchmark_mixed.py --server-pid "$server_pid" --seconds 30 \
  --out mixed-raw-1 > mixed-raw-1.jsonl
)
```

The JSONL summary records client/server binary hashes, aggregate delivered
MiB/s and the nearest-rank p95/p99 of the client's receive wait for each
transport. HTTP measures the complete fetch. WebSocket reads include waiting
for the server's next frame. Counts show how many observations support each
percentile. The throughput denominator includes client startup and drain.
CPU is reported in cores consumed. RSS is sampled from the server every 50 ms,
and allocation traffic is taken from the Go runtime's cumulative `TotalAlloc`
counter via its local debug listener. Each case records the changes in the six
HTTP/WS admission rejection counters. Per-client reports and error logs remain
in the output directory, including after a failed run.

Use the HTTP port belonging to the supplied PID. The harness checks the debug
listener's command line against that PID and uses the selected HTTP port for
traffic and admission counters. Each client must deliver at least one timed
frame and finish its measurement. Throughput includes all received frames;
the latency percentiles use only frames with timing records.

Repeat at least three times with fresh servers and output paths. Keep the Go
version, CPU allocation, server flags and client placement with the results.
Compare the default budget first. The matrix uses raw frames; JSON consumers,
including slow readers and TLS, are measured separately in
[JSON WebSocket consumers](#json-websocket-consumers). [Admission limits](operations.md#resource-limits)

The focused comparisons for this audit also run independently of network speed.

```sh
go test ./cmd/entropy-server -run '^$' -bench BenchmarkImagePNG -benchmem -count=5
go test ./cmd/entropy-client/internal/client -run '^$' -bench 'BenchmarkFetchEntropySized(Leased)?$' -benchmem -count=5
```

The leased cases exercise the headless HTTP acquisition loop's private response
buffers at 64 KiB, 8 MiB and 32 MiB. Reuse is limited to plain responses whose
fixed decoded length exactly matches the request. The pool keeps no more than
three idle buffers and no more than 32 MiB in total; its `retained-max-B` metric
reports that deterministic upper bound. Unknown, chunked, content-encoded,
decompressed and mismatched responses retain their bounded legacy path. Partial,
failed and cancelled responses are never delivered; any eligible private storage
is returned to the same loop. This in-memory benchmark isolates allocation
traffic and is not a network throughput result.

On the v2.13.1 candidate, five two-second runs on the second AMD EPYC 9V74 VM
(Linux 6.18.64, Go 1.26.11, `GOMAXPROCS=1`) produced the same allocation counts
in every run:

| In-memory response | Allocated bytes/op | Allocations/op | Maximum retained idle bytes |
| --- | ---: | ---: | ---: |
| Legacy 8 MiB | 8,438,744 | 13 | 0 |
| Leased 8 MiB | 1,009 | 12 | 25,165,824 |
| Legacy 32 MiB | 33,604,568 | 13 | 0 |
| Leased 32 MiB | 1,009 | 12 | 33,554,432 |

The retained column is the configured pool ceiling, not additional allocation
per response or measured process RSS. The mock transport excludes sockets, TLS,
server generation and consumer processing; use the mixed audit for end-to-end
resource measurements.

The [v2.13.1 HTTP PULL study](benchmark-results/http-pull-reuse-2026-12-11/README.md)
adds alternating control/candidate runs over HTTP and verified HTTPS, sampled
client CPU/RSS/GC data, and a checksum-pinned independent receiver against
v2.12.1, v2.13.0 and the candidate server. Its compact
[summary CSV](benchmark-results/http-pull-reuse-2026-12-11/summary.csv) contains
only accepted complete-response runs; the study documents the short-loopback
and single-CPU-family limits explicitly.

On Linux amd64 with Go 1.26.11, an AMD EPYC 9V74 VM and `GOMAXPROCS=1`, the 1024 × 1024 RGB handler completed loopback GETs in about 10 ms
with PNG compression disabled, compared with 157–158 ms using default PNG
compression. Each version ran two batches of seven requests after warmup.
Corresponding decoded pixel buffers matched. The heatmap keeps its own encoder
setting. In a separate in-memory HTTP transport benchmark, allocation traffic
per 32 MiB pull fell from 77,251,264 to 33,604,568 bytes (five runs, 25 pulls
per size). Use the mixed audit above to measure process memory under load.

For release comparisons, also exercise the default Shannon display with a
fresh browser profile and a profile with a saved threshold. Navigate away
from an upload, press Back, and analyze a second file. Open and hide the
byte and colour viewers and observe active WebSocket sessions through
hide, return, Back and Forward in Chromium and Firefox. For native packages,
compare the platform-tested archive checksums with the public release manifest.
For device-specific claims attach a [physical qualification record](hardware-qualification.md)
covering device and driver identity, read throughput, cancellation, disconnect
and recovery. Record hardware results separately from software-only runs.

## Private generators and the serving root

Every generated response and every entropy WebSocket reads from its own
generator. A generator takes the serving root's mutex only to derive a 64-byte
seed and checks the root's serving decision from a published snapshot. Three
opt-in benchmarks show what that changes. None of them involves a network.

```sh
go test ./cmd/entropy-server/internal/drbg -run '^$' -bench ReseedLatencyDuringPrivateReads -benchtime=200x -count=3
go test ./cmd/entropy-server/internal/drbg -run '^$' -bench PrivateReadParallel -cpu=1,2,4 -benchtime=1s -count=3
go test ./cmd/entropy-server -run '^$' -bench GeneratedHTTPOutputsParallel -cpu=1,4 -benchtime=1s -count=5
```

`BenchmarkReseedLatencyDuringPrivateReads` times `root.Reseed` while private
generators read 32 MiB at a time, the default sample limit. The reseed used to
wait for whole reads; it now waits for none.

| Backend | Concurrent 32 MiB readers | Before: p50 / p99 (ms) | After: p50 / p99 (ms) |
| --- | ---: | ---: | ---: |
| AES-256-CTR | 0 | 0.007 / 0.035 | 0.007 / 0.040 |
| AES-256-CTR | 1 | 9.32 / 12.3 | 0.007 / 0.053 |
| AES-256-CTR | 4 | 8.03 / 14.9 | 0.011 / 0.103 |
| ChaCha20 | 0 | 0.004 / 0.032 | 0.004 / 0.030 |
| ChaCha20 | 1 | 59.4 / 80.2 | 0.005 / 0.017 |
| ChaCha20 | 4 | 64.8 / 103 | 0.009 / 0.052 |

Each run timed 200 reseeds; the table gives the median of three run
percentiles. The slowest single reseed fell from 122 ms to 4.1 ms. Direct
RDRAND output is covered in
[the RDRAND guide](experimental-rdrand.md#reseed-latency-during-concurrent-reads).

`BenchmarkGeneratedHTTPOutputsParallel` drives one route from every benchmark
goroutine against one serving root. Routes that used to read the root's stream
directly no longer queue on its mutex:

| Route | Backend | 1 CPU: before → after | 4 CPUs: before → after |
| --- | --- | ---: | ---: |
| `/v1/data/test?bytes=1048576` | AES-256-CTR | 213 → 192 µs | 246 → 56 µs |
| `/v1/data/test?bytes=1048576` | ChaCha20 | 1825 → 1758 µs | 2110 → 426 µs |
| `/v1/data/test?bytes=65536` | AES-256-CTR | 22.8 → 25.9 µs | 29.0 → 18.7 µs |
| `/v1/data/test?bytes=65536` | ChaCha20 | 130 → 137 µs | 141 → 40.6 µs |
| `/v1/meta/random?words=20` | AES-256-CTR | 18.9 → 19.1 µs | 16.8 → 8.7 µs |
| `/v1/meta/random?words=20` | ChaCha20 | 17.6 → 21.7 µs | 15.1 → 8.1 µs |
| `/v1/image/random?size=256` | AES-256-CTR | 840 → 741 µs | 493 → 353 µs |
| `/v1/image/random?size=256` | ChaCha20 | 1041 → 1202 µs | 776 → 467 µs |
| `/v1/data/test?bytes=64` | AES-256-CTR | 2.07 → 3.62 µs | 2.41 → 3.57 µs |
| `/v1/data/test?bytes=64` | ChaCha20 | 1.89 → 3.28 µs | 2.26 → 4.35 µs |
| `/v1/data/random?bytes=1048576` (control) | AES-256-CTR | 203 → 177 µs | 65.6 → 57.7 µs |

Values are median time per request over five runs. A private generator costs a
response about 1 to 2 µs and 0.7 to 1.5 KiB of allocation, which is the whole
of the increase for 64-byte bodies. QR codes are dominated by image encoding
and did not move beyond run-to-run variation. On one CPU nothing contends for
the root, so that column shows only the cost side. Apart from the 64-byte
rows, its differences are within the spread between runs, which reached 80%
for single cases on this host.

`BenchmarkPrivateReadParallel` reads from one private generator per goroutine.
With the root's read lock gone from every read, 64-byte reads took 22 to 42%
less time at 1, 2 and 4 CPUs. One-MiB reads are bounded by the cipher and did
not move beyond run-to-run variation. Small reads still do not scale linearly
with CPUs: every read adds to one process-wide generated-bytes counter.

These are author-reported results from one shared virtual machine: 4 vCPUs of
an Intel Xeon at 2.10 GHz, Linux 6.18.44, Go 1.26.11. "Before" is commit
`7afad34`, which has the server code of v2.10.1; "after" shipped in v2.11.0. [Raw results and method](benchmark-results/private-generators-2026-12-03/README.md)

## JSON WebSocket consumers

A JSON stream reserves its sample plus 128 KiB, like the binary formats plus
64 KiB for the encoder's two fixed buffers. Releases before v2.11.0 reserved
sixteen times the sample. The measurement below checks that reservation against the
resident memory of a real server under JSON clients, at the default
`-ws-memory-mib=1024` and `-ws-max-connections=128`.

| Sample, interval | Build and format | Admitted | Reserved (MiB) | Peak RSS (MiB) | Server CPU (cores) | Egress (MiB/s) | Message transfer p50 / p99 (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 MiB, 5 s | Before, JSON | 1 of 2 | 512.1 | 58.5 | 0.03 | 17.8 | 0.125 / 0.134 |
| 32 MiB, 5 s | After, JSON | 31 of 32 | 995.9 | 1022.1 | 0.70 | 606.2 | 0.508 / 0.902 |
| 32 MiB, 5 s | After, compact | 31 of 32 | 993.9 | 1021.2 | 0.28 | 181.9 | 0.012 / 0.029 |
| 32 MiB, 5 s | After, JSON over TLS, four slow readers | 31 of 32 | 995.9 | 1024.3 | 0.79 | 529.1 | 0.886 / 1.306 |
| 1 MiB, 1 s | Before, JSON | 63 of 129 | 1011.9 | 134.7 | 0.30 | 201.3 | 0.004 / 0.008 |
| 1 MiB, 1 s | After, JSON | 128 of 129 | 144.0 | 162.9 | 0.59 | 400.1 | 0.003 / 0.007 |
| 1 MiB, 1 s | After, compact | 128 of 129 | 136.0 | 156.6 | 0.18 | 120.0 | < 0.001 / 0.001 |

Values are medians of three runs, each against a fresh server. An idle server
used 25 MiB, so resident memory follows the reservation in every "after" row:
JSON and compact streams of one size cost the same memory. JSON still costs
2.5 to 3.3 times the CPU and 3.33 times the egress of compact for the same
samples. Every refused connection received 503: the memory budget in the
32 MiB and "before" rows, the connection limit in the 1 MiB "after" rows.

The four slow readers drained 2 MiB/s each and could not take a 107 MiB
message within the 5-second write deadline. The server closed those four
connections and released their reservations; the other 27 streams delivered
every message. Their transfer times are for the 27 unthrottled readers.

The fixed JSON buffers matter. A build that only lowered the reservation and
still allocated encoder scratch for every frame peaked, in one run of each
case, at 1116 MiB for the 31 full-size streams and at 272 MiB for the 128
one-MiB streams (144 MiB reserved), because the Go collector lets the heap
approach twice its live size before it runs. The encoder now keeps its buffers for the life of the
connection and a JSON frame allocates about 100 bytes whatever its size.
`TestByteStreamsStayWithinTheirReservation` holds every format to that over a
real connection.

These are author-reported results from one shared virtual machine: 4 vCPUs of
an Intel Xeon at 2.10 GHz, 16 GiB, Linux 6.18.44, Go 1.26.11, server and
clients on the same host over loopback, AES-256-CTR, `-device=/dev/urandom`.
Egress and transfer times include the clients' share of those four CPUs; they
are not network results. "Before" is commit `7afad34`, which has the server
code of v2.10.1. Runs lasted 60 seconds
for 32 MiB samples and 30 seconds for 1 MiB samples. A 60-second run cannot
show slow growth; the allocation test above is the guard against it. Clients
opened the listed number of `/bytes` connections 20 ms apart, read and
discarded every message, and timed each one. Resident memory was sampled from
`/proc` every 250 ms, with the peak taken from `VmHWM`. Reservations and
rejections come from `/metrics`. The client was a short Go program written for
this measurement and is not part of the repository.
[Per-run reports](benchmark-results/private-generators-2026-12-03/README.md)

## Application payload size

For a **32 MiB generated sample**, current encoder payloads are:

| Route/format | Application bytes sent | What the client receives |
| --- | ---: | --- |
| `/stream` | 33,554,432 | Raw sample. |
| `/bytes?format=json` | 111,848,205 | Hex + Base64 + digest, approximately 106.7 MiB. |
| `/bytes?format=compact` | 33,554,464 | Digest + raw sample: 32 bytes overhead. |
| `/bytes?format=preview` | 292 | Generated size, digest of the full sample and its first 256 bytes. |
| `/colors?format=hash` | 93 | Digest and sample length; no raw sample. |

Sizes include JSON's trailing newline and exclude HTTP Upgrade, WebSocket framing and TLS overhead. Compact cuts application payload by about **70% versus the JSON byte format**. Ordinary binary HTTP and `/stream` were already raw and do not incur that 3.33× text-encoding expansion.

## Encoding benchmark

The tracked `BenchmarkByteFrameFormats` benchmark measures SHA-256 plus format encoding of an already allocated sample into `io.Discard`. It excludes DRBG generation, sockets, TLS and browser processing; its input-processing rate is not a network-transfer result.

Measured from commit [01ed418](https://github.com/fantuz/entropy-service/commit/01ed41846d3ecd340db176ded8cb2e820b87bcc1) on an AMD EPYC 9V74 VM, Linux amd64, Go 1.24.4, with 9 visible logical CPUs. The benchmark loop is serial. Three 300 ms runs per case, medians rounded:

| Sample | JSON time/op | Compact time/op |
| --- | ---: | ---: |
| 512 KiB | 4.73 ms | 0.319 ms |
| 8 MiB | 77.57 ms | 5.42 ms |

The compact encoder allocated 32 B/op beyond the existing sample buffer in these runs. That is an encoder allocation measurement, not the complete connection's memory footprint. The JSON encoder allocated 35,296 B/op at these sizes. Since it keeps its scratch for the life of a connection, it also allocates 32 B/op (author-reported: Intel Xeon 2.10 GHz VM, Go 1.26.11, five runs per case), and its median throughput on that host rose from 386 to 499 MB/s for 512 KiB samples and from 415 to 434 MB/s for 8 MiB samples. Reproduce on your hardware:

```sh
go test ./cmd/entropy-server -run '^$' -bench '^BenchmarkByteFrameFormats$' -benchmem -benchtime=300ms -count=3
```

## HTTP throughput benchmarks: Ryzen 5 3500U

Author-reported measurements on an **AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx**, using `/v1/data/random` over local HTTP. Both runs used **32 wrk threads**, **64 connections**, a **10-second requested duration** and a **3-second timeout**. The commands differ only in the requested response size:

```sh
# 256 KiB per response
wrk -t32 -c64 -d10s --latency --timeout 3 'http://localhost:8080/v1/data/random?bytes=262144'

# 1 MiB per response
wrk -t32 -c64 -d10s --latency --timeout 3 'http://localhost:8080/v1/data/random?bytes=1048576'
```

| Metric | 256 KiB responses | 1 MiB responses |
| --- | ---: | ---: |
| Bytes per response | 262,144 | 1,048,576 |
| Completed requests | 106,029 | 36,857 |
| Measured duration | 10.03 s | 10.07 s |
| Requests/s | 10,566.28 | 3,658.70 |
| Transfer/s, original wrk label | `2.58GB` | `3.57GB` |
| Total read, original wrk label | `25.92GB` | `36.01GB` |
| Mean latency | 8.02 ms | 25.13 ms |
| Median latency (p50) | 4.62 ms | 11.64 ms |
| p75 latency | 13.06 ms | 39.47 ms |
| p90 latency | 19.23 ms | 64.31 ms |
| p99 latency | 35.85 ms | 120.08 ms |
| Maximum latency | 89.66 ms | 259.94 ms |

These short **loopback HTTP delivery** runs include work by both the server and local load generator. They measure delivery of DRBG output rather than raw QRNG speed or physical network bandwidth. Transfer figures retain wrk's printed unit labels and include HTTP overhead. No socket errors are listed in either supplied log. The tested revision, DRBG backend, seed source, Go version and `GOMAXPROCS` were not supplied with the results.

<details>
<summary>Full wrk output: 256 KiB responses</summary>

```text
Running 10s test @ http://localhost:8080/v1/data/random?bytes=262144
  32 threads and 64 connections
  Thread Stats   Avg      Stdev     Max   +/- Stdev
    Latency     8.02ms    8.45ms  89.66ms   84.42%
    Req/Sec   331.76     80.65   640.00     69.41%
  Latency Distribution
     50%    4.62ms
     75%   13.06ms
     90%   19.23ms
     99%   35.85ms
  106029 requests in 10.03s, 25.92GB read
Requests/sec:  10566.28
Transfer/sec:      2.58GB
```

</details>

<details>
<summary>Full wrk output: 1 MiB responses</summary>

```text
Running 10s test @ http://localhost:8080/v1/data/random?bytes=1048576
  32 threads and 64 connections
  Thread Stats   Avg      Stdev     Max   +/- Stdev
    Latency    25.13ms   28.10ms 259.94ms   84.53%
    Req/Sec   114.97     46.36   363.00     72.57%
  Latency Distribution
     50%   11.64ms
     75%   39.47ms
     90%   64.31ms
     99%  120.08ms
  36857 requests in 10.07s, 36.01GB read
Requests/sec:   3658.70
Transfer/sec:      3.57GB
```

</details>

For your own comparisons, vary the payload, concurrency, backend and `GOMAXPROCS` one at a time. Record the server flags, CPU, Go version, latency percentiles, errors and memory use alongside throughput. Remote and TLS clients exercise different constraints from these local HTTP runs. Use the [statistical tests](statistical-tests.md) separately to assess output characteristics.


## Reproducing measurements on your machine

Record the context **before** comparing results:

```sh
git rev-parse HEAD
go version
go env GOOS GOARCH CGO_ENABLED
uname -a
lscpu | head -n 25
```

Record server flags (including `-drbg`, source, HTTPS, connection/memory limits and listener addresses), whether the load generator runs on the same host, and the exact payload size. Run several trials and report medians with a latency percentile distribution and error count. Treat a `wrk` response rate or `Transfer/sec` value as **application delivery**, not physical entropy production.

For a reproducible output capture, run `bash scripts/benchmark-http.sh` after starting the server. The script records the local git revision and environment, runs a small matrix of HTTP payload sizes, and stores raw `wrk` results. Document the live server's flags separately.

An example (local laboratory only):

```sh
./bin/entropy-server -device=/dev/urandom -enable-https=false \
  -http=127.0.0.1:8080 -drbg=chacha20
wrk -t4 -c32 -d30s --latency --timeout 3s \
  'http://127.0.0.1:8080/v1/data/random?bytes=262144'
```

Repeat with `-drbg=aes-256-ctr` under otherwise identical conditions. If comparing against a prior release, also record heap allocations and CPU profiles. Synthetic/isolated encoder benchmarks do not include network, TLS or entropy sourcing; don't compare their rates directly with HTTP service measurements.

Historical measurements below are preserved **as originally reported** with qualifications; missing version/backend/source parameters were not reconstructed.

[Back to README](../README.md) · [Technical reference index](README.md)
