# Client capability discovery and performance

Capability discovery, performance reporting and initial adaptive pacing are
available from v2.7.0. The request-timeout option and +33%/−50% adaptive steps
require v2.8.0 or newer. Use matching server/client binaries and GUI source or the
bundled Windows installer. Linux, Windows and macOS share the same flags and
desktop controls.

## Discover the selected server's limits

`GET /v1/capabilities` is a small, read-only JSON endpoint. For example:

```json
{"schema_version":1,"service":"entropy-service","version":"2.x.y","max_bytes":33554432,"transports":["http","websocket"],"websocket_min_refresh_ms":1,"websocket_max_refresh_ms":60000,"http_timeouts":{"read_ms":10000,"read_header_ms":10000,"write_ms":10000,"idle_ms":60000,"sample_idle_ms":10000,"sample_max_ms":120000}}
```

Older servers omit `http_timeouts`. The raw sample routes
(`/v1/data/random` and `/v1/data/test`) renew their write window after
successful bounded chunks, capped by the absolute sample duration. The
settings are server-side limits, not promises about client, TLS, or reverse
proxy timeouts or how much the peer has received. A transfer interrupted
after its headers were sent can be short; reject it unless the complete
advertised body arrives. Other routes keep the listener policy and WebSocket
write deadlines are unchanged.

`max_bytes` is the operator's actual `-max-bytes`, rather than an assumed 32 MiB.
Transports describe the acquisition protocols, not additional listening addresses.
The interval range describes accepted raw `/stream` requests; it is not an FPS or
throughput guarantee. Capability discovery does not generate random data, test
hardware, assert readiness or expose device identities, registry entries, local
paths or certificate/key material. It remains usable when generation is paused;
check `/ready` for the live generation policy.

The client supports:

| Option | Behavior |
| --- | --- |
| `-capabilities=auto` (default) | Probe recognized entropy-service routes once; continue with CLI bounds if an older/custom server has no usable capability document. |
| `-capabilities=required` | Require a valid capability document before acquisition. |
| `-capabilities=off` | Make no discovery request; retain the existing request/error behavior. |

For `/v1/data/random`, `/v1/data/test` and `/stream`, discovery preserves a
reverse-proxy path prefix: `/entropy/stream` discovers
`/entropy/v1/capabilities` on the same authority. `ws` maps to `http`, and `wss`
to `https`, without guessing another port. Auto mode skips unrecognized data
paths. Required mode probes `/v1/capabilities` at the selected origin for those
custom paths. Query parameters and fragments are omitted; same-origin URL Basic
Auth is retained. Deployments requiring query-token authentication can use `off`
or provide access to the capability route through their authenticated proxy.

Discovery uses acquisition TLS/proxy settings, refuses redirects, limits the
response to 16 KiB and has a one-second deadline. Invalid/unsupported documents
are unavailable in auto mode and errors in required mode. A valid document that
rejects the chosen size, transport or WebSocket interval stops startup with an
explanation; auto mode does not ignore a known limit. Payloads are never silently
shrunk. Discovery precedes measurement, preflight generation and raw-output
opening. `-describe-json` remains entirely offline.

## Read the performance view

HTTP pull has a separate `-request-timeout` budget, also exposed as **HTTP
request timeout** in GUI Options. The default remains three seconds; an explicit
value from 1 ms to 30 seconds can accommodate large samples or slow links.
`0` selects the default. Adaptive pacing does not raise this budget. A run's
duration/cancellation can stop a request earlier, and transport dial/TLS limits
still apply. Interactive HTTP preflight uses the same budget as the measured
requests. The request budget is included in configuration/JSONL settings.

The normal terminal monitor and the desktop client's **Connection & performance**
section distinguish:

- **Requested FPS/rate:** the original `-refresh` and `-slice` target.
- **Effective target:** the current scheduling interval; equal to the requested
  value with fixed pacing. For WebSocket, this is the requested server cadence.
- **Average received FPS/throughput:** all monitored frames/bytes divided by the
  measured run's elapsed time, including connection setup and stalls. This is an
  average over the run, not instantaneous bandwidth or analysed-sample FPS.
