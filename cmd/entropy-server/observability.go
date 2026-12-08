package main

import (
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"strings"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/listener"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/metrics"
)

const (
	metricGeneratedBytes      = "rng_bytes_generated_total"
	metricReseeds             = "rng_reseeds_total"
	metricLegacyRootReseeds   = "rng_generator_reseeds_total"
	metricSeedAge             = "rng_reseed_age_seconds"
	metricLegacyMiB           = "rng_mb_generated_total"
	metricLegacyAge           = "rng_reseed_age_ms"
	metricLegacyPayloads      = "wss_payloads"
	counterType               = "counter"
	gaugeType                 = "gauge"
	connectionBoundaryPublic  = "public"
	connectionBoundaryPrivate = "private"
	connectionBoundaryDebug   = "debug"
)

type HealthInfo struct {
	Status                  string                   `json:"status"`
	Ready                   bool                     `json:"ready"`
	SeedState               string                   `json:"seed_state"`
	ReseedFailurePolicy     drbg.ReseedFailurePolicy `json:"on_reseed_failure"`
	GenerationAllowed       bool                     `json:"generation_allowed"`
	OutputMode              string                   `json:"output_mode"`
	BackendError            string                   `json:"backend_error,omitempty"`
	BackendFailuresTotal    uint64                   `json:"backend_failures_total"`
	Version                 string                   `json:"rng_version"`
	Source                  string                   `json:"rng_source"`
	DRBG                    string                   `json:"rng_drbg"`
	ReseedAgeMs             int64                    `json:"reseed_age_ms"`
	ReseedIntervalMs        int64                    `json:"reseed_interval_ms"`
	ReseedSizeBits          int                      `json:"reseed_size_bits"`
	MaxReseedAgeMs          int64                    `json:"max_reseed_age_ms"`
	LastReseedAt            time.Time                `json:"last_reseed_at"`
	ReseedReadActive        bool                     `json:"reseed_read_active"`
	ReseedReadInProgressMs  int64                    `json:"reseed_read_in_progress_ms"`
	ReseedReadTimeoutsTotal uint64                   `json:"reseed_read_timeouts_total"`
	ReseedFailuresTotal     uint64                   `json:"reseed_failures_total"`
	LastReseedError         string                   `json:"last_reseed_error,omitempty"`
	EntropyBufferEnabled    bool                     `json:"entropy_buffer_enabled"`
	EntropyBufferedBytes    int                      `json:"entropy_buffered_kb"`
	EntropyBufferedPCT      int                      `json:"entropy_buffered_pct"`
}

// Count once at the HTTP boundary and log failed responses to the standard
// logger (stderr by default), preserving upgrades and response streaming.
func countRequests(next http.Handler) http.Handler {
	return observeRequests(next, log.Default())
}

func reseedReady(meta drbg.Metadata, maxAge time.Duration) bool {
	return meta.SeedState(maxAge) == drbg.SeedFresh && meta.BackendError == ""
}

// Liveness does not depend on the configured seed source being available.
func livenessHandler(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write([]byte("{\"status\":\"ok\"}\n"))
}

func healthHandler(d *drbg.DRBG, maxAge time.Duration, monitors ...*reseedReadMonitor) http.HandlerFunc {
	var reads *reseedReadMonitor
	if len(monitors) != 0 {
		reads = monitors[0]
	}

	return func(w http.ResponseWriter, _ *http.Request) {
		meta := d.GetMetadata()
		ready := reseedReady(meta, maxAge)

		status, code := "ok", http.StatusOK
		if !ready {
			status, code = "degraded", http.StatusServiceUnavailable
		}

		reseedRead := reads.snapshot()
		health := HealthInfo{
			Status: status, Ready: ready,
			OutputMode: meta.OutputMode, BackendError: meta.BackendError, BackendFailuresTotal: meta.BackendFailuresTotal,
			SeedState: meta.SeedState(maxAge), ReseedFailurePolicy: meta.ReseedFailurePolicy, GenerationAllowed: meta.GenerationAllowed,
			Version: meta.Version, Source: meta.Source, DRBG: meta.DRBG,
			ReseedAgeMs:      meta.ReseedAge.Milliseconds(),
			ReseedIntervalMs: meta.ReseedIntervalMs, ReseedSizeBits: meta.ReseedSizeBits,
			MaxReseedAgeMs: maxAge.Milliseconds(), LastReseedAt: meta.LastReseedAt,
			ReseedFailuresTotal: meta.ReseedFailuresTotal, LastReseedError: meta.LastReseedError,
			ReseedReadActive: reseedRead.active, ReseedReadInProgressMs: reseedRead.elapsed.Milliseconds(),
			ReseedReadTimeoutsTotal: reseedRead.timeouts,
		}

		d.WriteHeaders(w)
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(code)

		if err := json.NewEncoder(w).Encode(health); err != nil {
			log.Printf("encode health response: %v", err)
		}
	}
}

