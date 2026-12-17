package servermetrics

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

const validMetrics = `# HELP rng_ready Whether generation is ready.
# TYPE rng_ready gauge
rng_ready 1
rng_reseed_age_seconds 0.125
rng_reseed_failures_total 2
rng_bytes_generated_total 4096
http_requests_total{route="static files",code="200"} 3
`

func TestMonitorCollectsBoundedCanonicalSummary(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, request *http.Request) {
		if request.URL.Path != "/metrics" {
			http.NotFound(w, request)

			return
		}

		if request.Method != http.MethodGet || !strings.Contains(request.Header.Get("Accept"), "text/plain") || request.Header.Get("Cache-Control") != "no-cache" {
			t.Errorf("unexpected metrics request: %s %q %q", request.Method, request.Header.Get("Accept"), request.Header.Get("Cache-Control"))
		}

		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		_, _ = fmt.Fprint(w, validMetrics)
	}))
	defer server.Close()

	monitor, err := New(server.URL + "/metrics")
	if err != nil {
		t.Fatal(err)
	}

	if err := monitor.Start(t.Context()); err != nil {
		t.Fatal(err)
	}
	defer monitor.Stop()

	deadline := time.Now().Add(time.Second)
	for monitor.Snapshot().State == StateChecking && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}

	snapshot := monitor.Snapshot()
	if snapshot.State != StateReady || snapshot.Series != 5 || snapshot.Ready == nil || *snapshot.Ready != 1 ||
		snapshot.ReseedAgeSeconds == nil || *snapshot.ReseedAgeSeconds != 0.125 ||
		snapshot.ReseedFailuresTotal == nil || *snapshot.ReseedFailuresTotal != 2 ||
		snapshot.BytesGeneratedTotal == nil || *snapshot.BytesGeneratedTotal != 4096 || snapshot.CheckedAt.IsZero() {
		t.Fatalf("unexpected snapshot: %+v", snapshot)
	}

	if err := monitor.Start(t.Context()); err == nil {
		t.Fatal("monitor allowed a second polling worker")
	}
}

func TestScrapeRejectsUntrustedResponsesWithoutLeakingURL(t *testing.T) {
	tests := map[string]func(http.ResponseWriter, *http.Request){
		"not found": func(w http.ResponseWriter, _ *http.Request) { http.Error(w, "missing", http.StatusNotFound) },
		"redirect": func(w http.ResponseWriter, request *http.Request) {
			http.Redirect(w, request, "/other", http.StatusFound)
		},
		"html": func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/html")
			_, _ = fmt.Fprint(w, validMetrics)
		},
		"missing identity": func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/plain")
			_, _ = fmt.Fprintln(w, "other_metric 1")
		},
		"invalid text": func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/plain")
			_, _ = fmt.Fprintln(w, "not prometheus")
		},
		"nonfinite readiness": func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/plain")
			_, _ = fmt.Fprintln(w, "rng_ready NaN")
		},
		"duplicate identity": func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/plain")
			_, _ = fmt.Fprint(w, "rng_ready 1\nrng_ready 0\n")
		},
		"oversized": func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/plain")
			_, _ = fmt.Fprint(w, strings.Repeat("x", maxResponseSize+1))
		},
	}

	for name, handler := range tests {
		t.Run(name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(handler))
			defer server.Close()

			monitor, err := New(server.URL + "/metrics")
			if err != nil {
				t.Fatal(err)
			}

			snapshot := monitor.scrape(t.Context())
			if snapshot.State == StateReady || snapshot.Error == "" || strings.Contains(snapshot.Error, server.URL) {
				t.Fatalf("unsafe failure snapshot: %+v", snapshot)
			}
		})
	}
}

func TestStopCancelsBlockedScrape(t *testing.T) {
	entered := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, request *http.Request) {
		close(entered)
		<-request.Context().Done()
	}))

	monitor, err := New(server.URL + "/metrics")
	if err != nil {
		t.Fatal(err)
	}

	if err := monitor.Start(context.Background()); err != nil {
		t.Fatal(err)
	}

	select {
	case <-entered:
	case <-time.After(time.Second):
		t.Fatal("scrape did not start")
	}

	stopped := make(chan struct{})

	go func() {
		monitor.Stop()
		close(stopped)
	}()

	select {
	case <-stopped:
	case <-time.After(time.Second):
		t.Fatal("stop did not cancel the active scrape")
	}

	server.Close()
}

func TestEndpointValidationAndParser(t *testing.T) {
	for _, endpoint := range []string{"", "http://host/ready", "ws://host/metrics", "http://user:secret@host/metrics", "http://host/metrics?q=x", "http://host:99999/metrics"} {
		if _, err := New(endpoint); err == nil {
			t.Fatalf("invalid endpoint accepted: %q", endpoint)
		}
	}

	monitor, err := New("http://host/metrics/")
	if err != nil {
		t.Fatal(err)
	}

	if monitor.endpoint != "http://host/metrics" {
		t.Fatalf("trailing slash was not normalized: %q", monitor.endpoint)
	}

	if _, _, err := parse([]byte("rng_ready 1\ninvalid\n")); err == nil {
		t.Fatal("malformed series accepted")
	}
}

func FuzzPrometheusText(f *testing.F) {
	f.Add([]byte(validMetrics))
	f.Add([]byte("rng_ready 1\n"))
	f.Add([]byte("metric{label=\"value with spaces\"} 1 123\n"))

	f.Fuzz(func(t *testing.T, input []byte) {
		if len(input) > maxResponseSize {
			t.Skip()
		}

		_, _, _ = parse(input)
	})
}