- **Receive wait:** the complete request/message read, including server pacing,
  generation and transfer. It is not a measurement of network latency alone.
- **Analysis/output time:** client processing time, independent of statistical
  assessment. Analysis timing describes the selected sample/prefix; exported
  bytes and analysed bytes retain their separate counters.

`below target` is an observation, not a transport failure or a randomness
assessment. `warming up` avoids classifying the first few frames. Small terminal
canvases retain their waterfall space and show the received/effective FPS beside
average throughput; larger/redirected views show the timing details. Fullscreen
waterfall keeps its existing Shannon/threshold/status/throughput first line.
The desktop details can be collapsed and are hidden in fullscreen.

## Optional server Prometheus observation

Acquisition and operational monitoring remain separate. To add a bounded
server-side view explicitly, provide the canonical endpoint rather than a base
or acquisition URL:

```sh
entropy-client -mode=pull \
  -url=http://127.0.0.1:8080/v1/data/random \
  -metrics-url=http://127.0.0.1:6061/metrics
```

The option is empty by default and never causes port discovery. When enabled,
the CLI makes one immediate request. Successful observations continue at a
jittered nominal five-second cadence. Consecutive failures use nominal 5, 10,
20 and 30-second backoff delays, with scheduling jitter and a 30-second cap; a
success resets the sequence. Each request has a two-second deadline and a
128 KiB response ceiling. Redirects are disabled. The CLI retains only a
compact summary (`rng_ready`, seed age, reseed failures, generated bytes and
series count); normal system proxy selection applies. Malformed or unreachable
metrics update that status but never stop entropy acquisition. Interactive
views show the current status.
`performance` JSONL and the final summary include it as the optional
`server_metrics` object.

An HTTPS metrics endpoint uses system trust by default. To trust a private CA or
self-signed server certificate for this monitor only, provide its public PEM:

```sh
entropy-client -mode=pull \
  -url=https://random.example.test/v1/data/random \
  -metrics-url=https://metrics.example.test/metrics \
  -metrics-ca-file=/etc/entropy-service/metrics-ca.pem
```

The added certificates supplement an in-process copy of system roots rather
than replacing them, and normal chain and hostname/IP verification remain
mandatory. The flag is rejected for HTTP and has no insecure-verification mode.
It does not change acquisition HTTPS/WSS trust. Preflight output,
`-describe-json` and JSONL settings report only that private metrics trust is
configured; the CA path is omitted. The CA must be a regular file and is loaded
once per monitor session, so restart or reconnect after rotating it.

An unreadable, non-regular, oversized, malformed or key-containing CA file is
a startup configuration error for the standalone CLI. In the desktop GUI the
separate full-series monitor reports a TLS error while entropy acquisition
remains independent.

The metrics URL host and path are retained in those diagnostics. Do not put a
tenant token or other secret in a path prefix; URL credentials, queries and
fragments are rejected.

The client GUI exposes the same exact URL in Options and plots the existing
bounded all-series view, including the separate **Server metrics CA
certificate** field. While it owns a client process, the GUI performs the
full-series polling and suppresses the child's compact duplicate. It uses the
same immediate scrape, jittered healthy cadence, capped failure backoff and TLS
verification policy.

An explicit remote URL is permitted but is not a security grant. The CLI and
GUI metrics pollers reject URL credentials and do not send origin Basic/Bearer
authorization headers or TLS client certificates. Use HTTPS plus a firewall,
VPN or access-controlled route that already admits the client without those
unsupported credentials. A reverse proxy requiring Basic/Bearer authentication
or mutual TLS is not compatible with this poller. No option disables TLS
verification.

JSONL schema version 1 gains additive scalar fields in `sample` and `run_summary`:
`requested_fps`, `effective_target_fps`, `average_received_fps`,
`requested_mib_per_second`, `effective_interval_ms`, `output_ms`,
`total_analysis_ms` and `pacing_status`. Existing `receive_wait_ms` and
`analysis_ms` remain. `run_start.discovery` records availability and the validated
public document. Older reports remain usable in the GUI; new fields are optional.
Preview/history and JSONL record bounds are unchanged.

