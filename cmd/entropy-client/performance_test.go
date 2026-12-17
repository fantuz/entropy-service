package main

import (
	"bytes"
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/client"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/config"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/servermetrics"
)

func TestAdaptiveControllerBoundsHysteresisAndRecovery(t *testing.T) {
	cfg := &config.Config{Refresh: 10 * time.Millisecond, AdaptiveMaxInterval: 100 * time.Millisecond}
	p := newAcquisitionPacing(cfg)
	p.observe(200 * time.Millisecond)

	if got := time.Duration(p.interval.Load()); got != cfg.AdaptiveMaxInterval {
		t.Fatal("did not respect adaptive ceiling", got)
	}

	for range 4 {
		p.observe(time.Millisecond)
	}

	if time.Duration(p.interval.Load()) < 80*time.Millisecond {
		t.Fatal("recovered too abruptly")
	}

	for range 1200 {
		p.observe(time.Millisecond)
	}

	if got := time.Duration(p.interval.Load()); got != cfg.Refresh {
		t.Fatal("did not recover to requested cadence", got)
	}

	p.observe(time.Duration(1<<63 - 1))

	if got := time.Duration(p.interval.Load()); got < cfg.Refresh || got > cfg.AdaptiveMaxInterval {
		t.Fatal("duration overflow escaped pacing bounds")
	}
}

func TestAdaptiveControllerBackoffAndRecoverySteps(t *testing.T) {
	p := newAcquisitionPacing(&config.Config{Refresh: 100 * time.Millisecond, AdaptiveMaxInterval: time.Second})
	p.observe(100 * time.Millisecond)

	if got := time.Duration(p.interval.Load()); got != 133*time.Millisecond {
		t.Fatalf("expected 33%% backoff, got %s", got)
	}

	// A larger demand must be handled immediately rather than requiring many
	// percentage steps; the independent ceiling still bounds the result.
	p.observe(time.Second)

	if got := time.Duration(p.interval.Load()); got != 350*time.Millisecond {
		t.Fatalf("did not jump to measured demand with headroom: %s", got)
	}

	p.interval.Store(int64(800 * time.Millisecond))

	p.smoothed = 100 * time.Millisecond
	for range 7 {
		p.observe(100 * time.Millisecond)
	}

	if got := time.Duration(p.interval.Load()); got != 800*time.Millisecond {
		t.Fatalf("recovered without eight healthy observations: %s", got)
	}

	p.observe(100 * time.Millisecond)

	if got := time.Duration(p.interval.Load()); got != 400*time.Millisecond {
		t.Fatalf("expected 50%% interval recovery, got %s", got)
	}

	for range 16 {
		p.observe(100 * time.Millisecond)
	}

	if got := time.Duration(p.interval.Load()); got != 125*time.Millisecond {
		t.Fatalf("recovery went below measured demand or did not converge: %s", got)
	}
}

func TestPerformanceRatesUseAllFramesAndMeasuredDuration(t *testing.T) {
	began := time.Now()
	cfg := &config.Config{Refresh: 100 * time.Millisecond, Slice: 1 << 20}
	m := monitorState{cfg: cfg, started: began, frames: 10}

	p := m.performance(began.Add(2 * time.Second))
	if p.RequestedFPS != 10 || p.AverageReceivedFPS != 5 || p.PacingStatus != "below target" || p.RequestedMiBPerSecond != 10 {
		t.Fatalf("misleading acquisition rates: %+v", p)
	}
}

func TestPerformanceTextReportsConfiguredServerMetrics(t *testing.T) {
	metrics, err := servermetrics.New("http://127.0.0.1:6061/metrics")
	if err != nil {
		t.Fatal(err)
	}

	m := monitorState{
		cfg:           &config.Config{Refresh: time.Second},
		started:       time.Now(),
		serverMetrics: metrics,
	}
	if text := m.performanceText(); !strings.Contains(text, "Server metrics") || !strings.Contains(text, "CHECKING") {
		t.Fatalf("configured metrics state missing from performance view: %q", text)
	}
}

