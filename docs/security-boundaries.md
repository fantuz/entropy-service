# Entropy Service — Security Boundaries and Threat Model

> This internal threat model began on 2026-11-04. The [November maintenance
> report](maintenance-review-2026-11-13.md) records earlier corrections.
> Generator, source and listener boundaries reflect
> [v2.14.0](https://github.com/fantuz/entropy-service/commit/537a3f471fcbff3ff3571c195b1164bf50b8e0e2).
> The [architecture review](architecture-review.md) explains the evidence
> and remaining limits on assurance.

## 1. Purpose and security claims

Entropy Service is a **self-hosted random-data generation and distribution
system**. It obtains startup/reseed bytes from a configured source, optionally
mixes CPU randomness, and expands seed material using a project-specific
SHA-512/ChaCha20 or SHA-512/AES-256-CTR construction. Its HTTP and WebSocket
interfaces distribute generated data. Browser graphs are diagnostic views.

The software stream model below applies to AES-CTR and ChaCha20.
[Experimental direct RDRAND](experimental-rdrand.md) draws CPU output
without deriving child keys. It still requires successful startup input
and applies the source freshness policy, but those bytes do not condition
CPU output. An exhausted CPU retry budget stops generation across all
connections until restart, even under `continue`.

**Supported implementation properties, subject to the assumptions below:**

- A full startup seed read is required before the serving root is created.
- Every HTTP generation request and entropy WebSocket connection uses a
  private stream. Each child checks the root's freshness decision before
  each chunk. Long-lived readers refresh on a change of root reseed epoch
  or before exceeding the per-key output budget.
- A mutex protects each active generator's stream state; the parent synchronizes
  seed derivation and root reseeding.
- Output-size ceilings, HTTP/WebSocket admission budgets and total TCP
  connection ceilings bound **admitted work**, not total RSS, bandwidth,
  clients per identity, or overall DoS exposure.
- Reseed age, last failure, counters, and admission pressure are observable.
- Serving-root generation defaults to fail closed on failed/stale reseeds,
  including private children. Explicit `continue` permits existing-state output;
  delivered or already buffered data cannot be recalled.

**Not claimed:** independently reviewed cryptographic security; SP 800-90A
CTR_DRBG conformance; SP 800-90B entropy-source validation; FIPS 140
certification; information-theoretic independence; guaranteed fresh entropy per
output byte; immediate revocation of buffered output after source loss; authentication,
tenant isolation, secure key storage, or immunity from denial of service.

The design's use of established primitives is promising, but **the composed
generator and reseed scheme have not received a formal security proof or
external cryptographic review**. For workloads requiring certified randomness,
use a validated solution rather than interpreting this document as assurance.

## 2. System assets and principals

| Asset / principal | Security interest | Relevant trust assumption |
| --- | --- | --- |
| Hardware entropy device and its kernel driver | Seed quality, availability, integrity | Device, firmware, driver and host are trusted and assessed separately. |
| OS CSPRNG (Linux `/dev/urandom`/nonblocking `getrandom`, Windows and macOS `crypto/rand`) | Startup/reseed confidentiality and strength | Host kernel and operating system are uncompromised. |
| CPU RDSEED/RDRAND mixing | Supplemental seed material | CPU instructions are optional, not the sole trusted source. |
| Root DRBG key, nonce and cipher position | Unpredictability of later derivations | Process memory and OS isolation are trusted. |
| Request/connection child generators | Computational stream separation | Derived seeds and internal state remain private. |
| HTTP/WS payloads | Confidentiality/integrity **if the consumer needs them** | Transport and client endpoints must be trusted. |
| Uploaded files and statistical results | Confidentiality, bounded parsing, availability | Uploading to a remote instance reveals file bytes to that operator. |
| API, metrics, health pages, LAB routes, logs, debug tooling | Availability and operational metadata | Private routing and Host checks reduce default exposure but are not authentication; operator access controls remain required. |
| TLS certificate, private key and configuration | Channel authenticity and secrecy | Operator provisions unique, secret private keys. |
| Server host, root user, administrators, CI/release process | Global control over all previous assets | Fully trusted administration and software supply chain. |

**Adversary classes considered:** a remote unauthenticated network user;
a malicious or buggy consumer; a passive network observer; a compromised or
faulty seed-source device/driver; a resource-exhaustion attacker; and someone
who can view externally exposed metrics, logs or debug endpoints.

An administrator with arbitrary host/kernel privileges can usually read
process memory, replace the entropy device or the executable, and bypass
application restrictions. **Host compromise is outside the application's
defensible trust boundary.**

## 3. Data flow and trust boundaries

```mermaid
flowchart TD
    HW["Hardware entropy / driver"] --> SRC["Configured source reader"]
    OS["OS CSPRNG"] -. "startup fallback / explicit source" .-> SRC
    CPU["Optional RDSEED / RDRAND"] -. "XOR supplement" .-> SRC
    SRC -->|startup seed / periodic reseed| ROOT["Serving software DRBG"]
    ROOT -->|64-byte seed| HTTPCH["Private child per HTTP request"]
    ROOT -->|64-byte seed / refresh| WSCH["Private child per WebSocket"]
    ROOT -.-> GATE["Published freshness decision"]
    GATE -.-> HTTPCH
    GATE -.-> WSCH
    HTTPCH --> HTTP["Bytes, test, images, QR, words and sound"]
    WSCH --> WS["WebSocket frame"]
    HTTP --> PUB["Public HTTP / HTTPS"]
    HTTP --> PRIV["Private HTTP public-route fallback"]
    WS --> PUB
    WS --> PRIV
    PUB --> NET["Network boundary / clients"]
    PRIV --> NET
    NET --> PROXY["Operator TLS, access control, network policy"]
    NET --> BROWSER["Browser diagnostics / client"]
    NET --> UPLOAD["/files: incoming untrusted payload"]
    ROOT --> HEALTH["Liveness and readiness state"]
    HEALTH --> PUB
    HEALTH --> PRIV
    ROOT --> METRICS["Prometheus metrics"]
    METRICS --> PRIV
    LAB["Enabled registered LAB adapters"] --> PRIV
```

The arrows show **data flow**, not authentication or automatic protection.
In the current deployment, the client reaches the server listener directly
unless the operator installs an external proxy. Public HTTP and HTTPS expose
the **same public routes**; enabling HTTPS does not disable public HTTP. A
separate private HTTP listener defaults to `127.0.0.1:6061` and is a superset:
it serves the public routes plus metrics and enabled `/lab/*` routes. Setting
`-private-http=` restores the legacy combined mode. This split and the common
trusted-Host check reduce accidental exposure but do not authenticate clients.

| Boundary | Crossing and current guard | Residual exposure |
| --- | --- | --- |
| **B1 — Source to process** | Selected OS/device/USB reader supplies complete startup/reseed reads under a shared deadline; supported reads are cancelled and joined. | Native calls require a conforming OS/driver; source min-entropy is not measured. |
| **B2 — Source mixing** | Optional RDSEED/RDRAND bytes are XORed after the configured source read. | No additive certified entropy claim; CPU-mixing failure logs once and continues with source-only bytes. |
| **B3 — Source to root** | SHA-512 derives initial key/nonce; reseed hashes old key plus new seed while locking root state. | Custom construction, unknown input min-entropy, no proven compromise-recovery guarantee. |
| **B4 — Root to child** | A distinct 64-byte root output seeds each private HTTP or WebSocket stream. Children check the shared freshness decision before each chunk. | Clients depend on the same parent and host. Child derivation adds no independent source entropy. |
| **B5 — Generator to network** | Bounded HTTP/WS handlers, exact trusted-Host policy, total listener budgets and optional TLS 1.3. | No app authentication, authorization, identity-level quota, or automatic HTTP-to-HTTPS redirect. |
| **B6 — Browser to WebSocket** | Gorilla's default host-based browser Origin policy. | An absent Origin is allowed; Origin is not client authentication. |
| **B7 — Upload into server** | POST + octet-stream + 32 MiB body cap; bounded analysis and digest computation. | Untrusted data consumes CPU/bandwidth; uploads are disclosed to the server operator. |
| **B8 — Monitoring, LAB and debugging** | Metrics and enabled LAB routes default to private loopback HTTP; LAB is disabled by default; pprof has a separate small loopback boundary if enabled. | Loopback/private routing is not user authentication; local users, tunnels and proxies can expose sensitive operations or metadata. |
| **B9 — Packaging/deployment** | Packaged unit defaults to a restricted unprivileged identity, loopback public/private HTTP listeners, disabled LAB and explicit service activation; release CI runs Go/race/lint/snapshot checks. | Upgrading an already-enabled service preserves its running process until restart; operator must authorize QRNG permissions, certificate/access policy and wider exposure. |
| **B10 — macOS release signing** | From v2.15.1, [stable macOS releases](ci.md#parallel-validation-and-archive-provenance) require Developer ID signing, Apple acceptance for each CPU and stapled tickets for both Finder apps per CPU. | Protect the signing environment and [verify the final downloads](macos.md#verify-a-macos-release). After v2.17.0 the apps contain only their two signed executables and the notices and start no interpreter; through v2.17.0 the separately installed Homebrew GTK runtime is outside the signed app bundles. |

## 4. Entropy-source behavior: exact failure policy

### 4.1 Startup

On Linux the standalone path defaults to `/dev/qrandom0` (the packaged unit
selects `/dev/urandom`). The character-device path opens with `O_NONBLOCK` and
checks deadline support, with the documented initialized-urandom exception.
Windows defaults to `windows-csprng` and macOS to `macos-csprng`. Linux
and Windows support explicit USB selectors through native protocol adapters.
All paths require a complete 64-byte startup read. A single `-source-timeout`
budget (default 3s, range 1ms–5m) covers each complete startup or reseed read,
including short reads and optional CPU mixing. A synchronous OS call can
outlast the deadline. The server discards late data when the call returns.
See the [source I/O boundary](source-io.md).

The following fallback table describes **Linux character-device selection**.
Linux `/dev/chaoskey*`, explicit `quantis-usb:N`, `chaoskey-usb:N` and
Windows `quantis-pci:N` never substitute an OS source.
See [hardware examples](hardware-examples.md).

| Condition | With `-require-device=false` (default) | With `-require-device=true` |
| --- | --- | --- |
| Configured path missing / not a char device | Resolve to `/dev/urandom`; startup may proceed. | Startup fails. |
| Device open/validation/deadline support fails | Try `/dev/urandom`, then nonblocking Linux `getrandom`. | Startup fails. |
| Complete initial seed cannot be read | Startup fails; no root output is served. | Startup fails. |
| Path supplied as empty string | Fallback to the OS CSPRNG may be used. | Configuration is rejected: strict mode requires a nonempty device path. |
| Source returns 64 bytes, but predictable or defective | Seed is accepted. | Seed is accepted. |

`/dev/urandom` and Linux `getrandom` are **cryptographic OS sources**,
not intentionally weak generators. Any legacy fallback description using the word "weak" is misleading. The resolved path in metadata is not
cryptographic proof of physical-source quality or provenance. Fallback may select an OS CSPRNG, but source metadata reports the actual
opened reader rather than just the originally requested device.

**`-require-device` protects only startup selection/opening, not an
uninterrupted hardware supply throughout the process lifetime.**

### 4.2 Source fails *after* startup

The active reseed loop reads the **existing open reader** every configured
interval (default 15 seconds; default read 256 bytes). It does not automatically
open `/dev/urandom`, replace the source, or switch the root to a new device.

1. A read that returns an error or too few bytes increments failure metadata.
   The root key and reseed timestamp remain unchanged.
2. `/ready` becomes HTTP 503 while there is an unresolved reseed error, or
   once the elapsed age exceeds `-max-reseed-age`; `/live` stays HTTP 200.
3. By default, `-on-reseed-failure=stop` also refuses serving-root and child
   generation. New requests/upgrades receive 503; active binary transfers
   stop at a subsequent read, and entropy WebSockets close with code 1013.
   Explicit `continue` permits existing-state output with degraded readiness.
4. A later successful reseed clears the last error and advances the root's
   reseed epoch. Long-lived child readers check that epoch before subsequent
   reads and refresh their streams. In-flight reads complete within their
   current generator state.
5. Each complete startup/reseed read has a configurable deadline, and
   cancellation interrupts supported pollable source reads. The reseed worker
   is joined before root cleanup. Unsupported devices are rejected; a broken
   driver that ignores `O_NONBLOCK` remains an OS/driver boundary, requiring
   hardware verification. See [source I/O](source-io.md).
6. Each stream has a configured operational per-key output ceiling
   (`1 << 38` bytes, or 256 GiB). If sufficient state refresh cannot
   occur, generation may eventually fail rather than reuse the same key.

A failure to reseed is **not equivalent** to immediately predictable output.
Conversely, continued output is **not** a guarantee of current physical
entropy or post-compromise recovery. The server now enforces the freshness
contract by default, including private children and already-open streams.
Operators can explicitly select the former availability-first behavior with
`continue`. Already admitted reads and buffered/delivered data cannot be
recalled. See [policy rationale, exact boundaries and migration](reseed-failure-policy.md).

### 4.3 What the hardware source is *not* validated for

Startup/device checks validate source identity/read contracts and complete reads;
the Quantis adapters also check the available module status. These checks do not
measure **min-entropy**, establish physical provenance, detect every hardware
failure, test repetition/stuck-bit faults, or defeat a hostile driver. ChaosKey
does not expose a documented per-read health query. The dashboard's Shannon entropy, histograms, and
Dieharder/`rngtest` workflows operate on **DRBG output** and are not SP
800-90B source health tests.

A device that returns deterministic zero bytes could be accepted and produce
predictable cryptographic state. Before claiming suitability for
security-critical keys, the source/driver, continuous health testing, entropy
crediting, conditioning, and startup failure handling need their own review.
See [NIST SP 800-90B](https://csrc.nist.gov/pubs/sp/800/90/b/final).

## 5. Cryptographic construction and client isolation

Implementation in
[`internal/drbg/`](../cmd/entropy-server/internal/drbg/)
and [`entropy-server.go`](../cmd/entropy-server/entropy-server.go):

- Initial root: `SHA-512(startup_seed)` supplies a 256-bit cipher key and
  a 16-byte nonce/counter initialization value. ChaCha20 uses the first 12
  nonce bytes; AES-256-CTR uses the full 16 bytes.
- Root reseed: `SHA-512(old_key || fresh_seed)` derives replacement key and
  nonce and resets the root output byte count. This is **not** the state
  transition of NIST CTR_DRBG.
- HTTP `/v1/data/random` derives its private stream from 64 bytes of root
  output after validation and admission. The child serves one bounded response.
- `/v1/data/test`, image, heatmap, QR, word and sound handlers obtain a
  [private request reader](../cmd/entropy-server/request_generator.go).
  It derives the child on first use. Generation `HEAD` requests consume zero
  generator bytes. The [HTTP tests](../cmd/entropy-server/http_private_test.go)
  check generated output against the expected private stream.
- Each entropy WebSocket reuses its own [lazy reader](../cmd/entropy-server/internal/drbg/connection.go)
  across frames and releases it on disconnect. Before each read the lazy
  reader refreshes an existing child if its parent epoch changed or the
  next read would exceed the remaining key budget.

Each child checks the published root decision before generating up to 64 KiB.
An epoch comparison happens at reader boundaries, so an allowed read can
finish on its current child key across a successful root reseed. See the
[byte-level construction](drbg-construction.md). Independent LAB adapters
read operator-selected sources outside this generator hierarchy.

**Can client A infer client B's private stream?** There is no exposed API to
read another child's key, and normal child streams use independently derived
root outputs. Under the assumed security of the stream ciphers, secret root
state and sufficient seed unpredictability, one client's samples should not
make another child's stream practically predictable. **This remains a
conditional engineering assessment, not a proof of multi-tenant isolation**.
The same host and root state are shared, and client A can still cause
resource contention for client B.

**State compromise:** arbitrary read access to process memory defeats
confidentiality of active root/child state. Fresh *trusted and unpredictable*
post-compromise seed input may help recovery after reseeding, but this
project-specific transition has not been formally analyzed for that property.
Neither old output confidentiality nor post-compromise security is guaranteed.

**Lifecycle hardening (post-review implementation):** Startup and periodic
reseed input buffers are explicitly cleared after use. Per-request and
WebSocket child seeds are cleared immediately after derivation; child
generators now close by clearing their owned key and nonce fields,
dropping cipher references, and rejecting further reads/reseeds.
SHA-512 intermediate digest buffers are cleared when constructors/reseeds
return, and reseeding no longer builds a concatenated old-key-plus-seed
heap buffer. The root generator also closes on normal server return.
These measures reduce the **duration of accessible application-owned
copies**, but do not claim complete zeroization of Go heap, hash/cipher
internals, runtime copies, swapped memory, crash dumps or dead process
pages. `Close` does not replace operating-system process isolation.

**Memory lifecycle:** key, nonce, derived seed, hash and cipher-state copies
may live in Go-managed memory. The packaged service now sets `LimitCORE=0`,
which restricts conventional core dumps but does not systematically erase
Go heap/runtime copies, lock cryptographic pages out of swap or control all
privileged crash collection. The compiler/garbage
collector may copy objects, so clearing one buffer is not a comprehensive
zeroization guarantee. Treat process memory, crash dumps and backup snapshots
as sensitive.

## 6. Network, API and privacy boundaries

### Public-facing distribution

- There is **no built-in credential or identity check** for randomness
  endpoints, uploads, health, Prometheus metrics or enabled LAB routes. The
  private listener and Host allowlists are exposure controls, not credentials.
- The standalone program starts public HTTP at `:8080`, may start public HTTPS
  on `:8443` concurrently, and starts private HTTP at `127.0.0.1:6061`. Public
  listeners serve generation/UI and health; the private listener adds metrics
  and enabled LAB routes. It does not force HTTP clients to switch to HTTPS.
- `-trusted-hosts` is enforced before routing on every listener. Literal IP
  addresses and `localhost` are trusted by default; deployment DNS aliases
  must be listed exactly. This helps resist Host/DNS-rebinding abuse but is not
  client authentication.
- HTTPS is TLS 1.3 with server certificates but **no client certificate
  authentication**. Current code bundles no certificate/private key, rejects
  the retired public key and supports explicit per-installation provisioning.
  Operators who deployed the historical shared identity must rotate it; see
  [TLS certificates](tls-certificates.md).
- Gorilla's default browser Origin check protects against a subset of
  cross-origin browser upgrades, not unauthenticated non-browser clients
  which can omit `Origin`.
- A remote random-data consumer trusts the transport, DNS, TLS identity,
  proxy, and remote operator. Without authenticated encryption and
  endpoint trust, a network attacker can substitute, record or modify
  bytes. SHA-256 bundled in some WS frames is a checksum, **not a MAC or
  signature**.
- Randomness may be embedded in private-key generation by downstream
  callers. Such consumers need an explicit trust and assurance decision
  about using a remote generator.

### Why metrics use a separate private listener

The service has no credential check, so the listener a route is bound to is
the only built-in control over who can reach it. Metrics name the source,
reseed timing, failure details, connection counts and certificate expiry.
Serving them on `127.0.0.1:6061` keeps that detail off the address that
clients use, even when public HTTP listens on every interface.

- The private listener also serves every public route. The status page reads
  `/metrics` from its own origin and Source Lab reads `/lab/*` from its own
  origin, so `http://127.0.0.1:6061/api-status.html` shows the full dashboard
  while the same page on the public address shows health only.
- Loopback is not a credential. Any local user or process can read it, and a
  tunnel or proxy that forwards the port publishes it. To scrape from another
  host, bind the private listener to a management address and restrict it with
  a firewall or an authenticating proxy; startup warns about a non-loopback
  private bind.
- `-private-http=` (empty) merges the operational routes into the public
  listeners. Use it only when those listeners are themselves loopback-only,
  as the native macOS monitor does.

### Browser page policy

Every response on the public, private and debug listeners carries
`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: no-referrer` and a Content-Security-Policy with
`default-src 'self'`, `script-src 'self'`, `style-src 'self'`,
`worker-src 'self'`, `object-src 'none'`, `base-uri 'none'`,
`form-action 'none'` and `frame-ancestors 'none'`. Pages therefore run only
bundled scripts and styles and cannot be framed by another site. Images and
media may also come from `data:` and `blob:` URLs created by the page itself.

Only `connect-src` differs between pages:

| Page | Connections |
| --- | --- |
| `/api-randomness.html` | None. Samples stay in the browser. |
| `/api-certificates.html` | This origin only. |
| `/api-sources.html`, `/api-socket.html` | Any HTTP or WebSocket origin, because the operator types the endpoint to read. |
| Every other page and script | This origin, plus `ws://` and `wss://` on the request's own host and port. |

The host is copied into the policy only after the trusted-Host check and only
when it is a plain host and optional port. Responses sent before that check,
such as the 421 for an untrusted Host, never contain it. Probes, metrics and
static files accept GET and HEAD only, and a directory without an index page
answers 404 instead of a listing.

The policy limits what a page can load and where it can be framed. It is not
authentication, and it does not make HTTP confidential. The service sends no
`Strict-Transport-Security` header: a local or self-signed installation must
remain reachable after its certificate changes. The dated
[endpoint audit](endpoint-audit.md) lists what was checked and how to repeat
it.

### Availability and limits

Before HTTP parsing or TLS handshakes, total TCP connection ceilings admit at
most 512 connections across public raw HTTP and HTTPS together, 64 on the
private listener and 8 on the debug listener by default. A connection accepted
while its boundary is full is immediately closed; there is no HTTP 503 because
no request has been parsed. The ceilings do not include sockets queued in the
kernel backlog and are not per-IP quotas.

Per-request/connection handler admissions separately cap configured concurrency
and **estimated** working-memory reservations. Payload bounds constrain normal
generation to the configured `-max-bytes` (default 32 MiB) per
response/message; entropy WebSocket application messages are rejected on their
first data frame, with a 1 KiB defensive read ceiling. HTTP request headers are
limited to 64 KiB per connection before route-specific admission. The 32 MiB
JSON format may expand output to roughly 106.7 MiB of application data. CPU,
TLS, transport buffers, network bandwidth, allocations retained by Go's GC,
generic HTTP requests and static assets are **not all bounded by the admission
reservations**.

No per-IP/per-identity quota, connection-level authentication, global
request-rate limiter or public traffic shaping is provided. Restrict untrusted
clients with a firewall/reverse proxy and monitor both handler admission and
`tcp_connections_rejected_total` rates.

### Uploads and metadata

`POST /files` accepts a raw binary body capped at 32 MiB and streams
statistics and SHA-256 without intentionally saving files to disk. But a
remote upload is **delivered to the service operator** and may enter
transient memory, network traces or host diagnostics. Never assume the
remote analysis API is private merely because it does not write to disk.

`/ready` and the metrics endpoints may reveal configured source paths,
operational failure details, concurrency and traffic behavior. Metrics default
to private loopback HTTP, while `/ready` remains a public health route. Enabled
LAB routes are also private by default and have additional peer/Host checks.
Neither split is authentication. `pprof` is separately loopback-bound when
enabled, but should not be exposed by an untrusted tunnel or proxy.

The browser and desktop dashboards do not create another data boundary. The
browser plots the complete canonical scrape only when same-origin `/metrics` is
available. The desktop **server** GUI does so only for the exact
numeric-loopback origin selected for health; it never guesses another port or
probes remote metrics. The desktop **client** GUI permits a separately entered
exact endpoint, but sends no origin Basic/Bearer authorization or TLS client
certificate and rejects URL credentials. Its optional public CA PEM adds to
system trust without disabling certificate or hostname/IP verification. Remote
use needs HTTPS plus an independently access-controlled network path. These
bounded in-memory plots are presentation features, not access control,
sanitization, durable monitoring or evidence that the displayed process is the
only service on the host.

### Packaging defaults

The supplied [systemd unit](../resources/systemd/entropy-server.service)
now uses an unprivileged systemd identity, binds public HTTP to
`127.0.0.1:8080` and private HTTP to `127.0.0.1:6061`, disables HTTPS and keeps
LAB routes disabled. Installation does **not** enable or start the service. Its
default source is `/dev/urandom`, and device cgroup access is deliberately
restricted. See the [deployment and migration guide](packaged-service.md).
These constraints do **not** supply authentication or TLS to remote clients.
An existing enabled/running installation may retain old exposure until its
next restart; widening a bind or switching to a hardware device requires
explicit operator-reviewed configuration and appropriate permissions.

## 7. Threat scenarios and mitigation register

Severity reflects the **conditional impact** if a threatened deployment
exposes the relevant capability. No exploit or penetration test is claimed.

| ID | Scenario / target | Severity | Current control | Remaining action |
| --- | --- | --- | --- | --- |
| T01 | Internet client consumes or floods unauthenticated endpoints | **High** | Global payload/handler budgets and total TCP connection ceilings | Private bind, authenticated proxy, per-client quotas and rate limits. |
| T02 | Packaged daemon compromise / privilege escape | **High** | Restricted systemd user, capabilities and filesystem/device access | Verify sandbox effectiveness on the target distribution and review optional device overrides. |
| T03 | Historical public TLS key deployed as real server identity | **High** | No bundled identity, retired-key rejection, explicit provisioning and CI credential guards | Rotate old deployments; maintain trust, expiry monitoring and restricted key permissions. |
| T04 | Faulty/malicious entropy device emits predictable seed | **High** for security-sensitive output | Complete source read, optional mixing | Hardware/driver evaluation and source health tests; no automatic entropy claims. |
| T05 | Device disappears or blocks after startup | **Medium–High** availability/freshness | Complete-read deadlines, joined cancellation, default fail-closed generation, readiness/metrics | Validate cancellation and removal on the physical OS/driver combination. |
| T06 | Attacker reads process memory or crash dumps | **High** | OS process boundaries | Restrict privileges, diagnostics, dumps; review key lifecycle. |
| T07 | One client attempts to predict another stream | **Medium** assurance question | Separate derived streams, stream ciphers | External cryptographic review, explicit domain separation and threat-model tests. |
| T08 | Untrusted clients exhaust sockets, CPU, memory or bandwidth | **High** when exposed | Shared public, private and debug connection ceilings; admission reservations and message limits | Rate limits and observed RSS/heap/load tests; distinguish rejection vs capacity and remember kernel backlog sockets. |
| T09 | HTTP interceptor reads/substitutes random output | **High** if output is secret | Optional HTTPS listener | Require authenticated TLS or local trusted IPC; disallow plaintext at boundary. |
| T10 | Browser embeds dashboard or reaches loopback operational/LAB routes through a hostile Host | **Medium** | Exact outer trusted-Host check, LAB peer/Host check, default private routing, default-disabled LAB, WS Origin check | Authentication/access policy for metrics, LAB and status; allow only controlled DNS names and avoid treating Host or Origin as credentials. |
| T11 | Release validation bypass or packaging mismatch | **Medium** supply-chain/process | Tag workflow validates the staged native packages, checks their source identity and digests, and publishes those bytes after the platform tests | Review job permissions, verify signed artifacts as appropriate and test packages on target distributions. |
| T12 | Users mistake statistical entropy display for device assurance | **Medium** interpretation | Documentation disclaimers | Keep diagnostic/cryptographic assurances explicitly separate. |

## 8. Operational security profiles

| Mode | Minimum practical policy | Suitable interpretation |
| --- | --- | --- |
| **Local laboratory** | Bind `127.0.0.1`, use OS CSPRNG, optionally disable HTTPS for local use, keep real credentials out of demos. | Functional and educational experiments. |
| **Private organizational service** | Dedicated service user, trusted seed source, TLS, authentication and per-client rate limits upstream, readiness-aware routing, metrics access policy. | Internal integration testing after environment-specific review. |
| **Hardware-required experiment** | Use a specific device and `-require-device=true`; monitor startup provenance and `/ready`; explicitly decide what happens on stale seed state. | Hardware-dependent experiments, **not** continuous entropy assurance. |
| **Security-critical/certified randomness** | Requires trusted and validated source, externally reviewed construction, controlled key lifecycle, auditable operation and applicable certification. | **Not currently an assured deployment profile.** |

## 9. Explicitly out of scope

This project does not claim to withstand:

- A malicious host administrator, compromised kernel, virtual-machine
  hypervisor or memory-read-capable attacker.
- A deliberately subverted device/driver that lies about its entropy quality.
- Traffic analysis, data substitution or disclosure on a plaintext/untrusted
  network without external authenticated encryption.
- Colluding clients, denial of service by network-scale adversaries, or
  identity-level isolation without an external identity/control plane.
- Physical fault injection, side-channel and power analysis, secure enclave
  threats, or hardware supply-chain tampering.
- Cryptographic certification, HSM-grade key custody, secure multi-tenant
  confidentiality guarantees, or prevention of downstream misuse of output.
- Protection of files that clients choose to upload to an untrusted instance.

These are exclusions from the **assurance claim**, not reasons to ignore the
associated deployment risks.

## 10. Validation and review cadence

The [v2.14.0 build](https://github.com/fantuz/entropy-service/actions/runs/49433636230)
passed Go tests, race detection, lint, browser tests and short
[Linux and Windows fault scenarios](endurance-tests.md). These checks use
fixtures and cover a limited time window. Physical-device behavior, long-run
stability and independent cryptographic assessment require separate evidence.

Before upgrading assurance claims, run a controlled matrix:

1. Startup with missing, unreadable, short-reading, zero-output and
   disappearing device sources; both `-require-device` modes.
2. A source that errors versus one that **blocks indefinitely**; verify
   readiness, output policy, recovery and shutdown cleanup.
3. Concurrent HTTP and WebSocket clients through repeated root reseeds,
   child rekeys, client cancellation, limits and deliberate overload.
4. TLS/authentication/bind-address exposure checks, including public key
   replacement and non-browser WebSocket clients without `Origin`.
5. Heap/RSS and goroutine trending under 1-hour, 4-hour and 24-hour
   workloads; repeat with `-race` where feasible.
6. Statistical/cryptographic assurance review separate from visual
   dashboards; a third-party review is needed before stronger claims.

**Change triggers:** modify this threat model whenever the seed-source
policy, DRBG construction, client/key hierarchy, HTTP/WS contracts, TLS,
authorization, privilege model, or release process materially changes.

## 11. References and related files

- [Architecture and implementation review](architecture-review.md).
- [Security reporting and basic deployment policy](../SECURITY.md).
- [Configuration](configuration.md), [API inventory](api.md),
  [operations](operations.md), and [benchmark methodology](benchmarks.md).
- [NIST SP 800-90A Rev. 1](https://csrc.nist.gov/pubs/sp/800/90/a/r1/final)
  specifies approved deterministic bit generators; **using AES-CTR is not
  equivalent to implementing CTR_DRBG**.
- [NIST SP 800-90B](https://csrc.nist.gov/pubs/sp/800/90/b/final)
  addresses entropy-source evaluation and health testing.
- [Go `crypto/rand` documentation](https://pkg.go.dev/crypto/rand)
  documents the operating-system-backed cryptographic source.
