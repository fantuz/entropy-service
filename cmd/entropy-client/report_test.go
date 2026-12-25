package main

import (
	"bytes"
	"context"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/config"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/diag"
	"github.com/fantuz/entropy-service/internal/privatefile"
)

const reportWindowsOS = "windows"

func readReport(t *testing.T, path string) []json.RawMessage {
	t.Helper()

	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}

	if len(data) == 0 || data[len(data)-1] != '\n' || bytes.Contains(data, []byte{0x1b}) {
		t.Fatal("report must be nonempty, newline-terminated JSONL without terminal escapes")
	}

	records := make([]json.RawMessage, 0, bytes.Count(data, []byte{'\n'}))
	for line := range bytes.SplitSeq(bytes.TrimSuffix(data, []byte{'\n'}), []byte{'\n'}) {
		if !json.Valid(line) {
			t.Fatalf("invalid JSONL record: %s", line)
		}

		records = append(records, bytes.Clone(line))
	}

	return records
}

func decodeRecord[T any](t *testing.T, data json.RawMessage) T {
	t.Helper()

	var record T
	if err := json.Unmarshal(data, &record); err != nil {
		t.Fatal(err)
	}

	return record
}

func experimentConfig(mode, endpoint, report string) *config.Config {
	return &config.Config{
		Mode: mode, HTTPUrl: endpoint, WSUrl: endpoint, Slice: 256,
		Refresh: 5 * time.Millisecond, DisplayInterval: time.Second,
		AnalysisBytes: 64, AnalysisInterval: 20 * time.Millisecond,
		Duration: time.Second, ShannonThreshold: 6.1,
		ReportPath: report, Headless: true,
	}
}

func serveExperiment(t *testing.T, mode string) string {
	t.Helper()

	data := make([]byte, 256)
	for i := range data {
		data[i] = byte(i)
	}

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if mode == modePull {
			_, _ = w.Write(data)

			return
		}

		var upgrader websocket.Upgrader

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		ticker := time.NewTicker(5 * time.Millisecond)
		defer ticker.Stop()

		for range ticker.C {
			if err := conn.WriteMessage(websocket.BinaryMessage, data); err != nil {
				return
			}
		}
	}))
	t.Cleanup(server.Close)

	if mode == modeStream {
		return "ws" + strings.TrimPrefix(server.URL, "http")
	}

	return server.URL
}

func TestTimedReportsForBothTransports(t *testing.T) {
	for _, mode := range []string{modePull, modeStream} {
		t.Run(mode, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "experiment.jsonl")

			cfg := experimentConfig(mode, serveExperiment(t, mode), path)
			if err := runConfigured(t.Context(), cfg); err != nil {
				t.Fatal(err)
			}

			records := readReport(t, path)
			if len(records) < 4 {
				t.Fatalf("expected start, measurement, sample and summary: %d records", len(records))
			}

			start := decodeRecord[startRecord](t, records[0])
			if start.Type != "run_start" || start.SchemaVersion != 1 || start.Settings.ShannonThreshold != 6.1 || start.Settings.Mode != mode {
				t.Fatalf("incorrect run metadata: %+v", start)
			}

			measurement := decodeRecord[reportHeader](t, records[1])
			if measurement.Type != "measurement_start" || measurement.Timestamp.Before(start.Timestamp) {
				t.Fatal("missing measurement boundary")
			}

			var previous sampleRecord

			for i, raw := range records[2 : len(records)-1] {
				sample := decodeRecord[sampleRecord](t, raw)
				if sample.Type != "sample" || sample.AnalysedSamples != uint64(i+1) || sample.SampleBytes != 64 || sample.FrameBytes != 256 {
					t.Fatalf("incorrect sampled prefix: %+v", sample)
				}

				if sample.Shannon != 6 || sample.ShannonAssessment != diag.ShannonWarn || sample.ShannonWarn != sample.AnalysedSamples || sample.ShannonOK != 0 {
					t.Fatalf("threshold changed the measured entropy or assessment: %+v", sample)
				}

				if sample.AnalysedBytes != sample.AnalysedSamples*64 || sample.ReceivedBytes != int64(sample.ReceivedFrames)*256 || sample.ReceivedFrames < sample.AnalysedSamples {
					t.Fatalf("received/analysed accounting differs: %+v", sample)
				}

				if sample.ReceivedFrames <= previous.ReceivedFrames || sample.ElapsedMS < previous.ElapsedMS || sample.AnalysisMS < 0 || sample.ReceiveWaitMS < 0 {
					t.Fatal("sample counters or timings moved backwards")
				}

				previous = sample
			}

			summary := decodeRecord[summaryRecord](t, records[len(records)-1])
			if summary.Type != "run_summary" || summary.Termination != "duration" || summary.Failed || !summary.MeasurementBegan {
				t.Fatalf("missing successful duration summary: %+v", summary)
			}

			if summary.AnalysedSamples != uint64(len(records)-3) || summary.AnalysedBytes != summary.AnalysedSamples*64 || summary.ReceivedBytes != int64(summary.ReceivedFrames)*256 || summary.ReceivedFrames < summary.AnalysedSamples {
				t.Fatalf("summary accounting differs: %+v", summary)
			}

			if summary.ElapsedMS < float64(cfg.Duration.Milliseconds()) || summary.ElapsedMS > 3000 || summary.ReceivedMiBPerSec <= 0 {
				t.Fatalf("duration/throughput incorrect: %+v", summary)
			}

			if err := privatefile.Check(path); err != nil {
				t.Fatalf("report permissions: %v", err)
			}
		})
	}
}

