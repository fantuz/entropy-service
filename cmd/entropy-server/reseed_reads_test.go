package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
)

func TestReseedReadObservabilityAcrossTimeoutRecoveryAndShutdown(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())

	root := observableTestDRBG(t)
	if err := root.ConfigureReseedPolicy(drbg.ReseedStop, time.Hour); err != nil {
		t.Fatal(err)
	}

	src := &scriptedReseedSource{done: ctx.Done(), steps: make(chan reseedStep)}
	monitor := &reseedReadMonitor{}

	joined := make(chan struct{})
	go func() {
		defer close(joined)

		reseedLoop(ctx, src, 1, 32, seedDiagnostics{reads: monitor}, root)
	}()

	t.Cleanup(func() { cancel(); <-joined })

	ready := func() (int, HealthInfo, string) {
		t.Helper()

		response := httptest.NewRecorder()
		healthHandler(root, time.Hour, monitor)(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/ready", nil))

		var health HealthInfo
		if err := json.Unmarshal(response.Body.Bytes(), &health); err != nil {
			t.Fatal(err)
		}

		return response.Code, health, response.Body.String()
	}
	scrape := func(legacy bool) map[string]float64 {
		t.Helper()

		response := httptest.NewRecorder()

		handler, path := canonicalMetricsHandler, "/metrics"
		if legacy {
			handler, path = metricsHandler, "/metrics-2"
		}

		handler(root, time.Hour, newWebSocketBudget(10, 1<<20), newHTTPRequestBudget(10, 1<<20),
			metricSources{reseedReads: monitor})(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, path, nil))
		values, kinds := parseMetricSamples(t, response.Body.String())

		if kinds["rng_reseed_read_timeouts_total"] != "counter" || kinds["rng_reseed_read_in_progress_seconds"] != "gauge" {
			t.Fatalf("invalid scrape metric types: %v", kinds)
		}

		return values
	}

	waitForReseedState(t, func() bool { return monitor.snapshot().elapsed >= time.Millisecond })

	code, initial, _ := ready()
	if code != http.StatusOK || !initial.ReseedReadActive || initial.ReseedReadInProgressMs == 0 || initial.ReseedReadTimeoutsTotal != 0 {
		t.Fatalf("invalid in-progress readiness: %d %+v", code, initial)
	}

	if values := scrape(false); values["rng_reseed_read_in_progress_seconds"] <= 0 || values["rng_reseed_read_timeouts_total"] != 0 {
		t.Fatalf("invalid in-progress scrape: %v", values)
	}

	// Native deadline errors often add a source path. Never expose the
	// underlying driver error string to clients.
	src.steps <- reseedStep{err: &os.PathError{Op: "read", Path: "/offline/private-device", Err: os.ErrDeadlineExceeded}}

	waitForReseedState(t, func() bool { return monitor.snapshot().timeouts == 1 })

	code, timedOut, body := ready()
	if code != http.StatusServiceUnavailable || timedOut.GenerationAllowed || timedOut.ReseedReadTimeoutsTotal != 1 ||
		timedOut.LastReseedError != context.DeadlineExceeded.Error() || strings.Contains(body, "/offline/private-device") {
		t.Fatalf("incorrect timeout readiness: %d %s", code, body)
	}

	if values := scrape(true); values["rng_reseed_read_timeouts_total"] != 1 || values["rng_reseed_failures_total"] != 1 {
		t.Fatalf("invalid timeout scrape: %v", values)
	}

	src.steps <- reseedStep{data: bytes.Repeat([]byte{3}, 32)}

	waitForReseedState(t, func() bool { return root.GetMetadata().ReseedsTotal == 1 })

	code, recovered, _ := ready()
	if code != http.StatusOK || !recovered.GenerationAllowed || recovered.ReseedReadTimeoutsTotal != 1 || recovered.LastReseedError != "" {
		t.Fatalf("incorrect recovery readiness: %d %+v", code, recovered)
	}

	waitForReseedState(t, func() bool { return monitor.snapshot().active })
	// On shutdown the mock source responds with its cancellation error. It
	// must release the in-progress state without another reported failure.
	cancel()
	<-joined

	if snapshot := monitor.snapshot(); snapshot.active || snapshot.elapsed != 0 || snapshot.timeouts != 1 {
		t.Fatalf("incorrect final telemetry: %+v", snapshot)
	}

	if meta := root.GetMetadata(); meta.ReseedFailuresTotal != 1 {
		t.Fatalf("shutdown counted as reseed failure: %+v", meta)
	}
}

func TestPublicSeedReadErrorHidesUnexpectedDriverDetails(t *testing.T) {
	cause := &os.PathError{Op: "read", Path: "/dev/operator-path", Err: errors.New("private driver detail")}
	if got := publicSeedReadError(cause); !errors.Is(got, errSeedReadFailed) || strings.Contains(got.Error(), "private") {
		t.Fatalf("unexpected public cause %q", got)
	}
}
