# Stability, operations and resource limits

## Reseed outages and upgrades

The server now defaults to `-on-reseed-failure=stop`. A failed refresh or seed
age beyond `-max-reseed-age` denies new generation with 503, interrupts
ongoing binary reads and closes entropy WebSockets with 1013. `/live` and
diagnostics remain available; a successful reseed restores admission. Use
explicit `continue` only when retaining output from old state is acceptable.
This is an upgrade behavior change. See [policy, migration, in-flight data
boundaries and blocked-read limitations](reseed-failure-policy.md).

## Startup reports and logs

Both utilities group their invocation settings, units and startup checks in a
plain-text report. `OK` means an observed check succeeded; `OFF` marks a disabled
feature and `WARN` calls attention to a fallback or limitation. Server startup
and timestamped runtime logs share stderr, with the utility name on log lines;
captured server logs contain no forced ANSI colors. Existing shutdown traffic
and connection summaries are preserved. Interactive client runs also log their
termination reason and reception/analysis totals. `-headless` keeps stdout
available for machine-readable output and skips the interactive report.

Server checks cover registry loading, TLS key-pair loading and certificate
dates, the actual opened seed source (including fallback), complete root seed
reading, DRBG initialization and successful public HTTP/HTTPS, private HTTP and
debug listener binding.
Certificate date checks do not establish trust or hostname validity. Debug bind
failure now fails startup instead of announcing an unavailable listener.
`/live` and `/ready` remain the authoritative running-service probes; the
startup report is a point-in-time observation.

The client retains its separate preflight sample and three-second pause.
Its report shows requested versus fetched bytes, analysis and display limits,
terminal geometry and enabled panels. Endpoint credentials, queries and
fragments are omitted from human and JSONL reports; control characters in
reported paths are escaped. Statistical diagnostics screen the sample and do
not certify its source or unpredictability.

If an enabled public HTTP, HTTPS, private HTTP or debug listener stops accepting connections after
startup because its serving loop returned a terminal error, the service
cancels active work and drains all listeners under the usual five-second
deadline. The error identifies the listener and its bound address. The CLI
exits with an error, allowing the packaged systemd unit's `Restart=on-failure`
to restart it. A Windows Service reports service-specific exit code 1 to the
Service Control Manager. Operator-requested stops follow the normal exit path.

## Prometheus scrape configuration

Use `/metrics` on the private operational listener as the single Prometheus
scrape path for each server process. The default private address is loopback
`127.0.0.1:6061`:

```yaml
scrape_configs:
  - job_name: entropy-service
    metrics_path: /metrics
    scrape_interval: 15s
    static_configs:
      - targets: ["127.0.0.1:6061"]
```

Public HTTP and HTTPS do not expose `/metrics*` in the default split. Setting
`-private-http=` explicitly disables the private listener and restores the
legacy combined route set on both public listeners; in that mode, scrape only
one of them. The canonical endpoint emits each metric family once, with seconds and bytes
as base units. `/metrics-1` and `/metrics-2` retain compatibility values, including
the old `wss_payloads`, whole-MiB generated count, millisecond seed age, root-only
reseed view and disabled buffers. Do not add aliases or their unit-converted
values together. Configuring multiple metrics paths for one process can duplicate
series across scrape jobs; the server cannot deduplicate a Prometheus configuration.
The legacy `wss_payloads` and `wss_payloads_total` names can also collide when a
parser normalizes counter family names. These compatibility aliases are absent
from `/metrics`; use that endpoint for Prometheus.

`rng_bytes_generated_total` includes internal DRBG seed derivation, whereas
`wss_payloads_total` counts completed outbound WS/WSS application messages,
including LAB events. They measure different work. `http_requests_total` includes
requests on public and private HTTP listeners—health checks, metrics scrapes,
upgrades and static files—but excludes the debug listener. Admission gauges describe reserved estimates and slots; their HELP
text distinguishes them from RSS and physical entropy.

