# Operational alerts and HTTPS probing

Scrape **one `/metrics` endpoint per server process**. By default, metrics are
served only by the private loopback HTTP listener at
`http://127.0.0.1:6061/metrics`; the public HTTP and HTTPS listeners return 404
for that path. Setting `-private-http=` restores the legacy combined routing
mode, where metrics are available on both public listeners, but scraping both
still duplicates the process's series. The numbered compatibility endpoints
are not used by these rules.

Two human-facing views consume the same canonical endpoint without replacing a
Prometheus server. Opening `/api-status.html` on any origin where canonical
`/metrics` is available plots every labeled series with a bounded
60-observation browser history. Under the default split this is the private
origin; combined `-private-http=` mode also makes the public origins eligible.
The desktop server GUI does the same when its selected health URL is a numeric
loopback origin. It scrapes immediately, then uses a jittered nominal
five-second healthy cadence; consecutive errors use nominal 5/10/20/30-second
backoff delays with jitter and a 30-second cap. Neither view scrapes the numbered
compatibility aliases, persists history, evaluates alert rules or performs
aggregation. Continue using Prometheus for durable storage, queries and
alerting.

On an origin where `/metrics` returns 404, the browser retains the existing
`/ready`-derived summary and reports that full metrics require a same-origin
endpoint; after that first 404 automatic cycles do not repeatedly probe
`/metrics`. The manual **Refresh now** control retries it once, allowing a
listener configuration change to recover the full view without reloading. A
repeated 404 leaves automatic metrics polling suppressed. Remote desktop health
monitoring likewise remains on `/live` and `/ready` and does not probe a
different metrics origin. This is a presentation and routing distinction, not
authentication or a claim that public readiness metadata is confidential.

