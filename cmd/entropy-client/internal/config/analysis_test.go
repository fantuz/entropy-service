package config

import (
	"strings"
	"testing"
	"time"
)

func TestAnalysisLimits(t *testing.T) {
	for _, cfg := range []Config{
		{ReportPerformance: true, DisplayInterval: time.Second},
		{AnalysisBytes: -1, DisplayInterval: time.Second},
		{AnalysisBytes: 1<<25 + 1, DisplayInterval: time.Second},
		{AnalysisInterval: -1, DisplayInterval: time.Second},
		{DisplayInterval: 0},
	} {
		if cfg.ValidateAnalysis() == nil {
			t.Fatalf("invalid configuration accepted: %+v", cfg)
		}
	}

	for _, limit := range []int{0, 1, 1 << 25} {
		cfg := Config{AnalysisBytes: limit, DisplayInterval: time.Millisecond}
		if err := cfg.ValidateAnalysis(); err != nil {
			t.Fatal(err)
		}
	}
}

func TestServerMetricsURLIsExplicitAndCanonical(t *testing.T) {
	for _, endpoint := range []string{
		"",
		"http://127.0.0.1:6061/metrics",
		"https://[::1]:9443/metrics",
		"https://metrics.example.test/entropy/metrics",
		"http://127.0.0.1/metrics/",
	} {
		cfg := Config{ServerMetricsURL: endpoint, DisplayInterval: time.Second}
		if err := cfg.ValidateAnalysis(); err != nil {
			t.Fatalf("valid endpoint %q rejected: %v", endpoint, err)
		}
	}

	for _, endpoint := range []string{
		"127.0.0.1:6061/metrics",
		"ftp://127.0.0.1/metrics",
		"http://user:secret@127.0.0.1/metrics",
		"http://127.0.0.1/metrics?format=text",
		"http://127.0.0.1/metrics?",
		"http://127.0.0.1/metrics#fragment",
		"http://127.0.0.1/metrics#",
		"http://127.0.0.1/ready",
		"http://127.0.0.1/%6detrics",
		"http://127.0.0.1:bad/metrics",
		"http://127.0.0.1:99999/metrics",
		"http://127.0.0.1/metrics\nignored",
		strings.Repeat("x", 2049),
	} {
		cfg := Config{ServerMetricsURL: endpoint, DisplayInterval: time.Second}
		if err := cfg.ValidateAnalysis(); err == nil {
			t.Fatalf("invalid endpoint accepted: %q", endpoint)
		}
	}
}

func TestServerMetricsCARequiresExplicitHTTPSMetrics(t *testing.T) {
	valid := Config{
		ServerMetricsURL:    "https://metrics.example.test/metrics",
		ServerMetricsCAFile: "private CA.pem",
		DisplayInterval:     time.Second,
	}
	if err := valid.ValidateAnalysis(); err != nil {
		t.Fatalf("valid private metrics CA rejected: %v", err)
	}

	for _, cfg := range []Config{
		{ServerMetricsCAFile: "ca.pem", DisplayInterval: time.Second},
		{ServerMetricsURL: "http://127.0.0.1:6061/metrics", ServerMetricsCAFile: "ca.pem", DisplayInterval: time.Second},
		{ServerMetricsURL: "https://127.0.0.1:6061/metrics", ServerMetricsCAFile: "bad\x00path", DisplayInterval: time.Second},
		{ServerMetricsURL: "https://127.0.0.1:6061/metrics", ServerMetricsCAFile: strings.Repeat("x", 4097), DisplayInterval: time.Second},
	} {
		if err := cfg.ValidateAnalysis(); err == nil {
			t.Fatalf("invalid private metrics CA accepted: %+v", cfg)
		}
	}
}

func TestAdaptivePacingAndCapabilityFlagsAreExplicit(t *testing.T) {
	cfg, err := parseConfig([]string{"-mode=http", "-adaptive", "-refresh=50ms", "-adaptive-max-interval=2s", "-capabilities=required"}, nil)
	if err != nil || cfg.ValidateAnalysis() != nil {
		t.Fatal("valid pull pacing rejected", err)
	}

	for _, change := range []func(){
		func() { cfg.Mode = "push" },
		func() { cfg.AdaptiveMaxInterval = time.Millisecond },
		func() { cfg.AdaptiveMaxInterval = 2 * time.Minute },
		func() { cfg.Capabilities = "guess" },
	} {
		saved := *cfg

		change()

		if cfg.ValidateAnalysis() == nil {
			t.Fatal("invalid adaptive/discovery configuration accepted")
		}

		*cfg = saved
	}
}
