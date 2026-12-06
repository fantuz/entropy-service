package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/metrics"
)

func TestActivityMonitorCollectsRealCountersAndTicks(t *testing.T) {
	ws := newWebSocketBudget(1, 1<<20)
	httpBudget := newHTTPRequestBudget(1, 1<<20)

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	monitor := startActivityPeakMonitor(ctx, ws, httpBudget)
	monitor.mu.RLock()
	initial := monitor.last
	monitor.mu.RUnlock()

	metrics.AddBytesGenerated(1024)
	metrics.AddWSPayloads(2)
	metrics.AddHTTPRequests(3)

	deadline := time.NewTimer(3 * time.Second)
	defer deadline.Stop()

	tick := time.NewTicker(10 * time.Millisecond)
	defer tick.Stop()

	for {
		select {
		case <-deadline.C:
			t.Fatal("activity sampler did not collect a live interval")
		case <-tick.C:
			monitor.mu.RLock()
			advanced := monitor.last.After(initial)
			monitor.mu.RUnlock()

			if !advanced {
				continue
			}

			peak := monitor.snapshot()
			if peak.GeneratedBytesPerSecond <= 0 || peak.WSFramesPerSecond <= 0 || peak.HTTPRequestsPerSecond <= 0 {
				t.Fatalf("live counters were not reflected in peaks: %+v", peak)
			}

			return
		}
	}
}

func TestActivityPeakMonitorIntervalRatesAndReset(t *testing.T) {
	var monitor activityPeakMonitor

	base := time.Unix(100, 0)
	monitor.observe(base, activityPeakCounters{
		generatedBytes: 100, wsFrames: 10, httpRequests: 10,
		wsRejections: 1, httpRejections: 2,
	})
	monitor.observe(base.Add(time.Second), activityPeakCounters{
		generatedBytes: 2100, wsFrames: 20, httpRequests: 15,
		wsRejections: 3, httpRejections: 5,
	})

	first := monitor.snapshot()
	if first.GeneratedBytesPerSecond != 2000 || first.WSFramesPerSecond != 10 ||
		first.HTTPRequestsPerSecond != 5 || first.WSRejectionsPerMinute != 120 ||
		first.HTTPRejectionsPerMinute != 180 {
		t.Fatalf("unexpected 1-second peaks: %+v", first)
	}

	// A lower rate cannot reduce an existing peak.
	monitor.observe(base.Add(3*time.Second), activityPeakCounters{
		generatedBytes: 2300, wsFrames: 22, httpRequests: 17,
		wsRejections: 3, httpRejections: 5,
	})

	if second := monitor.snapshot(); second != first {
		t.Fatalf("peaks must survive quiet intervals: %+v vs %+v", second, first)
	}

	// Counter resets and clock discontinuities cannot create giant spikes.
	monitor.observe(base.Add(4*time.Second), activityPeakCounters{})
	monitor.observe(base.Add(4*time.Second), activityPeakCounters{
		generatedBytes: ^uint64(0), wsFrames: ^uint64(0),
		httpRequests: ^uint64(0), wsRejections: ^uint64(0),
		httpRejections: ^uint64(0),
	})

	if after := monitor.snapshot(); after != first {
		t.Fatalf("counter resets must not inflate existing peaks: %+v", after)
	}
}

func TestActivityPeakExposition(t *testing.T) {
	d := observableTestDRBG(t)

	var monitor activityPeakMonitor

	start := time.Unix(100, 0)
	monitor.observe(start, activityPeakCounters{})
	monitor.observe(start.Add(time.Second), activityPeakCounters{
		generatedBytes: 1048576, wsFrames: 13, httpRequests: 7,
		wsRejections: 2, httpRejections: 3,
	})

	w := httptest.NewRecorder()
	metricsHandler(d, time.Hour, newWebSocketBudget(10, 1<<20),
		newHTTPRequestBudget(10, 1<<20), metricSources{activity: &monitor})(
		w, httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/metrics-2", nil),
	)

	values, kinds := parseMetricSamples(t, w.Body.String())
	for name, expected := range map[string]float64{
		"rng_generation_peak_bytes_per_second":       1048576,
		"wss_payloads_peak_per_second":               13,
		"http_requests_peak_per_second":              7,
		"ws_rejections_peak_per_minute":              120,
		"http_generation_rejections_peak_per_minute": 180,
	} {
		if kinds[name] != "gauge" || values[name] != expected {
			t.Errorf("%s = %v (type %s), want %v gauge", name, values[name], kinds[name], expected)
		}
	}

	if kinds["drbg_instances_peak"] != "gauge" ||
		values["drbg_instances_peak"] < float64(drbg.ActiveInstances()) {
		t.Fatal("instance high-water metric is absent or lower than active count")
	}
}

// TestActivityPeakActualCollectionTimestamp verifies that delayed counter
// collection is attributed to the real observation time, never a stale tick.
func TestActivityPeakActualCollectionTimestamp(t *testing.T) {
	var monitor activityPeakMonitor

	base := time.Unix(100, 0)
	monitor.observe(base, activityPeakCounters{generatedBytes: 100})
	// Simulate delayed counter collection from a tick scheduled one second
	// later: the true elapsed time is four seconds.
	monitor.observe(base.Add(4*time.Second), activityPeakCounters{generatedBytes: 900})

	if got := monitor.snapshot().GeneratedBytesPerSecond; got != 200 {
		t.Fatalf("delayed interval average = %v, want 200", got)
	}
}