func metricsHandler(d *drbg.DRBG, maxAge time.Duration, budget *webSocketBudget, httpBudget *httpRequestBudget, parts ...metricSources) http.HandlerFunc {
	return metricsExposition(d, maxAge, budget, httpBudget, true, parts...)
}

// The canonical scrape omits deprecated aliases, duplicate units and disabled
// buffer gauges. Numbered routes retain their existing exposition for clients.
func canonicalMetricsHandler(d *drbg.DRBG, maxAge time.Duration, budget *webSocketBudget, httpBudget *httpRequestBudget, parts ...metricSources) http.HandlerFunc {
	return metricsExposition(d, maxAge, budget, httpBudget, false, parts...)
}

func legacyMetric(name string) bool {
	switch name {
	case metricLegacyMiB, metricLegacyRootReseeds, metricLegacyAge, metricLegacyPayloads:
		return true
	default:
		return strings.HasPrefix(name, "qrng_buffer_") || strings.HasPrefix(name, "entropy_buffer_")
	}
}

type metricSources struct {
	activity    *activityPeakMonitor
	reseedReads *reseedReadMonitor
	connections connectionMetricSources
}

type connectionMetricSources struct {
	public  *listener.ConnectionBudget
	private *listener.ConnectionBudget
	debug   *listener.ConnectionBudget
}

