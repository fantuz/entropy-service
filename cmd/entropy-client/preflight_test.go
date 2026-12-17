package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/terminal"
)

func TestPreflightRedactsEndpointsAndWarnsOnFrameMismatch(t *testing.T) {
	cfg := experimentConfig(modePull, "", "")

	var out strings.Builder
	printPreflight(&out, cfg, "https://user:secret@example.test/bytes?token=private#fragment", "wss://example.test/stream?key=hidden", []byte{1, 2}, terminal.Profile{})

	text := out.String()
	for _, secret := range []string{"user", "secret", "token", "private", "fragment", "hidden", "key="} {
		if strings.Contains(text, secret) {
			t.Fatalf("disclosed %q: %s", secret, text)
		}
	}

	if !strings.Contains(text, "https://example.test/bytes") || !strings.Contains(text, "[WARN] 2 / 256 requested bytes") {
		t.Fatal(text)
	}
}

func TestPreflightSharesConfiguredPullTimeout(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		timer := time.NewTimer(100 * time.Millisecond)
		defer timer.Stop()

		select {
		case <-r.Context().Done():
			return
		case <-timer.C:
			_, _ = w.Write([]byte("data"))
		}
	}))
	defer server.Close()

	cfg := experimentConfig(modePull, "", "")
	cfg.Slice = 4

	cfg.RequestTimeout = 20 * time.Millisecond
	if got, err := fetchPreflightSample(t.Context(), cfg, server.URL, ""); got != nil || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("short preflight budget should fail: got %q, %v", got, err)
	}

	cfg.RequestTimeout = 2 * time.Second
	if got, err := fetchPreflightSample(t.Context(), cfg, server.URL, ""); string(got) != "data" || err != nil {
		t.Fatalf("longer preflight budget should succeed: got %q, %v", got, err)
	}
}

func TestPreflightReportsPrivateMetricsTrustWithoutPath(t *testing.T) {
	cfg := experimentConfig(modePull, "", "")
	cfg.ServerMetricsURL = "https://metrics.example.test/metrics"
	cfg.ServerMetricsCAFile = "/do-not-print/metrics-root.pem"

	var out strings.Builder
	printPreflight(&out, cfg, "https://example.test/random", "wss://example.test/stream", []byte{1}, terminal.Profile{})

	text := out.String()
	if !strings.Contains(text, "system trust + configured CA certificate") || strings.Contains(text, "do-not-print") || strings.Contains(text, "metrics-root.pem") {
		t.Fatalf("unsafe metrics trust summary: %s", text)
	}
}
