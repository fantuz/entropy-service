package servermetrics

import (
	"context"
	"fmt"
	"io"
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

func TestPollScheduleBackoffJitterAndRecovery(t *testing.T) {
	center := func(limit int64) int64 { return limit / 2 }
	schedule := pollSchedule{randomN: center}

	successes := []bool{false, false, false, false, false, true, false}
	want := []time.Duration{
		PollInterval,
		2 * PollInterval,
		4 * PollInterval,
		maxPollBackoff,
		maxPollBackoff,
		PollInterval,
		PollInterval,
	}

	for index, success := range successes {
		if got := schedule.next(success); got != want[index] {
			t.Fatalf("delay %d = %s, want %s", index, got, want[index])
		}
	}

	for name, test := range map[string]struct {
		randomN func(int64) int64
		want    time.Duration
	}{
		"low":  {randomN: func(_ int64) int64 { return 0 }, want: PollInterval},
		"high": {randomN: func(limit int64) int64 { return limit - 1 }, want: 6 * time.Second},
	} {
		t.Run(name, func(t *testing.T) {
			schedule := pollSchedule{randomN: test.randomN}
			got := schedule.next(false)

			if got != test.want {
				t.Fatalf("first failure delay = %s, want %s", got, test.want)
			}
		})
	}

	healthyLow := pollSchedule{randomN: func(_ int64) int64 { return 0 }}
	if got := healthyLow.next(true); got != 4*time.Second {
		t.Fatalf("healthy low-jitter delay = %s, want 4s", got)
	}

	high := func(limit int64) int64 { return limit - 1 }
	capped := pollSchedule{randomN: high}

	highDelays := []time.Duration{6 * time.Second, 12 * time.Second, 24 * time.Second, maxPollBackoff}
	for index, want := range highDelays {
		if got := capped.next(false); got != want {
			t.Fatalf("high-jitter error delay %d = %s, want %s", index, got, want)
		}
	}

	longInterval := 45 * time.Second

	configured := pollSchedule{interval: longInterval, randomN: high}
	if got := configured.next(false); got != longInterval {
		t.Fatalf("long polling interval was shortened to %s, want %s", got, longInterval)
	}
}

func TestWaitForPollHonorsCancellation(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	cancel()

	if waitForPoll(ctx, time.Hour) {
		t.Fatal("poll wait completed after cancellation")
	}
}

func TestScrapeChecksTimeAtCompletion(t *testing.T) {
	entered := make(chan struct{})
	release := make(chan struct{})

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		close(entered)
		<-release
		w.Header().Set("Content-Type", "text/plain")
		_, _ = fmt.Fprint(w, validMetrics)
	}))
	defer server.Close()

	monitor, err := New(server.URL + "/metrics")
	if err != nil {
		t.Fatal(err)
	}

	result := make(chan Snapshot, 1)
	go func() { result <- monitor.scrape(t.Context()) }()

	select {
	case <-entered:
	case <-time.After(time.Second):
		t.Fatal("scrape did not reach the server")
	}

	releasedAt := time.Now().UTC()

	close(release)

	select {
	case snapshot := <-result:
		if snapshot.CheckedAt.Before(releasedAt) {
			t.Fatalf("CheckedAt %s precedes response completion %s", snapshot.CheckedAt, releasedAt)
		}
	case <-time.After(time.Second):
		t.Fatal("scrape did not complete")
	}
}

type recordingBody struct {
	reader      io.Reader
	read        int
	readAtClose int
	sawEOF      bool
	closed      bool
}

func (b *recordingBody) Read(buffer []byte) (int, error) {
	count, err := b.reader.Read(buffer)

	b.read += count
	if err == io.EOF {
		b.sawEOF = true
	}

	return count, err
}