func metricsExposition(d *drbg.DRBG, maxAge time.Duration, budget *webSocketBudget, httpBudget *httpRequestBudget, includeLegacy bool, parts ...metricSources) http.HandlerFunc {
	return func(w http.ResponseWriter, _ *http.Request) {
		meta := d.GetMetadata()
		wsUsage := budget.usage()
		httpUsage := httpBudget.usage()

		ready := 0
		if reseedReady(meta, maxAge) {
			ready = 1
		}

		allowed, failClosed := 0, 0
		if meta.GenerationAllowed {
			allowed = 1
		}

		if meta.ReseedFailurePolicy == drbg.ReseedStop {
			failClosed = 1
		}

		generated, payloads := metrics.BytesGenerated(), metrics.NumWSPayloads()

		var (
			activity   activityPeakValues
			reseedRead reseedReadSnapshot
		)

		if len(parts) != 0 {
			if parts[0].activity != nil {
				activity = parts[0].activity.snapshot()
			}

			reseedRead = parts[0].reseedReads.snapshot()
		}
		// Numbered routes retain the historical untyped sample alias. The
		// canonical route omits it to avoid normalized counter-family collisions.
		values := []struct {
			name, help, kind string
			value            any
		}{
			{metricGeneratedBytes, "Process-lifetime generated bytes, including software child seed derivation; not bytes served or a physical entropy estimate", counterType, generated},
			{metricLegacyMiB, "Deprecated whole-MiB view of rng_bytes_generated_total; do not sum these metrics", counterType, generated / (1 << 20)},
			{metricReseeds, "Process-lifetime successful serving-root reseeds performed by the server reseed loop", counterType, metrics.Reseeds()},
			{metricLegacyRootReseeds, "Deprecated serving-root successful-reseed view; overlaps rng_reseeds_total and must not be summed with it", counterType, meta.ReseedsTotal},
			{"rng_backend_failures_total", "Latched direct CPU output failures for this serving root; at most one until process restart; excludes seed mixing failures", counterType, meta.BackendFailuresTotal},
			{"rng_reseed_read_in_progress_seconds", "Elapsed seconds of the current serving-root seed read, or zero between reads", gaugeType, reseedRead.elapsed.Seconds()},
			{"rng_reseed_read_timeouts_total", "Completed serving-root seed read attempts that failed with a timeout; excludes shutdown cancellation", counterType, reseedRead.timeouts},
			{"rng_reseed_failures_total", "Failed or skipped reseeds for this root generator", counterType, meta.ReseedFailuresTotal},
			{metricSeedAge, "Seconds since this root generator was seeded", gaugeType, meta.ReseedAge.Seconds()},
			{"rng_max_reseed_age_seconds", "Configured maximum seed age for readiness and stop-policy generation gating", gaugeType, maxAge.Seconds()},
			{metricLegacyAge, "Deprecated millisecond view of rng_reseed_age_seconds; do not sum these metrics", gaugeType, meta.ReseedAge.Milliseconds()},
			{"rng_reseed_last_success_timestamp_seconds", "Unix timestamp of the last successful seed for this root generator", gaugeType, meta.LastReseedAt.Unix()},
			{"rng_ready", "One when this root generator has fresh seed state and no unresolved reseed or backend failure", gaugeType, ready},
			{"rng_generation_allowed", "One when serving-root output is allowed by backend health and the configured reseed policy; not an entropy-quality claim", gaugeType, allowed},
			{"rng_reseed_fail_closed", "One when the serving root is configured to stop generation on reseed failure or excessive seed age", gaugeType, failClosed},
			{"http_requests_total", "Process-lifetime service HTTP requests across public and private listeners, including errors, upgrades, probes, scrapes and static files; excludes debug listener and Host-policy rejections", counterType, metrics.NumHTTPRequests()},
			{"rng_generation_peak_bytes_per_second", "Highest observed interval-average DRBG generation bytes per second since server process start; not hardware entropy rate", gaugeType, activity.GeneratedBytesPerSecond},
			{"wss_payloads_peak_per_second", "Highest observed interval-average outbound WebSocket application messages per second since process start; WS and WSS combined", gaugeType, activity.WSFramesPerSecond},
			{"http_requests_peak_per_second", "Highest observed interval-average HTTP requests per second since server process start", gaugeType, activity.HTTPRequestsPerSecond},
			{"ws_rejections_peak_per_minute", "Highest observed interval-average WebSocket admission rejections per minute since server process start", gaugeType, activity.WSRejectionsPerMinute},
			{"http_generation_rejections_peak_per_minute", "Highest observed interval-average HTTP generation admission rejections per minute since server process start", gaugeType, activity.HTTPRejectionsPerMinute},
			{"http_generation_requests_active", "Admitted HTTP generation requests across HTTP and HTTPS", gaugeType, httpUsage.Active},
			{"http_generation_requests_limit", "Configured HTTP generation request limit", gaugeType, httpUsage.MaxRequests},
			{"http_generation_requests_peak", "Highest concurrent admitted HTTP generation requests since this server started", gaugeType, httpUsage.PeakActive},
			{"http_generation_memory_reserved_bytes", "Estimated working memory reserved by HTTP generation; not process RSS", gaugeType, httpUsage.Reserved},
			{"http_generation_memory_budget_bytes", "Configured HTTP generation working-memory budget", gaugeType, httpUsage.MaxMemory},
			{"http_generation_memory_peak_reserved_bytes", "Highest concurrent estimated HTTP working-memory reservation since this server started; not process RSS", gaugeType, httpUsage.PeakReserved},
			{"http_generation_rejected_requests_total", "HTTP generation requests rejected by the request limit", counterType, httpUsage.RejectedRequests},
			{"http_generation_rejected_memory_total", "HTTP generation requests rejected by aggregate memory reservations", counterType, httpUsage.RejectedMemory},
			{"http_generation_rejected_size_total", "HTTP generation requests too large for the whole memory budget", counterType, httpUsage.RejectedSize},
			{"wss_payloads_total", "Process-lifetime completed outbound WebSocket application messages, including entropy, words and lab events; WS and WSS combined; excludes control frames", counterType, payloads},
			{metricLegacyPayloads, "Deprecated alias of wss_payloads_total; do not sum these metrics", "untyped", payloads},
			{"drbg_instance_count", "Current live DRBG instances, including the serving root and active private children", gaugeType, meta.DRBGInstanceCnt},
			{"drbg_instances_peak", "Maximum simultaneous DRBG instances since process start", gaugeType, drbg.PeakInstances()},
			{"ws_connections_active", "Admitted entropy WebSockets across HTTP and HTTPS", gaugeType, wsUsage.Active},
			{"ws_connections_limit", "Configured entropy WebSocket connection limit", gaugeType, wsUsage.MaxConnections},
			{"ws_connections_peak", "Highest concurrent admitted WebSocket connections since this server started", gaugeType, wsUsage.PeakActive},
			{"ws_inbound_message_limit_bytes", "Defensive read ceiling for entropy WebSockets; application messages are rejected regardless of size", gaugeType, wsInboundLimit},
			{"ws_memory_reserved_bytes", "Estimated working memory reserved by admitted WebSockets; not process RSS", gaugeType, wsUsage.Reserved},
			{"ws_memory_budget_bytes", "Configured WebSocket working-memory reservation budget", gaugeType, wsUsage.MaxMemory},
			{"ws_memory_peak_reserved_bytes", "Highest concurrent estimated WebSocket working-memory reservation since this server started; not process RSS", gaugeType, wsUsage.PeakReserved},
			{"ws_rejected_connections_total", "WebSocket upgrades rejected by the connection limit", counterType, wsUsage.RejectedConnections},
			{"ws_rejected_memory_total", "WebSocket upgrades rejected by aggregate memory reservations", counterType, wsUsage.RejectedMemory},
			{"ws_rejected_size_total", "WebSocket requests too large for the whole memory budget", counterType, wsUsage.RejectedSize},
			{"qrng_buffer_enabled", "Legacy software QRNG buffer is disabled", gaugeType, 0},
			{"qrng_buffer_bytes", "Legacy software QRNG buffer bytes; disabled", gaugeType, 0},
			{"qrng_buffer_capacity_bytes", "Legacy software QRNG buffer capacity in bytes; disabled", gaugeType, 0},
			{"qrng_buffer_capacity_kb", "Deprecated software buffer capacity in KiB; disabled", gaugeType, 0},
			{"qrng_buffer_capacity_pct", "Deprecated software buffer fill percent; disabled", gaugeType, 0},
			{"entropy_buffer_capacity_kb", "Deprecated software buffer capacity in KiB; disabled", gaugeType, 0},
			{"entropy_buffer_capacity_kb_A", "Deprecated test buffer metric; disabled", gaugeType, 0},
			{"entropy_buffer_capacity_kb_B", "Deprecated test buffer metric; disabled", gaugeType, 0},
		}

		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")

		if includeLegacy {
			w.Header().Set("Link", "</metrics>; rel=\"canonical\"")
		}

		for _, m := range values {
			if !includeLegacy && legacyMetric(m.name) {
				continue
			}

			_, _ = fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n%s %v\n\n", m.name, m.help, m.name, m.kind, m.name, m.value)
		}

		if len(parts) != 0 {
			writeConnectionMetrics(w, parts[0].connections)
		}
	}
}