For progress independent from `-analysis-interval`, opt in with
`-report-performance` alongside `-report`. This adds a `performance` record on
a one-second timer, including aggregate frame/byte counts, received throughput
and timing fields. It does not create an analysed sample or disclose a raw
prefix. Existing report consumers receive no additional record types by default.
The GUI enables this option when its selected CLI advertises support, preserving
compatibility with older companions. Its rate display therefore continues to
update even when statistics are sampled only occasionally.

## Optional adaptive HTTP pull pacing

```sh
entropy-client -mode=pull \
  -url=http://127.0.0.1:8080/v1/data/random \
  -slice=33554432 -refresh=100ms \
  -adaptive -adaptive-max-interval=2s \
  -analysis-bytes=1048576 -duration=30s
```

In the GUI, select **Adaptive HTTP pull pacing** in Options. `-refresh` remains
the fastest allowed cadence. The default adaptive ceiling is five seconds;
`-adaptive-max-interval` must be between `-refresh` and one minute.

A smoothed estimate combines full receive time with consumer processing,
including analysis, output and report writes. A 25% scheduling margin reduces
continuous saturation. When that target exceeds the current interval, backoff
adds **33%** to the interval, or jumps directly to the larger measured target,
subject to the configured ceiling. After **eight consecutive** observations
with sufficient headroom, recovery reduces the interval by **50%**, bounded by
the measured target and requested refresh. For example, a 100 ms interval can
back off to 133 ms; a 400 ms interval can recover to 200 ms when the measured
workload permits it. Hysteresis avoids reacting to every small fluctuation.
Measurements may include overlapping work, so this is
a conservative local pacing policy, not an estimate of server-only capacity.
The receive queue stays bounded; adaptive mode does not create parallel requests.

Only request frequency changes. Payload size, selected analysis prefix/interval,
Shannon threshold, exported bytes, TLS verification, request deadlines, retry
budgets and fail-closed behavior are preserved. Reaching the adaptive ceiling
is visible as `adaptive ceiling`; it does not suppress timeouts or generation
errors. Fixed pacing remains the default and retains its previous ticker policy.
For reproducible fixed-rate comparisons, leave adaptive mode disabled and record
actual achieved throughput.

WebSocket push uses the cadence negotiated at connection startup. Adaptive mode
is rejected with push/stream/websocket: delaying reads would merely move pressure
into socket buffers, while reconnecting repeatedly to change cadence would alter
stream semantics. Push still receives capability validation and performance
reporting. Live server-negotiated cadence changes are a possible later extension.

## Bounded local observation, 18 November 2026

Two four-second Linux x86-64 VM runs requested 32 MiB at 50 ms (20 FPS,
640 MiB/s), direct experimental RDRAND, a 1 MiB analysis prefix and loopback HTTP:

| Pacing | Average received FPS | Received MiB/s | Final effective target |
| --- | ---: | ---: | ---: |
| Fixed | 5.95 | 190.45 | 20 FPS / 50 ms |
| Adaptive | 4.98 | 159.51 | 5.00 FPS / 200.16 ms |

Both completed successfully. Adaptive pacing introduced headroom by requesting
less often, making the effective target reflect the observed workload. These
short, sequential VM observations are not a physical RDRAND qualification,
Windows benchmark, endurance result or universal capacity claim. The
[condensed observations](measurements/client-adaptive-2026-11-18.json) retain the
settings and final rates. Controlled slow-response tests separately check bounds,
recovery, byte/analysis accounting, cancellation and preserved generation errors.

The capture below shows the Linux client during the original measurement.
It predates the [v2.15.0 appearance changes](desktop-gui.md#appearance).

![Linux client using adaptive pacing against an actual CPU backend](images/desktop-gui-client-performance.png)

Native macOS CI also exposed a close-during-fullscreen-animation crash. Shutdown
now lets GTK/AppKit finish entering and leaving fullscreen before destroying the
surface, while joining the owned client as before. Ctrl+C follows the same close
path. Linux and Windows retain their native fullscreen handling.