`entropy-client` and its client GUI can instead poll an exact operator-selected
canonical endpoint. For HTTPS with a private CA, `-metrics-ca-file` adds a
public CA certificate or self-signed public certificate while retaining system
roots and normal hostname/IP verification. These pollers reject URL credentials
and provide no origin Basic/Bearer authorization headers or TLS client-certificate
authentication. Remote monitoring therefore needs HTTPS plus a firewall, VPN
or access-controlled route that admits the client without those credentials;
there is no insecure TLS bypass. See
[optional server Prometheus observation](client-capabilities-performance.md#optional-server-prometheus-observation).

The canonical endpoint adds two gauge families:

| Metric | Meaning |
| --- | --- |
| `rng_https_enabled` | 1 when the server loaded an identity for its HTTPS listener, otherwise 0. It is not an external connectivity check. |
| `rng_tls_certificate_not_after_timestamp_seconds` | Expiry Unix timestamp of the identity loaded at startup. Omitted when HTTPS is disabled. |

It also exports fixed-cardinality TCP connection-budget series:

| Metric | Meaning |
| --- | --- |
| `tcp_connections_active` | Connections currently admitted on that listener boundary. |
| `tcp_connections_limit` | Configured ceiling for the boundary. Public HTTP and raw pre-TLS HTTPS share one budget. |
| `tcp_connections_peak` | Highest simultaneous admitted count since startup. |
| `tcp_connections_rejected_total` | Connections accepted by the kernel and immediately closed because the boundary budget was full. |

Each sample has exactly one `boundary` label from the fixed set `public`,
`private` or `debug`; only enabled listener boundaries are exported. The
default ceilings are 512 public connections, 64 private connections and 8
debug connections. They are total connection limits, not per-client quotas.
They do not count sockets still waiting in the kernel accept backlog.

The timestamp does not read replacement files on disk. The server must restart
with the replacement pair before the metric changes. No private key, subject,
hostname or file path is exported as a label. Certificate expiry is separate
from seed readiness; an HTTP `/ready` success does not verify HTTPS or trust.

## Example configuration

[The monitoring examples](../resources/monitoring/) include:

- `prometheus.yml`: one canonical service scrape and a separate external probe.
- `entropy-alerts.yml`: alert rules, with tested failure and recovery cases.
- `blackbox.yml`: an HTTP probe requiring a verified TLS 1.3 connection and a
  200 response from `/ready`, without following redirects.

Adapt the example targets to the actual service and retain the job names
`entropy-service` and `entropy-service-https`, or update the rules accordingly.
The sample service scrape uses the private loopback listener on port 6061. Use
a hostname/IP present in the server certificate's SANs for the separate public
HTTPS probe. The sample probe uses IPv4 localhost because the packaged public
listener binds 127.0.0.1; adapt protocol selection for an IPv6 deployment.

Install Prometheus and the official Prometheus Blackbox Exporter using your
normal deployment tooling. Keep their listeners private. Copy only the trusted
**public** certificate/CA chain to
`/etc/blackbox_exporter/entropy-service-ca.pem`, readable by the exporter, and
point the exporter at `blackbox.yml`. For example:

```sh
blackbox_exporter --config.file=resources/monitoring/blackbox.yml \
  --web.listen-address=127.0.0.1:9115
prometheus --config.file=resources/monitoring/prometheus.yml \
  --web.listen-address=127.0.0.1:9090
```

The repository does not install/start these services or alter your firewall.
For CA-managed deployments use the appropriate public trust chain. Never copy
a private key to the exporter or disable certificate verification. Stage trust
for renewal according to the [renewal procedure](tls-certificates.md#renew-a-self-signed-identity-managed-by-systemd).

The exporter performs a separate HTTPS connection, so it detects unavailable
listeners, certificate trust/hostname/expiry failures and degraded seed
readiness. Place it where the relevant clients connect: a localhost probe
does not test remote DNS, firewall rules or a public reverse proxy. Restrict
access to its `/probe` API because callers can select destinations.

## Alert behavior

| Alert | Trigger |
| --- | --- |
| `EntropyServiceDown` | Service scrape fails for 2 minutes. |
| `EntropySeedNotReady` | Seed readiness stays false for 1 minute. |
| `EntropyReseedFailures` | A failure counter increases within 10 minutes, even if readiness subsequently recovers. |
| `EntropyTLSCertificateExpiring` | Loaded certificate has 6–24 hours left for 5 minutes. |
| `EntropyTLSCertificateUrgent` | Loaded certificate has less than 6 hours left, or has expired, for 1 minute. |
| `EntropyAdmissionRejections` | HTTP/WS admission rejections, repeated TCP connection-budget rejections, or a TCP boundary held at its limit persist for 5 minutes. |
| `EntropyHTTPSProbeFailed` | External HTTPS readiness probe fails for 1 minute. |
| `EntropyHTTPSProbeUnavailable` | The exporter scrape fails for 2 minutes. |

Warning and urgent certificate ranges do not overlap. HTTP-only operation has
no expiry family and does not produce a certificate alert. Remove the HTTPS
probe scrape when HTTPS is deliberately disabled; otherwise its failure is
expected. Counter resets do not count as new failures. Thresholds and delays
are starting examples, not a universal service-level objective.

**Configure Alertmanager and a notification receiver explicitly.** Evaluating
these rules alone does not deliver notifications. Check the Prometheus Alerts
page, route a controlled test alert through your chosen receiver, and verify
delivery. If Prometheus itself loses a target definition or stops, its own
availability/configuration also needs monitoring. These examples cannot detect
an instance that has been removed from the scrape configuration entirely.

## Validation

```sh
bash scripts/test-monitoring.sh
```

The script uses an installed `promtool` (or `PROMTOOL=/path/to/promtool`). When
absent, it downloads pinned Prometheus 3.5.5 LTS tooling for Linux amd64, verifies
the official SHA-256 checksum and extracts only `promtool` into a temporary
directory. It validates rule/config syntax and evaluates synthetic Prometheus
series for healthy service, expiry bands/disabled HTTPS, failures, recovery,
probe outages, HTTP/WS and TCP connection pressure, and counter resets.
Build/release CI runs the same checks. Runtime exporter reachability/trust and
notification delivery must also be verified in the deployment environment.

## Diagnose a seed source failure

Check the local service log when startup fails to open or read the source, or
when `/ready` reports a reseed failure. On systemd, run
`journalctl -u entropy-server -b`. The failure message identifies the operation,
the requested and active source, whether a fallback is active, and the underlying
error. A seed read includes the requested byte count. An open failure reports
`active="(none)"`. The private seed bytes are never included in these messages.

On Linux, an error reading the kernel RNG can also include
`kernel_entropy_avail_bits` and `kernel_poolsize_bits`. These values come from
`/proc/sys/kernel/random/entropy_avail` (the kernel's entropy estimate) and
`poolsize` (the pool capacity). Both are expressed in **bits**. The estimate
does not count bytes remaining for `/dev/urandom` or measure its throughput.
The server identifies an open kernel RNG by its device number, including
symlinks to `/dev/random` or `/dev/urandom`, or by its active Linux
`getrandom` fallback. Other sources and operating systems omit these fields.

The server reads these counters only on failure, at most once per minute.
Unavailable or nonnumeric counters are omitted. If neither value can be read,
`kernel_pool_stats=unavailable` accompanies the original error. The additional
diagnostics stay in the operator log. Readiness continues to report seed
freshness and the original failure cause.
