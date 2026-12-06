package main

import (
	"context"
	"errors"
	"io"
	"os"
	"sync"
	"time"
)

// The single reseed loop owns begin/finish; concurrent HTTP scrapes only take
// snapshots. Keeping monotonic time here avoids clock jumps and exposing paths.
type reseedReadMonitor struct {
	mu       sync.Mutex
	started  time.Time
	timeouts uint64
}

type reseedReadSnapshot struct {
	active   bool
	elapsed  time.Duration
	timeouts uint64
}

func (m *reseedReadMonitor) begin() {
	if m == nil {
		return
	}

	m.mu.Lock()
	m.started = time.Now()
	m.mu.Unlock()
}

func (m *reseedReadMonitor) finish(err error) {
	if m == nil {
		return
	}

	m.mu.Lock()
	m.started = time.Time{}

	if isSeedReadTimeout(err) {
		m.timeouts++
	}

	m.mu.Unlock()
}

func (m *reseedReadMonitor) snapshot() reseedReadSnapshot {
	if m == nil {
		return reseedReadSnapshot{}
	}

	m.mu.Lock()
	defer m.mu.Unlock()

	snapshot := reseedReadSnapshot{active: !m.started.IsZero(), timeouts: m.timeouts}
	if snapshot.active {
		snapshot.elapsed = time.Since(m.started)
	}

	return snapshot
}

func isSeedReadTimeout(err error) bool {
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, os.ErrDeadlineExceeded) {
		return true
	}

	var timeout interface{ Timeout() bool }

	return errors.As(err, &timeout) && timeout.Timeout()
}

var errSeedReadFailed = errors.New("entropy source read failed")

// Driver error text may contain a filesystem path, hardware identity, or
// supplied string. Retain details for the operator log, not a public scrape.
func publicSeedReadError(err error) error {
	if isSeedReadTimeout(err) {
		return context.DeadlineExceeded
	}

	for _, known := range []error{io.EOF, io.ErrUnexpectedEOF, io.ErrNoProgress} {
		if errors.Is(err, known) {
			return known
		}
	}

	return errSeedReadFailed
}