func (b *recordingBody) Close() error {
	b.readAtClose = b.read
	b.closed = true

	return nil
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(request *http.Request) (*http.Response, error) {
	return f(request)
}

func TestScrapeDrainsRejectedResponseWithinBound(t *testing.T) {
	tests := map[string]struct {
		size    int
		wantEOF bool
	}{
		"reusable small response": {size: 4096, wantEOF: true},
		"bounded large response":  {size: 2 * maxResponseSize, wantEOF: false},
	}

	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			body := &recordingBody{reader: strings.NewReader(strings.Repeat("x", test.size))}
			monitor := &Monitor{
				endpoint: "http://metrics.test/metrics",
				client: &http.Client{Transport: roundTripFunc(func(request *http.Request) (*http.Response, error) {
					return &http.Response{
						StatusCode:    http.StatusServiceUnavailable,
						Header:        make(http.Header),
						Body:          body,
						ContentLength: int64(test.size),
						Request:       request,
					}, nil
				})},
			}

			snapshot := monitor.scrape(t.Context())
			if snapshot.State != StateUnavailable {
				t.Fatalf("unexpected snapshot: %+v", snapshot)
			}

			wantRead := min(test.size, maxResponseSize+1)
			if !body.closed || body.read != wantRead || body.readAtClose != wantRead || body.sawEOF != test.wantEOF {
				t.Fatalf("response cleanup = closed:%t read:%d at-close:%d EOF:%t, want read:%d EOF:%t", body.closed, body.read, body.readAtClose, body.sawEOF, wantRead, test.wantEOF)
			}
		})
	}
}

func TestSnapshotDeepCopiesValues(t *testing.T) {
	ready, age, failures, generated := 1.0, 2.0, 3.0, 4.0
	monitor := &Monitor{snapshot: Snapshot{
		State:               StateReady,
		Ready:               &ready,
		ReseedAgeSeconds:    &age,
		ReseedFailuresTotal: &failures,
		BytesGeneratedTotal: &generated,
	}}

	first := monitor.Snapshot()

	second := monitor.Snapshot()
	if first.Ready == second.Ready || first.ReseedAgeSeconds == second.ReseedAgeSeconds ||
		first.ReseedFailuresTotal == second.ReseedFailuresTotal || first.BytesGeneratedTotal == second.BytesGeneratedTotal {
		t.Fatal("Snapshot returned shared value pointers")
	}

	*first.Ready = 10
	*first.ReseedAgeSeconds = 20
	*first.ReseedFailuresTotal = 30
	*first.BytesGeneratedTotal = 40

	unchanged := monitor.Snapshot()
	if *unchanged.Ready != 1 || *unchanged.ReseedAgeSeconds != 2 ||
		*unchanged.ReseedFailuresTotal != 3 || *unchanged.BytesGeneratedTotal != 4 {
		t.Fatalf("caller mutation changed stored snapshot: %+v", unchanged)
	}
}

func TestPrometheusLabelValidation(t *testing.T) {
	valid := []string{
		`metric{} 1`,
		`metric{ } 1`,
		`metric{label="value"} 1`,
		`metric{ label = "value", other_2="with spaces", } 1`,
		`metric{label="quote \" slash \\ newline \n snowman ☃"} 1`,
	}
	for _, line := range valid {
		if _, _, labelled, ok := parseSeriesLine(line); !ok || !labelled {
			t.Errorf("valid labelled series rejected: %q", line)
		}
	}

	invalid := []string{
		`metric{garbage} 1`,
		`metric{label=value} 1`,
		`metric{1label="value"} 1`,
		`metric{bad:name="value"} 1`,
		`metric{__name__="other"} 1`,
		`metric{label="x",label="y"} 1`,
		`metric{label="bad\t"} 1`,
		`metric{label="unterminated} 1`,
		`metric{label="x" other="y"} 1`,
		`metric{label="x",,other="y"} 1`,
		`metric{label="x"}tail 1`,
		"metric{label=\"raw\nnewline\"} 1",
		"metric{label=\"\xff\"} 1",
	}
	for _, line := range invalid {
		if _, _, _, ok := parseSeriesLine(line); ok {
			t.Errorf("invalid labelled series accepted: %q", line)
		}
	}
}

func TestEndpointValidationAndParser(t *testing.T) {
	for _, endpoint := range []string{"", "http://host/ready", "ws://host/metrics", "http://user:secret@host/metrics", "http://host/metrics?q=x", "http://host/metrics?", "http://host/metrics#", "http://host:99999/metrics"} {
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
