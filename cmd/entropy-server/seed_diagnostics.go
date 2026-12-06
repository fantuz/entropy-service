package main

import (
	"fmt"
	"io"
	"time"
)

// Startup and the single reseed worker use these diagnostics in sequence.
// Never attach operator details to the error recorded in public readiness.
type seedDiagnostics struct {
	requested string
	active    string
	opened    io.ReadCloser
	lastProbe time.Time
	reads     *reseedReadMonitor
}

type seedOperationError struct {
	description string
	cause       error
}

func (e seedOperationError) Error() string {
	return fmt.Sprintf("%s error=%q", e.description, e.cause.Error())
}

func (e seedOperationError) Unwrap() error { return e.cause }

func (s *seedDiagnostics) failure(operation string, cause error, bytesRequested int) error {
	active := s.active
	if s.opened == nil {
		active = "(none)"
	}

	fallback := s.opened != nil && s.requested != "" && s.requested != s.active
	detail := fmt.Sprintf("%s: requested=%q active=%q fallback=%t", operation, s.requested, active, fallback)

	if bytesRequested > 0 {
		detail += fmt.Sprintf(" bytes_requested=%d", bytesRequested)
	}

	// Repeated failures may be milliseconds apart. Bound diagnostics I/O even
	// when the operator has configured a short retry interval.
	if time.Since(s.lastProbe) >= time.Minute {
		s.lastProbe = time.Now()
		detail += kernelSeedStats(s.opened)
	}

	return seedOperationError{description: detail, cause: cause}
}
