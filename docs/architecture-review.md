# Architecture and assurance status

This internal review describes [v2.14.0 at `537a3f4`](https://github.com/fantuz/entropy-service/commit/537a3f471fcbff3ff3571c195b1164bf50b8e0e2).
It draws on the source and [CI results for that commit](https://github.com/fantuz/entropy-service/actions/runs/49433636230).
The November 4 first-pass review was updated on November 13 after PR #76.
The [November snapshot](https://github.com/fantuz/entropy-service/blob/dcc01a87aa2d517371f5262dfa95d2eb6e9f9f8d/docs/architecture-review.md)
and [change report](maintenance-review-2026-11-13.md) preserve that history.

## Current assessment

For AES-256-CTR and ChaCha20, one serving root derives a private stream per
HTTP generation request or entropy WebSocket connection. Each generator
has its own lock and per-key output ceiling. All generation routes share
the root's default fail-closed freshness policy. LAB bridges consume
independent operator-selected sources.

| Question | Current evidence | Remaining work |
| --- | --- | --- |
| Architectural boundaries | Private streams, separate listener and handler budgets, joined source/WS cleanup, explicit source provenance | Validate resource trends under sustained load and real network failures |
| Cryptographic assurance | AES-CTR/ChaCha20 primitive vectors, fixed seed/reseed fixtures and a documented custom SHA-512 construction | Independent composition review; source min-entropy and health assessment |
| Operational stability | [Short Linux and Windows endurance runs](endurance-tests.md), source faults, cancellation, package/service tests | Long-duration workloads and actual OS/driver/device qualification |
| Performance | [Private stream and reseed timings](benchmark-results/private-generators-2026-12-03/README.md), [HTTP PULL reuse measurements](benchmark-results/http-pull-reuse-2026-12-11/README.md) | Physical-device, real terminal/network and longer-duration measurements |
| Deployment safety | Unique TLS provisioning, unprivileged loopback systemd defaults, release validation | Operator trust/access policy, permissions, certificate renewal and physical-host validation |

This remains a self-hosted random-data distribution and experimentation
platform, not a validated HSM, certified entropy service or key-management
product. Statistical displays are diagnostics, not cryptographic validation.

## Source-to-client path

```mermaid
flowchart TD
    SOURCE["OS / selected hardware source"] --> INPUT["One deadline per complete startup or reseed read"]
    INPUT --> ROOT["Software root using SHA-512 and AES-CTR or ChaCha20"]
    ROOT -->|64-byte seed| HTTP["Private HTTP child for bytes, test, media and words"]
    ROOT -->|64-byte seed / refresh| WS["Private WebSocket child per connection"]
    ROOT -.-> GATE["Shared freshness decision before each chunk"]
    GATE -.-> HTTP
    GATE -.-> WS
    HTTP --> NET["HTTP / WS transport and operator access policy"]
    WS --> NET
    LAB["Independent LAB sources"] --> BRIDGE["LAB bridge budgets and cancellation"]
```

The root supplies child seeds and publishes the freshness decision
(dotted arrows). All children trust the same root and host. A long-lived
reader refreshes its child when the root's reseed epoch changes or the
next read would cross the child's per-key output ceiling. See the
[construction specification](drbg-construction.md) for the exact derivation.

[Experimental direct RDRAND](experimental-rdrand.md) uses CPU output
without software child keys. The selected source still controls freshness.
A CPU output failure stops generation on every connection until restart.
Health checks remain available.

## Earlier findings: implemented controls

| Original concern | Current implementation and practical boundary |
| --- | --- |
| Packaged root/all-interface plaintext service | The shipped unit uses an unprivileged systemd identity, loopback HTTP, restricted devices and explicit activation. The standalone public listeners default to all interfaces. Private HTTP defaults to loopback on port 6061. See [deployment](packaged-service.md). |
| Shared TLS private key | No identity is bundled; the retired public key is rejected. `generate-cert` explicitly creates a unique identity, and CI rejects tracked private keys. Existing old deployments still need rotation. See [certificates](tls-certificates.md). |
| Readiness degrades while output continues | `-on-reseed-failure=stop` is the default across root, descendants and production routes. Explicit `continue` retains old-state output. Buffered/in-flight data is not revoked. See [freshness policy](reseed-failure-policy.md). |
| Unbounded source reads and shutdown | Complete-read budgets, deadline-capable source adapters, joined cancellation and reseed-worker shutdown are implemented. Broken native drivers can still block OS calls; there is no unconditional userspace watchdog. See [source I/O](source-io.md). |
| Strict empty path / wrong fallback label | Strict Linux device mode rejects an empty path; metadata identifies the actual reader. Explicit USB and Windows hardware selectors never substitute the OS source. See [configuration](configuration.md). |
| Seed/state lifetime and dormant generator APIs | Owned seed/key/nonce/digest buffers are cleared where implemented; generators close and reject later use. The old `DRBG.Stream`, `Write` and `ReadInto` APIs no longer exist. This does not guarantee zeroization of Go/runtime/cipher copies. See [memory hardening](process-memory-hardening.md). |
| Release validation | [Release publication](https://github.com/fantuz/entropy-service/actions/runs/49446337824) follows checks on the tagged commit, including short Linux and Windows endurance runs, race/vet/lint, vulnerability checks, browser tests and native package validation across Linux, Windows and macOS. |
| No reproducible performance comparison | The [Linux assessment](linux-performance-v2.0.3.md) and [terminal guide](client-terminal.md) now publish controlled comparisons and samples. Older `wrk` logs retain their historical provenance limits. |

## Remaining priorities

1. **Longer endurance runs.** Full CI exercises mixed HTTP/WS traffic,
   slow consumers, connection churn, source errors, recovery and shutdown
   for five seconds per scenario. Use the [manual workflow](endurance-tests.md#github-ci-and-longer-runs)
   to compare longer runs under matching conditions. Retain resource trends,
   admission counts, latency and failures. Claims about 24-hour stability
   need measurements over that period.
2. **Physical source qualification.** Populate the [device records](hardware-qualification.md)
   with firmware, installed driver, OS/kernel, throughput and cancellation.
   Simulation and cross-compilation do not establish actual device operation.
3. **Source health.** Quantis adapters check available module status.
   ChaosKey has no documented per-read health query. Complete predictable
   source bytes can still look fresh. Source-specific health tests and
   min-entropy assessment require their own design and evidence.
4. **Cryptographic assurance.** Commission independent review of the custom
   composition. A standardized alternative would require an explicit design,
   compatibility and migration decision; do not change backends incidentally.
5. **Deployment access and resource policy.** Authentication, identity quotas and
   rate limits remain external. Global admission estimates are not an RSS
   limit or a public-Internet DoS guarantee. Protect monitoring/debug access.
6. **Focused coverage and maintenance.** Use the [Go coverage guide](go-quality.md)
   to inspect active failure paths. The [November review](coverage-review-2026-11-13.md)
   records a historical baseline. Compare browser and desktop coverage
   separately and verify callers before removing legacy helpers.

The [threat model](security-boundaries.md) is the detailed security boundary;
[operations](operations.md), [monitoring](monitoring.md) and
[hardware examples](hardware-examples.md) describe practical deployment.
