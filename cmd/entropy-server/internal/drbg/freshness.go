package drbg

import (
	"errors"
	"fmt"
	"io"
	"time"
)

type ReseedFailurePolicy string

const (
	ReseedStop     ReseedFailurePolicy = "stop"
	ReseedContinue ReseedFailurePolicy = "continue"
	SeedFresh                          = "fresh"
	SeedFailed                         = "failed"
	SeedStale                          = "stale"
)

// ErrSeedUnavailable means the configured serving freshness policy denies output.
// It does not assert that old generator state is compromised.
var ErrSeedUnavailable = errors.New("generation paused: seed source failed or last successful seed is too old")

func ValidateReseedFailurePolicy(policy ReseedFailurePolicy) error {
	if policy != ReseedStop && policy != ReseedContinue {
		return fmt.Errorf("on-reseed-failure must be stop or continue, got %q", policy)
	}

	return nil
}

// ConfigureReseedPolicy sets serving policy before exposing the root to clients.
// Bare DRBG constructors retain their deterministic, unrestricted read behavior;
// the server explicitly selects stop by default. Children follow the serving root.
func (d *DRBG) ConfigureReseedPolicy(policy ReseedFailurePolicy, maxAge time.Duration) error {
	if err := ValidateReseedFailurePolicy(policy); err != nil {
		return err
	}

	if maxAge <= 0 {
		return errors.New("maximum reseed age must be positive")
	}

	d.mu.Lock()
	defer d.mu.Unlock()

	if d.closed {
		return io.ErrClosedPipe
	}

	d.failurePolicy = policy
	d.maxReseedAge = maxAge
	d.notifyGenerationLocked()

	return nil
}

// SeedState distinguishes a reported failure from age expiry (including a hung
// source). A failure remains unresolved until a successful reseed clears it.
func (meta Metadata) SeedState(maxAge time.Duration) string {
	switch {
	case meta.LastReseedError != "":
		return SeedFailed
	case meta.ReseedAge > maxAge:
		return SeedStale
	default:
		return SeedFresh
	}
}

// gateState is everything the serving decision depends on, published as one
// immutable value. A generator's mutable fields stay authoritative under mu;
// every writer republishes before it unlocks, so the snapshot only ever lags
// a writer that is still inside its critical section.
//
// Private generators and admission checks load the snapshot instead of taking
// a lock on the serving root. A denial therefore does not wait for reads that
// are already generating: it takes effect at their next chunk.
type gateState struct {
	closed   bool
	failed   bool // An unresolved reseed failure; cleared by a successful reseed.
	policy   ReseedFailurePolicy
	maxAge   time.Duration
	reseeded time.Time
	// changed is closed when a newer snapshot has been published. It is nil
	// for generators that never notify (see notifyGenerationLocked).
	changed chan struct{}
}

func (s *gateState) check(now time.Time, cpu *cpuBackend) error {
	if s.closed {
		return io.ErrClosedPipe
	}

	if cpu != nil && cpu.failed.Load() {
		return ErrCPUBackendFailed
	}

	if s.policy == ReseedStop && (s.failed || now.Sub(s.reseeded) > s.maxAge) {
		return ErrSeedUnavailable
	}

	return nil
}

// gateLocked requires d.mu for reading or writing.
func (d *DRBG) gateLocked() gateState {
	return gateState{
		closed: d.closed, failed: d.lastReseedError != "",
		policy: d.failurePolicy, maxAge: d.maxReseedAge,
		reseeded: d.Reseeded, changed: d.generationChanged,
	}
}

// published returns the current snapshot without blocking. Constructors
// return a DRBG by value and cannot publish, so a generator that no writer
// has touched yet publishes its initial state on first use; only that first
// call takes d.mu. Callers must not hold d.mu.
func (d *DRBG) published() *gateState {
	if state := d.gate.Load(); state != nil {
		return state
	}

	d.mu.RLock()
	defer d.mu.RUnlock()

	// Writers are excluded, so every concurrent first use builds the same
	// state and it does not matter whose snapshot is kept.
	state := d.gateLocked()
	d.gate.CompareAndSwap(nil, &state)

	return d.gate.Load()
}

// CheckGeneration is an admission check, not a reservation. Every Read
// repeats the check before each chunk, independently of HTTP routing. It
// reads the published snapshot and never waits for a reseed or a read.
func (d *DRBG) CheckGeneration() error {
	return d.published().check(time.Now(), d.cpu)
}

// WatchGeneration returns a change notification, the freshness deadline and
// the current decision from one snapshot. A zero deadline disables the age
// timer. No lock is involved, so stale gating still works when a reseed read
// blocks indefinitely.
func (d *DRBG) WatchGeneration() (<-chan struct{}, time.Time, error) {
	state := d.published()

	var deadline time.Time
	if state.policy == ReseedStop {
		deadline = state.reseeded.Add(state.maxAge)
	}

	return state.changed, deadline, state.check(time.Now(), d.cpu)
}

// generationErrorLocked evaluates this generator's own fields under d.mu.
func (d *DRBG) generationErrorLocked(now time.Time) error {
	state := d.gateLocked()

	return state.check(now, d.cpu)
}

// notifyGenerationLocked requires d.mu for writing; every change to a field
// that gateLocked reads must end with it. The new snapshot is published
// before the previous one's watchers are woken, so a woken watcher never
// re-reads the state that woke it.
func (d *DRBG) notifyGenerationLocked() {
	previous := d.generationChanged
	d.generationChanged = nil

	// Only serving roots configured with a freshness policy need notifications.
	if d.maxReseedAge > 0 || d.cpu != nil {
		d.generationChanged = make(chan struct{})
	}

	state := d.gateLocked()
	d.gate.Store(&state)

	if previous != nil {
		close(previous)
	}
}

func (d *DRBG) servingRoot() *DRBG {
	if d.freshnessRoot != nil {
		return d.freshnessRoot
	}

	return d
}