func TestOptionalServerMetricsAreReportedButNeverGateAcquisition(t *testing.T) {
	for _, metricsStatus := range []int{http.StatusOK, http.StatusNotFound} {
		t.Run(http.StatusText(metricsStatus), func(t *testing.T) {
			payload := bytes.Repeat([]byte{42}, 256)

			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, request *http.Request) {
				if request.URL.Path == "/metrics" {
					if metricsStatus != http.StatusOK {
						http.Error(w, "private listener unavailable", metricsStatus)

						return
					}

					w.Header().Set("Content-Type", "text/plain; version=0.0.4")
					_, _ = fmt.Fprint(w, "rng_ready 1\nrng_reseed_age_seconds 0.25\n")

					return
				}

				_, _ = w.Write(payload)
			}))
			defer server.Close()

			path := filepath.Join(t.TempDir(), "metrics.jsonl")
			cfg := experimentConfig(modePull, server.URL+"/random", path)
			cfg.ServerMetricsURL = server.URL + "/metrics"
			cfg.Duration = time.Second
			cfg.ReportPerformance = true

			if err := runConfigured(t.Context(), cfg); err != nil {
				t.Fatal(err)
			}

			records := readReport(t, path)
			start := decodeRecord[startRecord](t, records[0])

			if start.Settings.ServerMetricsURL != cfg.ServerMetricsURL {
				t.Fatalf("metrics configuration missing from report: %+v", start.Settings)
			}

			summary := decodeRecord[summaryRecord](t, records[len(records)-1])
			if summary.Failed || summary.ReceivedFrames == 0 || summary.ServerMetrics == nil {
				t.Fatalf("metrics observation changed acquisition: %+v", summary)
			}

			wantState := "ready"
			if metricsStatus != http.StatusOK {
				wantState = discoveryUnavailable
			}

			if summary.ServerMetrics.State != wantState {
				t.Fatalf("unexpected metrics state: %+v", summary.ServerMetrics)
			}
		})
	}
}

func TestPrivateCAMetricsTrustIsReportedWithoutDisclosingPath(t *testing.T) {
	metrics := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		_, _ = io.WriteString(w, "rng_ready 1\nrng_reseed_age_seconds 0.25\n")
	}))
	defer metrics.Close()

	caFile := filepath.Join(t.TempDir(), "operator-private-metrics-root.pem")

	certificate := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: metrics.Certificate().Raw})
	if err := os.WriteFile(caFile, certificate, 0o600); err != nil {
		t.Fatal(err)
	}

	payload := bytes.Repeat([]byte{42}, 256)

	acquisition := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write(payload)
	}))
	defer acquisition.Close()

	reportPath := filepath.Join(t.TempDir(), "private-metrics.jsonl")
	cfg := experimentConfig(modePull, acquisition.URL+"/random", reportPath)
	cfg.ServerMetricsURL = metrics.URL + "/metrics"
	cfg.ServerMetricsCAFile = caFile
	cfg.Duration = time.Second

	if err := runConfigured(t.Context(), cfg); err != nil {
		t.Fatal(err)
	}

	records := readReport(t, reportPath)

	start := decodeRecord[startRecord](t, records[0])
	if !start.Settings.ServerMetricsCAConfigured || start.Settings.ServerMetricsURL != cfg.ServerMetricsURL {
		t.Fatalf("private metrics trust configuration missing from report: %+v", start.Settings)
	}

	summary := decodeRecord[summaryRecord](t, records[len(records)-1])
	if summary.Failed || summary.ServerMetrics == nil || summary.ServerMetrics.State != "ready" {
		t.Fatalf("private CA metrics monitor did not become ready: %+v", summary)
	}

	contents, err := os.ReadFile(reportPath)
	if err != nil {
		t.Fatal(err)
	}

	if bytes.Contains(contents, []byte(caFile)) || bytes.Contains(contents, []byte(filepath.Base(caFile))) {
		t.Fatal("report disclosed the private metrics CA path")
	}
}

