package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestSeedOperationErrorPreservesCauseAndEscapesDetails(t *testing.T) {
	diagnostics := seedDiagnostics{requested: "/dev/missing\nrequested"}
	cause := errors.New("open failed\nsecond line")
	err := diagnostics.failure("open entropy source", cause, 0)

	if !errors.Is(err, cause) || strings.ContainsAny(err.Error(), "\r\n") {
		t.Fatalf("unsafe or unwrapped startup failure %q", err)
	}

	for _, field := range []string{`requested="/dev/missing\nrequested"`, `active="(none)"`, "fallback=false", `error="open failed\nsecond line"`} {
		if !strings.Contains(err.Error(), field) {
			t.Errorf("missing %q in %q", field, err)
		}
	}
}

func TestReseedFailureDetailsStayInOperatorLog(t *testing.T) {
	d := observableTestDRBG(t)
	ctx, cancel := context.WithCancel(t.Context())

	src := &scriptedReseedSource{done: ctx.Done(), steps: make(chan reseedStep, 2)}
	diagnostics := seedDiagnostics{requested: "/example/operator-choice", active: "fixture-provider", opened: io.NopCloser(src)}
	done := make(chan struct{})

	var output bytes.Buffer

	previous := log.Writer()

	log.SetOutput(&output)
	t.Cleanup(func() { log.SetOutput(previous) })

	go func() {
		defer close(done)

		reseedLoop(ctx, src, 1, 32, diagnostics, d)
	}()

	t.Cleanup(func() { cancel(); <-done })

	src.steps <- reseedStep{err: io.ErrUnexpectedEOF}

	waitForReseedState(t, func() bool { return d.GetMetadata().ReseedFailuresTotal == 1 })
	cancel()
	<-done

	for _, want := range []string{
		"reseed entropy read failed", diagnostics.requested, diagnostics.active,
		"fallback=true", "bytes_requested=32", io.ErrUnexpectedEOF.Error(),
	} {
		if !strings.Contains(output.String(), want) {
			t.Errorf("missing %q in %q", want, output.String())
		}
	}

	response := httptest.NewRecorder()
	healthHandler(d, 0).ServeHTTP(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/ready", nil))

	if response.Code != http.StatusServiceUnavailable || !strings.Contains(response.Body.String(), `"last_reseed_error":"unexpected EOF"`) {
		t.Fatalf("missing public failure status and cause: %d %s", response.Code, response.Body.String())
	}

	for _, sensitive := range []string{diagnostics.requested, diagnostics.active, "bytes_requested", "kernel_pool"} {
		if strings.Contains(response.Body.String(), sensitive) {
			t.Errorf("readiness exposes operator detail %q", sensitive)
		}
	}
}