func writeConnectionMetrics(w http.ResponseWriter, sources connectionMetricSources) {
	if sources.public == nil && sources.private == nil && sources.debug == nil {
		return
	}

	type boundarySnapshot struct {
		name     string
		snapshot listener.ConnectionSnapshot
	}

	boundaries := make([]boundarySnapshot, 0, 3)

	for _, source := range []struct {
		name   string
		budget *listener.ConnectionBudget
	}{
		{name: connectionBoundaryPublic, budget: sources.public},
		{name: connectionBoundaryPrivate, budget: sources.private},
		{name: connectionBoundaryDebug, budget: sources.debug},
	} {
		if source.budget != nil {
			boundaries = append(boundaries, boundarySnapshot{name: source.name, snapshot: source.budget.Snapshot()})
		}
	}

	metrics := []struct {
		name string
		help string
		kind string
		get  func(listener.ConnectionSnapshot) any
	}{
		{name: "tcp_connections_active", help: "Currently admitted TCP connections before HTTP or TLS processing, separated by listener boundary", kind: gaugeType, get: func(s listener.ConnectionSnapshot) any { return s.Active }},
		{name: "tcp_connections_limit", help: "Configured TCP connection ceiling, separated by listener boundary", kind: gaugeType, get: func(s listener.ConnectionSnapshot) any { return s.Limit }},
		{name: "tcp_connections_peak", help: "Highest concurrent admitted TCP connections since process start, separated by listener boundary", kind: gaugeType, get: func(s listener.ConnectionSnapshot) any { return s.Peak }},
		{name: "tcp_connections_rejected_total", help: "Accepted sockets closed before HTTP or TLS processing because the listener boundary was full; excludes operating-system backlog drops", kind: counterType, get: func(s listener.ConnectionSnapshot) any { return s.Rejected }},
	}

	for _, metric := range metrics {
		_, _ = fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n", metric.name, metric.help, metric.name, metric.kind)
		for _, boundary := range boundaries {
			_, _ = fmt.Fprintf(w, "%s{boundary=%q} %v\n", metric.name, boundary.name, metric.get(boundary.snapshot))
		}

		_, _ = fmt.Fprintln(w)
	}
}