For loaded-certificate metrics, tested alert rules and an external HTTPS
readiness probe, see [operational monitoring](monitoring.md).

## Resource limits

The generated-sample ceiling is **32 MiB**, shared by binary HTTP/WebSocket handlers and the client. Uploads have a separate fixed 32 MiB ceiling. Encoding can make the transmitted message larger than the underlying sample.

| Resource | Default policy |
| --- | --- |
| Incoming WebSocket application message | Rejected on the first data frame; a 1 KiB read ceiling remains as defense in depth. Control frames and endpoint-specific preambles are handled separately. |
| HTTP request headers | Fixed 64 KiB maximum per connection on public, private and debug listeners. |
| Accepted public TCP | At most 512 connections shared by HTTP and HTTPS, including TLS handshakes, incomplete headers, keep-alive and hijacked WebSockets. |
| Accepted private TCP | At most 64 connections on the operational listener. Its capacity is independent of public traffic. |
| Accepted debug TCP | At most 8 connections when pprof is enabled. Its capacity is independent of public/private traffic. |
| Entropy WebSockets | At most 128 admitted connections and 1024 MiB estimated working memory, shared across HTTP/HTTPS. Reservations last until disconnect. |
| HTTP generation and file analysis | At most 128 admitted requests and 512 MiB estimated working memory, shared across HTTP/HTTPS. Probes and static files are excluded. |
| RGB/bit-count images | Square size 64–1024, default 1024; gallery previews use 128. Reservation: 64 KiB request overhead + 1 MiB PNG scratch + 16 bytes per pixel, before allocation. |
| Sound synthesis | An additional two simultaneous synthesis/download slots. |
| CLI receive queue | One queued WS message; other in-flight reader/consumer buffers can also exist. |
| Network lifecycle | Context-driven cancellation, WS write deadlines and a shared five-second server shutdown deadline. |

Budgets estimate working memory at admission. For N-byte WS samples the reservation is `N + 64 KiB` for raw, compact, preview and hash formats, and `N + 128 KiB` for JSON. Releases before v2.11.0 reserved `16N + 64 KiB` for JSON. A JSON stream holds its sample plus two fixed buffers (48 KiB together) for the life of the connection; the text, 3.33 times the sample, is written through them and never buffered whole, and no frame allocates in proportion to its sample. With the default 1 GiB budget and full 32 MiB samples, that admits at most 31 connections in any format, before other reservations. TLS, kernel buffers, garbage collection and retained allocations require additional headroom.