func TestDurationInterruptsPendingHTTPAndWSHandshake(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		<-r.Context().Done()
	}))
	defer server.Close()

	for _, mode := range []string{modePull, modeStream} {
		t.Run(mode, func(t *testing.T) {
			endpoint := server.URL
			if mode == modeStream {
				endpoint = "ws" + strings.TrimPrefix(server.URL, "http")
			}

			path := filepath.Join(t.TempDir(), "pending.jsonl")
			cfg := experimentConfig(mode, endpoint, path)

			cfg.Duration = 50 * time.Millisecond
			if err := runConfigured(t.Context(), cfg); err != nil {
				t.Fatal(err)
			}

			records := readReport(t, path)

			summary := decodeRecord[summaryRecord](t, records[len(records)-1])
			if len(records) != 3 || summary.Termination != "duration" || summary.ShannonAssessment != diag.ShannonNoSample || summary.ElapsedMS > 3000 {
				t.Fatalf("pending request was not cancelled with NO_SAMPLE: %+v", summary)
			}
		})
	}
}

// The report is still open. Only inspect complete JSONL records, never a
// partial write or a request that has not yet reached the analyser.
func reportHasAnalysedSample(path string) (bool, error) {
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return false, nil
	}

	if err != nil {
		return false, err
	}

	for {
		line, rest, complete := bytes.Cut(data, []byte{'\n'})
		if !complete {
			return false, nil
		}

		var sample sampleRecord
		if err := json.Unmarshal(line, &sample); err != nil {
			return false, err
		}

		if sample.Type == "sample" && sample.AnalysedSamples > 0 {
			return true, nil
		}

		data = rest
	}
}

func TestUnlimitedRunEndsWithInterruptSummary(t *testing.T) {
	path := filepath.Join(t.TempDir(), "interrupted.jsonl")
	cfg := experimentConfig(modePull, serveExperiment(t, modePull), path)
	cfg.Duration = 0
	cfg.Refresh = 100 * time.Millisecond // The first pull deliberately falls after the old 60 ms cutoff.

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- runConfigured(ctx, cfg) }()

	poll := time.NewTicker(10 * time.Millisecond)
	defer poll.Stop()

	watchdog := time.After(5 * time.Second)

	for {
		select {
		case err := <-done:
			t.Fatalf("unlimited client stopped before interruption (error: %v)", err)
		case <-watchdog:
			t.Error("timed out waiting for the first analysed sample")
		case <-poll.C:
			ready, err := reportHasAnalysedSample(path)
			if err != nil {
				t.Errorf("reading sample report: %v", err)
			} else if !ready {
				continue
			}
		}

		break
	}

	cancel()

	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("unlimited client did not stop after cancellation")
	}

	if t.Failed() {
		return
	}

	records := readReport(t, path)

	summary := decodeRecord[summaryRecord](t, records[len(records)-1])
	if summary.Type != "run_summary" {
		t.Fatal("missing final run_summary record")
	}

	if summary.Termination != "interrupted" || summary.Failed {
		t.Fatalf("expected a clean interruption, got termination=%q failed=%t", summary.Termination, summary.Failed)
	}

	if !summary.MeasurementBegan || summary.AnalysedSamples == 0 {
		t.Fatalf("summary lost the measured sample (measurement_began=%t analysed_samples=%d)", summary.MeasurementBegan, summary.AnalysedSamples)
	}
}

func TestReportCapturesTransportAndStartupFailures(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, "test transport failure", http.StatusServiceUnavailable)
	}))
	defer server.Close()

	for _, headless := range []bool{true, false} {
		path := filepath.Join(t.TempDir(), "failure.jsonl")
		cfg := experimentConfig(modePull, server.URL, path)

		cfg.Headless = headless
		cfg.Duration = 5 * time.Second // The injected HTTP failure, not a short run budget, must end this case.

		if err := runConfigured(t.Context(), cfg); err == nil {
			t.Fatal("transport failure returned success")
		}

		records := readReport(t, path)
		summary := decodeRecord[summaryRecord](t, records[len(records)-1])

		want := "startup_error"
		if headless {
			want = "transport_error"
		}

		if summary.Termination != want || !summary.Failed || summary.MeasurementBegan != headless || summary.ShannonAssessment != diag.ShannonNoSample {
			t.Fatalf("missing failure summary: %+v", summary)
		}
	}
}

