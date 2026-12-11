# Headless HTTP PULL buffer reuse, 11 December 2026

This bounded study checks the v2.13.1 candidate's private HTTP response-buffer
reuse against the exact current-main parent. It separates client behavior from
server delivery by also replaying a checksum-pinned independent receiver against
three server versions. These are loopback transport and process-resource
measurements, not entropy-quality, physical-source or network benchmarks.

The accepted medians and ranges are in [summary.csv](summary.csv). Every client
run ended normally, reported at least one complete frame, and satisfied
`received_bytes == received_frames * payload_bytes`. Every independent probe
reported zero errors and validated status, content type, declared length and the
complete body. No failed or partial run is included.

## Revisions and binaries

| Subject | Source | Executable SHA-256 |
| --- | --- | --- |
| Control client | current main `d9b5ad036be6a5db26ba83a5ff75019e560f2719` | `5ced302f668ef9230a31957847e40202149defa5ce42819d38d8f88238f5aad4` |
| Candidate client | same base plus HTTP reuse; `http_client.go` `3838ae6d...`, `monitor.go` `13884619...` | `3247863c1ee64484b6943b14927004138ac165fb8f165be2b4f3c4503b9999a4` |
| v2.12.1 server | tag commit `4bb4f3608bb8fa5c02d4a3994895f82013b2a890` | `bfc461a1d46c3d0a75d25148161d96a20827bd93ec691fc420012841ecf9fcba` |
| v2.13.0 server | tag commit `fcb0f6460396d4605591f0721e8677fe5b0b0098` | `51e02acedb0de36b9ec6710d2fbbb8ff2d0a24b263fd7776e534f790adb52846` |
| Candidate server | candidate working tree; server implementation unchanged by the client patch | `ef2869bfc45b0e6c6442ef3532be9d4db26210340d3f0e9441ea5eefd997f18e` |
| Independent receiver | issue #155 `probe.go`, source SHA-256 `0c8d7c39...0573e` | `466e86ff118088388e2737a3b463b982709e08a976722672235cae198fc78a94` |

Release archives and their server binaries were verified against each release's
published `checksums.txt`. All local binaries used Go 1.26.11, `CGO_ENABLED=0`,
`GOAMD64=v1`, `-trimpath`, `-buildvcs=false` and `-ldflags='-s -w'`.

## Client A/B method

The host was a five-vCPU AMD EPYC 9V74 KVM guest with 34 GiB RAM, Linux x86-64
6.18.64. It is a second VM configuration relative to the earlier four-vCPU
issue #156 study, not a different physical CPU family. The candidate server used
AES-256-CTR, `/dev/urandom`, `GOMAXPROCS=2` and CPUs 0–1. One client used
`GOMAXPROCS=2` and CPUs 2–3.

Both clients requested one response at a time with a 1 ms target interval,
one analysed byte, a one-hour analysis interval, disabled capability discovery
and a 30-second request timeout. Three rounds alternated control/candidate order.
The main runs lasted ten seconds. HTTP used loopback plaintext. HTTPS used the
same server with a generated `localhost` certificate supplied as a trusted root
through `SSL_CERT_FILE`; verification was never disabled.

RSS was sampled from `/proc/<pid>/statm` every 20 ms. CPU is whole-child user plus
system time divided by wall time. `GODEBUG=gctrace=1` supplied GC counts. Because
writing thousands of control GC lines is itself observable work, separate
five-second A/B confirmations at 8 and 32 MiB ran without GC tracing. The table
below uses those no-trace medians for throughput, CPU and RSS; GC columns come
from the ten-second trace runs.

| Transport / payload | Throughput, control → candidate | Candidate change | CPU cores, control → candidate | Peak sampled RSS, control → candidate | GC cycles in 10 s, control → candidate |
| --- | ---: | ---: | ---: | ---: | ---: |
| HTTP / 8 MiB | 1,620.7 → 1,791.9 MiB/s | +10.6% | 0.799 → 0.528 | 25.1 → 21.8 MiB | 2,075 → 2 |
| HTTP / 32 MiB | 1,727.9 → 1,804.7 MiB/s | +4.4% | 0.794 → 0.582 | 73.4 → 41.3 MiB | 544 → 1 |
| HTTPS / 8 MiB | 923.1 → 1,062.4 MiB/s | +15.1% | 0.997 → 0.729 | 34.3 → 26.9 MiB | 770 → 4 |
| HTTPS / 32 MiB | 1,107.1 → 1,094.3 MiB/s | -1.2% | 0.887 → 0.756 | 76.5 → 49.9 MiB | 361 → 2 |