JSON costs the same memory as the binary formats but not the same CPU or bandwidth: each sample is hashed, then sent twice, as hex and as Base64. In author-reported runs on a 4-vCPU virtual machine, 31 full-size JSON streams at the default 5-second interval peaked at 1022 MiB resident memory for 996 MiB reserved, the same as 31 compact streams (1021 MiB), while using 0.70 CPU cores and 606 MiB/s of loopback egress against 0.28 cores and 182 MiB/s for compact. Clients that do not need text should request `format=compact`, `preview` or `hash`. Lower `-max-bytes` or `-ws-max-connections` to limit what JSON clients can ask of the CPU and the network. [JSON consumer measurement](benchmarks.md#json-websocket-consumers)

Raising `-ws-memory-mib` lets more simultaneous streams share the process;
`-ws-max-connections` caps their number whatever their size. Neither change
makes a single stream faster. If more clients run together,
CPU contention, transient memory use, GC work, tail latency and outbound
traffic can increase. Use a representative mixed workload, including slow
consumers, before changing either setting. [Mixed-load audit](benchmarks.md#mixed-http-and-websocket-audit)

Invalid sample parameters return 400. A request whose reservation exceeds the entire memory budget returns 413; temporary connection/request or aggregate-memory exhaustion returns 503 with `Retry-After: 1`. Successful WebSocket admission is still followed by the usual Upgrade validation.

The TCP ceilings act before HTTP parsing or TLS handshakes. When a boundary is
full, an accepted socket is closed and the accept loop waits for capacity; no
HTTP 503 can be sent because no request exists yet. The
`tcp_connections_{active,limit,peak}` gauges and
`tcp_connections_rejected_total` counter use values from the fixed `boundary`
label set `public`, `private` and `debug`; a disabled boundary has no series.
Rejections exclude SYN/listen-backlog drops made by the operating system. These
limits bound process resources; they provide no per-client fairness,
authentication or rate limiting.

HTTP responses with status **400 or higher** are logged to stderr with method, path, status, duration and remote address. Query strings and request bodies are omitted. After a successful WS upgrade, later stream errors are connection events rather than new HTTP response statuses. Under systemd, console logs are available through `journalctl`.

## Shutdown executive summary

On SIGINT or SIGTERM, the server stops all enabled public, private and debug
listeners and joins HTTP and
hijacked WebSocket handlers under the shared five-second deadline. It then logs
three process-lifetime summary lines before `shutdown complete`, for example:

```text
shutdown summary uptime=1m0s drain=complete served_MB=5.000 HTTP_body_MB=2.000 WS_payload_MB=3.000
shutdown connections TCP_accepted=4 HTTP_requests=7 WS_sessions=2 WS_messages=8 (HTTP requests include upgrades)
shutdown DRBG_generated_MB=9.000 (includes internal seed work; served bytes exclude transport framing and are not peer acknowledgements)
```

- **MB** is decimal (1,000,000 bytes). `served_MB` adds HTTP response-body
  writes and successfully completed WS application payloads. HTTP includes
  public static files, health/metrics, errors and generated outputs, excluding
  HEAD bodies. WS includes binary, compact, JSON/hash and word payloads, with
  their encoding/digest overhead; it excludes failed/incomplete messages.
- **TCP_accepted** counts admitted HTTP/HTTPS connections on the public and
  private listeners, including failed TLS/HTTP sessions and sockets later
  upgraded to WS; it excludes pprof debug traffic. It counts a
  keep-alive socket once; **HTTP_requests** counts its requests individually,
  including WS handshake attempts. **WS_sessions** counts successful upgrades;
  **WS_messages** counts successfully written application messages.
- Body/payload counters exclude HTTP headers, WS framing/control traffic,
  TLS/TCP overhead and debug-server traffic. Writes reflect server-side
  acceptance, not proof that a peer consumed the data.
- **DRBG_generated_MB** is separate: generation includes internal seed
  derivation and data whose response/message might not finish. It is not a
  served-byte measure.

If a server fails to drain within the deadline, the log uses
`drain=incomplete_snapshot`; remaining handlers might update counters after the
snapshot. SIGKILL, process crashes and fatal startup exits cannot produce a
normal shutdown summary. Counters reset when the process starts.

## Recent improvements: October–November 2026

| Area | Implemented change and practical effect |
| --- | --- |
| Seeding | Full startup/reseed reads, explicit errors and a single context-controlled reseed loop; readiness now reports stale or failed seeding. |
| CPU and concurrency | Removed the disconnected producer and busy-spinning WS branches; optional AES backend and private bulk generators reduce shared-lock contention. |
| Validation and budgets | Validated byte counts/cookies, a common 32 MiB sample ceiling, inbound WS limits and aggregate HTTP/WS admission budgets. |
| Lifecycle and diagnostics | Joined WS cleanup, client cancellation, synchronised client rate metrics and separate HTTP/WS cycle timing. |
| Transmission and UI | The byte viewer receives a bounded prefix and full-sample digest. Compact and hash-only formats serve clients with different bandwidth needs. |
| Features and operations | Harmonic WAV output, streaming file analysis, embedded web assets and failed-request logging; word sampling loads the dictionary once instead of shuffling it per request. |

These are implementation improvements, not a claim of a measured percentage gain for every workload. The results below separate protocol size, encoding CPU cost and historical network throughput.

[Back to README](../README.md) · [Technical reference index](README.md)