func TestReportRefusesOverwriteAndRemovesURLSecrets(t *testing.T) {
	path := filepath.Join(t.TempDir(), "report.jsonl")

	report, err := openReport(path)
	if err != nil {
		t.Fatal(err)
	}

	cfg := experimentConfig(modePull, "", path)
	if err := report.start(t.Context(), cfg, "http://secret-user:secret-pass@localhost/data?token=secret-query#secret-fragment"); err != nil {
		t.Fatal(err)
	}

	if err := report.close(); err != nil {
		t.Fatal(err)
	}

	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}

	if strings.Contains(string(before), "secret-") {
		t.Fatalf("URL secrets leaked into report: %s", before)
	}

	start := decodeRecord[startRecord](t, readReport(t, path)[0])
	if start.Settings.Endpoint != "http://localhost/data" {
		t.Fatalf("incorrect sanitized endpoint: %s", start.Settings.Endpoint)
	}

	if err := runConfigured(t.Context(), cfg); err == nil || !errors.Is(err, os.ErrExist) {
		t.Fatalf("existing report accepted: %v", err)
	}

	after, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(before, after) {
		t.Fatal("previous report was changed")
	}
}

type failingReportWriter struct {
	cancel context.CancelFunc
}

func (w failingReportWriter) Write(_ []byte) (int, error) {
	w.cancel()

	return 0, io.ErrClosedPipe
}

func TestReportWriteFailureSurvivesConcurrentCancellation(t *testing.T) {
	endpoint := serveExperiment(t, modePull)
	cfg := experimentConfig(modePull, endpoint, "")
	cfg.Duration = 5 * time.Second // The injected report write cancels this run.

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	report := &runReport{encoder: json.NewEncoder(failingReportWriter{cancel: cancel})}
	m := monitorState{cfg: cfg, started: time.Now()}

	reason, err := runMonitor(ctx, &m, report, endpoint, "")
	if reason != "report_error" || !errors.Is(err, io.ErrClosedPipe) || ctx.Err() == nil {
		t.Fatalf("write failure was hidden by cancellation: reason=%s err=%v", reason, err)
	}
}

func TestReportCloseSurfacesFileErrors(t *testing.T) {
	report, err := openReport(filepath.Join(t.TempDir(), "closed.jsonl"))
	if err != nil {
		t.Fatal(err)
	}

	if err := report.file.Close(); err != nil {
		t.Fatal(err)
	}

	if err := report.close(); !errors.Is(err, os.ErrClosed) {
		t.Fatalf("sync/close failure was hidden: %v", err)
	}
}

func TestPreflightInterruptHasNoMeasuredSamples(t *testing.T) {
	path := filepath.Join(t.TempDir(), "preflight-interrupted.jsonl")
	cfg := experimentConfig(modePull, serveExperiment(t, modePull), path)
	cfg.Headless = false
	ctx, cancel := context.WithCancel(t.Context())
	cancel()

	if err := runConfigured(ctx, cfg); err != nil {
		t.Fatal(err)
	}

	records := readReport(t, path)

	summary := decodeRecord[summaryRecord](t, records[len(records)-1])
	if len(records) != 2 || summary.Termination != "interrupted" || summary.MeasurementBegan || summary.ElapsedMS != 0 || summary.AnalysedSamples != 0 {
		t.Fatalf("preflight was counted as measurement: %+v", summary)
	}
}

func TestHeadlessStdoutContainsOnlyJSONL(t *testing.T) {
	path := filepath.Join(t.TempDir(), "stdout.jsonl")

	out, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	defer out.Close()

	original := os.Stdout

	os.Stdout = out
	defer func() { os.Stdout = original }()

	cfg := experimentConfig(modePull, serveExperiment(t, modePull), "-")
	cfg.ShowWaterfall, cfg.ShowPreview, cfg.ShowGraph, cfg.ShowDashboard = true, true, true, true
	cfg.WaterfallMode, cfg.WaterfallColumns, cfg.WaterfallRows, cfg.Color = "rgb", 128, 32, "truecolor"
	cfg.Layout = "full"

	if runtime.GOOS == reportWindowsOS {
		// Windows rejects explicit unsupported displays before starting a run.
		// Keep exercising clean JSONL stdout with its supported plain controls.
		cfg.ShowWaterfall, cfg.WaterfallColumns, cfg.WaterfallRows = false, 0, 0
		cfg.WaterfallMode, cfg.Color, cfg.Layout = "byte", "auto", "compact"
	}

	cfg.Duration = 40 * time.Millisecond
	if err := runConfigured(t.Context(), cfg); err != nil {
		t.Fatal(err)
	}

	records := readReport(t, path)
	if decodeRecord[reportHeader](t, records[0]).Type != "run_start" || decodeRecord[reportHeader](t, records[len(records)-1]).Type != "run_summary" {
		t.Fatal("headless stdout is not a complete report")
	}

	settings := decodeRecord[startRecord](t, records[0]).Settings
	if settings.Waterfall != cfg.ShowWaterfall || settings.WaterfallMode != cfg.WaterfallMode || settings.WaterfallColumns != cfg.WaterfallColumns || settings.WaterfallRows != cfg.WaterfallRows || settings.Color != cfg.Color || settings.Layout != cfg.Layout {
		t.Fatalf("display settings missing from metadata: %+v", settings)
	}
}

