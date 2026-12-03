# Private generators and WebSocket memory, 3 December 2026

Raw results for the change that removed the serving root's policy lock, moved
every generated HTTP output to a request-private generator and replaced the
16x JSON WebSocket reservation. See [the benchmark guide](../../benchmarks.md)
and [the RDRAND guide](../../experimental-rdrand.md#reseed-latency-during-concurrent-reads)
for the summaries and their limits.

All results are author-reported from one shared virtual machine: 4 vCPUs of an
Intel Xeon at 2.10 GHz (KVM, RDRAND exposed), 16 GiB, Linux 6.18.44, Go
1.26.11, linux/amd64. "Before" is commit `7afad34` in a separate checkout; its server code is that
of v2.10.1. The change shipped in v2.11.0.
Neighbouring load on a shared host moves single results by tens of percent;
compare medians and the spread between repetitions.

| Files | Command, from the repository root |
| --- | --- |
| `reseed-latency-*.txt` | `go test ./cmd/entropy-server/internal/drbg -run '^$' -bench ReseedLatencyDuringPrivateReads -benchtime=200x -count=3` |
| `rdrand-reseed-latency-*.txt` | `go test ./cmd/entropy-server/internal/drbg -run '^$' -bench RDRANDReseedLatency -benchtime=100x -count=3` |
| `private-read-parallel-*.txt` | `go test ./cmd/entropy-server/internal/drbg -run '^$' -bench PrivateReadParallel -cpu=1,2,4 -benchtime=1s -count=3` |
| `http-outputs-*.txt` | `go test ./cmd/entropy-server -run '^$' -bench GeneratedHTTPOutputsParallel -cpu=1,4 -benchtime=1s -count=5` |
| `byte-frame-formats-*.txt` | `go test ./cmd/entropy-server -run '^$' -bench BenchmarkByteFrameFormats -benchmem -count=5` |

`private_read_bench_test.go` and `http_private_test.go` are new. They were
copied unchanged into the "before" checkout, where their tests of the new
behaviour fail and only the benchmarks were run. Three differences between
the two sides are deliberate:

- `BenchmarkRDRANDReseedLatency` holds each reader at the first hardware call
  of a read. Reads are now generated in 64 KiB chunks, so the "after" harness
  holds only the first chunk of each read; the "before" harness is unchanged.
- `BenchmarkByteFrameFormats` now reuses one encoder for all frames of a case,
  as a connection does. "Before" allocates its scratch for every frame, which
  is what the server did.
- In `http-outputs-*.txt`, `random-1MiB` already used a private generator
  before the change and serves as the control.

`websocket-json-consumers.json` holds one report per scenario and run for the
[JSON consumer measurement](../../benchmarks.md#json-websocket-consumers):
three runs of each "before" and "after" scenario against fresh servers, and one
run of an intermediate build that changed only the reservation. The `client`
object is the consumer's own report. Server memory comes from `/proc`, the
reservation and rejection counters from `/metrics`, and `go_heap` from the
runtime's memory statistics at the end of the run. The consumer was a short Go
program written for this measurement and is not part of the repository.