func TestAdaptivePullPacesSlowResponsesAndPreservesBytesAndPolicy(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("bytes") != "256" {
			t.Error("adaptive mode changed payload")
		}

		select {
		case <-r.Context().Done():
			return
		case <-time.After(20 * time.Millisecond):
		}

		_, _ = w.Write(bytes.Repeat([]byte{42}, 256))
	}))
	defer server.Close()

	cfg := experimentConfig(modePull, server.URL, filepath.Join(t.TempDir(), "adaptive.jsonl"))
	cfg.Adaptive = true
	cfg.AdaptiveMaxInterval = 100 * time.Millisecond
	cfg.Duration = 350 * time.Millisecond
	cfg.AnalysisBytes = 0

	cfg.AnalysisInterval = 0
	if err := runConfigured(t.Context(), cfg); err != nil {
		t.Fatal(err)
	}

	records := readReport(t, cfg.ReportPath)

	end := decodeRecord[summaryRecord](t, records[len(records)-1])
	if end.Failed || end.ReceivedFrames < 3 || end.AnalysedSamples != end.ReceivedFrames || end.AnalysedBytes != uint64(end.ReceivedBytes) || end.EffectiveIntervalMS <= float64(cfg.Refresh.Milliseconds()) || end.EffectiveIntervalMS > 100 {
		t.Fatalf("adaptive acquisition changed analysis or pacing limits: %+v", end)
	}
}

func TestAdaptiveFailureRemainsFailureAndCancelInterruptsLongPacing(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, "generation paused", http.StatusServiceUnavailable)
	}))
	defer server.Close()

	cfg := experimentConfig(modePull, server.URL, "")
	cfg.Adaptive = true

	cfg.AdaptiveMaxInterval = time.Second
	if err := runConfigured(t.Context(), cfg); err == nil || !strings.Contains(err.Error(), "503") {
		t.Fatal("adaptive mode suppressed a generation failure")
	}

	cfg.Refresh = time.Second
	ctx, cancel := context.WithCancel(t.Context())

	done := make(chan error, 1)
	go func() {
		done <- pullFramesWithPacing(ctx, cfg, server.URL, make(chan client.StreamFrame, 1), newAcquisitionPacing(cfg))
	}()

	time.Sleep(25 * time.Millisecond)
	cancel()

	select {
	case err := <-done:
		if err == nil {
			t.Fatal("adaptive pacing ignored cancellation")
		}
	case <-time.After(time.Second):
		t.Fatal("adaptive wait blocked cancellation")
	}
}

func TestConfiguredPullTimeoutAndCancellation(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		time.Sleep(80 * time.Millisecond)

		_, _ = w.Write(bytes.Repeat([]byte{1}, 64))
	}))
	defer server.Close()

	cfg := &config.Config{Refresh: time.Millisecond, Slice: 64, RequestTimeout: 20 * time.Millisecond}

	frames := make(chan client.StreamFrame, 1)
	if err := pullFramesWithPacing(t.Context(), cfg, server.URL, frames, nil); err == nil || !strings.Contains(err.Error(), "deadline exceeded") {
		t.Fatalf("short request budget did not fail: %v", err)
	}

	cfg.RequestTimeout = time.Second

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- pullFramesWithPacing(ctx, cfg, server.URL, frames, nil) }()

	select {
	case frame := <-frames:
		if len(frame.Data) != 64 {
			t.Fatalf("configured timeout changed payload: %d", len(frame.Data))
		}
	case <-time.After(2 * time.Second):
		t.Fatal("larger explicit budget did not permit the response")
	}

	cancel()

	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("larger request budget delayed cancellation")
	}
}

func TestHeadlessPullCancellationUnblocksBlockedSend(t *testing.T) {
	const size = 64 << 10

	served := make(chan struct{}, 1)

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Length", "65536")
		_, _ = w.Write(bytes.Repeat([]byte{7}, size))

		select {
		case served <- struct{}{}:
		default:
		}
	}))
	defer server.Close()

	cfg := &config.Config{Headless: true, Refresh: time.Millisecond, Slice: size, RequestTimeout: time.Second}

	frames := make(chan client.StreamFrame, 1)
	frames <- client.StreamFrame{Data: []byte{1}}

	ctx, cancel := context.WithCancel(t.Context())

	done := make(chan error, 1)

	go func() { done <- pullFramesWithPacing(ctx, cfg, server.URL, frames, nil) }()

	select {
	case <-served:
	case <-time.After(time.Second):
		t.Fatal("pull request did not complete")
	}

	cancel()

	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("blocked send returned %v, want cancellation", err)
		}
	case <-time.After(time.Second):
		t.Fatal("blocked frame send ignored cancellation")
	}
}