func TestReportStdoutCancelsBlockedRecord(t *testing.T) {
	if runtime.GOOS != "linux" && runtime.GOOS != "darwin" && runtime.GOOS != reportWindowsOS {
		t.Skip("cancellable stdout pipe adapter")
	}

	reader, stdout, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	defer stdout.Close()

	saved := os.Stdout

	os.Stdout = stdout
	defer func() { os.Stdout = saved }()

	report, err := openReport("-")
	if err != nil {
		t.Fatal(err)
	}
	defer report.close()

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	// One byte confirms that encoding finished and the pipe contains part of
	// the record. Leave the rest unread to keep pressure on the writer.
	done := make(chan error, 1)
	go func() { done <- report.write(ctx, map[string]string{"data": strings.Repeat("x", 1<<20)}) }()

	// Closing the reader also releases a writer that fails to honor cancellation.
	watchdog := time.AfterFunc(10*time.Second, func() { _ = reader.Close() })
	defer watchdog.Stop()

	var first [1]byte

	_, readErr := io.ReadFull(reader, first[:])

	cancel()

	writeErr := <-done

	if readErr != nil || first[0] != '{' {
		t.Fatalf("read first byte of JSON report: %q, %v", first, readErr)
	}

	if !errors.Is(writeErr, context.Canceled) {
		t.Fatal("blocked report did not cancel:", writeErr)
	}

	if err := report.write(t.Context(), newReportHeader("run_summary")); !errors.Is(err, context.Canceled) {
		t.Fatal("failed report must not append after a partial record:", err)
	}

	if err := report.close(); err != nil {
		t.Fatal(err)
	}

	if err := stdout.Close(); err != nil {
		t.Fatal("report closed caller's stdout", err)
	}

	data, err := io.ReadAll(reader)
	if err != nil {
		t.Fatal(err)
	}

	if bytes.Contains(data, []byte{'\n'}) || bytes.Contains(data, []byte("run_summary")) {
		t.Fatalf("expected one incomplete JSONL record, received %d bytes", len(data)+1)
	}
}

func TestReportPreCanceledWriteDoesNotPoisonSummary(t *testing.T) {
	var buffer bytes.Buffer

	report := &runReport{encoder: json.NewEncoder(&buffer)}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()

	if err := report.write(ctx, newReportHeader("sample")); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}

	if err := report.write(t.Context(), newReportHeader("run_summary")); err != nil {
		t.Fatal(err)
	}

	if !bytes.Contains(buffer.Bytes(), []byte("run_summary")) || bytes.Contains(buffer.Bytes(), []byte("sample")) {
		t.Fatal(buffer.String())
	}
}

func TestPerformanceReportsRemainIndependentFromAnalysisAndRawPrefixes(t *testing.T) {
	cfg := experimentConfig(modePull, serveExperiment(t, modePull), filepath.Join(t.TempDir(), "progress.jsonl"))
	cfg.ReportPerformance = true
	cfg.AnalysisInterval = time.Hour

	cfg.Duration = 1200 * time.Millisecond
	if err := runConfigured(t.Context(), cfg); err != nil {
		t.Fatal(err)
	}

	var samples, updates int

	for _, raw := range readReport(t, cfg.ReportPath) {
		header := decodeRecord[reportHeader](t, raw)
		switch header.Type {
		case "sample":
			samples++
		case "performance":
			updates++

			record := decodeRecord[performanceRecord](t, raw)
			if record.AnalysedSamples != 1 || record.ReceivedFrames < 2 || record.AverageReceivedFPS <= 0 || bytes.Contains(raw, []byte("waterfall_prefix")) {
				t.Fatalf("performance report fabricated samples or bytes: %s", raw)
			}
		}
	}

	if samples != 1 || updates < 1 {
		t.Fatalf("samples=%d performance=%d", samples, updates)
	}
}