The 32 MiB HTTPS throughput ranges overlap broadly (control 1,062–1,133;
candidate 1,082–1,184 MiB/s), so the −1.2% median is not evidence of a
regression. The CPU, RSS, GC and allocation results consistently show the
intended reduction in memory churn. At 64 KiB, a 1 ms request cadence limits
both clients to about 57–58 MiB/s; trace-run throughput differed by less than
0.7%, while median GC cycles fell from 316 to 14 on HTTP and 354 to 17 on HTTPS.

## Allocation benchmark

Five two-second in-memory runs per case removed network and server variation.
The eligible leased path allocated 1,009 B/op at every size. The legacy path
allocated 8,438,744 B/op at 8 MiB and 33,604,568 B/op at 32 MiB. Median time fell
from 408,534 to 99,878 ns/op at 8 MiB and from 2,174,414 to 448,376 ns/op at
32 MiB. Those rates describe a synthetic body reader, not achievable network
throughput.

The deterministic idle-retention ceilings reported by the benchmark were
196,608 bytes at 64 KiB, 25,165,824 bytes at 8 MiB and 33,554,432 bytes at
32 MiB. They reflect both the three-slot ceiling and the 32 MiB aggregate cap.

Reproduce the focused benchmark with:

```sh
GOMAXPROCS=1 go test ./cmd/entropy-client/internal/client -run '^$' \
  -bench 'BenchmarkFetchEntropySized(Leased)?$' -benchmem -benchtime=2s -count=5
```

## Independent receiver and versioned servers

The independent receiver from the issue #155 reproduction appendix keeps one
HTTP/1.1 connection busy, drains through a 64 KiB scratch buffer, validates every
complete response and has source SHA-256
`0c8d7c3955cae0eb807b72633b50cbd2fe1739b66c7eca419827ae2b9000573e`.
Three rounds per cell used one connection, a one-second warm-up and a five-second
window. Server and payload order rotated between rounds.

| Payload | v2.12.1 median (range) | v2.13.0 median (range) | Candidate median (range) |
| --- | ---: | ---: | ---: |
| 64 KiB | 456.5 (455.8–468.5) | 452.4 (425.0–502.7) | 470.7 (469.5–497.2) MiB/s |
| 8 MiB | 1,748.4 (1,713.8–1,776.7) | 1,808.0 (1,742.8–1,845.5) | 1,751.2 (1,707.9–1,824.4) MiB/s |
| 32 MiB | 1,840.6 (1,812.6–1,888.3) | 1,819.0 (1,789.3–1,889.8) | 1,831.1 (1,627.1–1,930.2) MiB/s |

The ranges overlap. This small timeline detects no systematic server-delivery
regression and does not attribute normal VM variation to a release.

## Raw evidence and limits

The accepted raw files retained for the issue update have these SHA-256 values:

- ten-second A/B CSV: `d9ba436cf8255feb155d6ccb7d242a87cf600feadd0b4366ba0d29fa2578f4c0`;
- no-GC confirmation CSV: `ae09d9d7ba055d190e7c1682664f2e5090bf8f8fefb5c26eea65a409aa222b77`;
- independent-server CSV: `ce2828d6731abc4f356eeaa47e50ac2899f05118c8b1a56909fe6498c0d91d52`;
- benchmark output: `e9861558331df83d3e6ee9197ea2dcdcef6a1887c5b5d02d02b5220a3cf4b40c`.

The runs are short, local, sequential and share one VM between server and client.
Sampled RSS can miss a brief peak. CPU placement limits contention but does not
turn loopback into a remote-network result. The TLS certificate was explicitly
trusted but the path has no WAN delay, packet loss or proxy. One CPU model and
one Go version were tested. Results do not qualify Windows, macOS, ARM, ARMEB,
hardware entropy, long-term heap stability or randomness quality.
