package listener

import (
	"errors"
	"io"
	"net"
	"runtime"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

type queuedListener struct {
	connections chan net.Conn
	accepting   chan struct{}
	closed      chan struct{}
	closeOnce   sync.Once
}

func newQueuedListener() *queuedListener {
	return &queuedListener{
		connections: make(chan net.Conn, 128),
		accepting:   make(chan struct{}, 128),
		closed:      make(chan struct{}),
	}
}

func (l *queuedListener) Accept() (net.Conn, error) {
	select {
	case l.accepting <- struct{}{}:
	default:
	}

	select {
	case <-l.closed:
		return nil, net.ErrClosed
	default:
	}

	select {
	case connection := <-l.connections:
		return connection, nil
	case <-l.closed:
		return nil, net.ErrClosed
	}
}

func (l *queuedListener) Close() error {
	l.closeOnce.Do(func() { close(l.closed) })

	return nil
}

func (*queuedListener) Addr() net.Addr { return queuedAddr("queued") }

type queuedAddr string

func (a queuedAddr) Network() string { return "test" }
func (a queuedAddr) String() string  { return string(a) }

type connectionResult struct {
	connection net.Conn
	err        error
}

func acceptAsync(listener net.Listener) <-chan connectionResult {
	result := make(chan connectionResult, 1)

	go func() {
		connection, err := listener.Accept()
		result <- connectionResult{connection: connection, err: err}
	}()

	return result
}

func queuedPipe(t *testing.T, listener *queuedListener) net.Conn {
	t.Helper()

	server, client := net.Pipe()
	listener.connections <- server

	t.Cleanup(func() { _ = client.Close() })

	return client
}

func waitAccept(t *testing.T, result <-chan connectionResult) connectionResult {
	t.Helper()

	select {
	case accepted := <-result:
		return accepted
	case <-time.After(time.Second):
		t.Fatal("listener did not finish Accept")

		return connectionResult{}
	}
}

func waitPeerClose(t *testing.T, connection net.Conn) {
	t.Helper()

	if err := connection.SetReadDeadline(time.Now().Add(time.Second)); err != nil {
		// net.Pipe reports io.ErrClosedPipe when the peer won the race and
		// closed before the deadline was installed. That is the condition this
		// helper is waiting to observe, not a test failure.
		if errors.Is(err, io.ErrClosedPipe) {
			return
		}

		t.Fatal(err)
	}

	var data [1]byte

	_, err := connection.Read(data[:])
	if err == nil {
		t.Fatal("over-limit connection remained open")
	}

	var networkError net.Error
	if errors.As(err, &networkError) && networkError.Timeout() {
		t.Fatal("timed out waiting for over-limit connection to close")
	}
}

func TestSharedConnectionBudgetDoesNotReserveForIdleListener(t *testing.T) {
	budget := NewConnectionBudget(2)
	busyRaw, idleRaw := newQueuedListener(), newQueuedListener()
	busy := LimitConnections(busyRaw, budget)
	idle := LimitConnections(idleRaw, budget)

	idleResult := acceptAsync(idle)

	select {
	case <-idleRaw.accepting:
	case <-time.After(time.Second):
		t.Fatal("idle listener did not enter its underlying Accept")
	}

	firstClient := queuedPipe(t, busyRaw)

	first, err := busy.Accept()
	if err != nil {
		t.Fatal(err)
	}

	secondClient := queuedPipe(t, busyRaw)

	second, err := busy.Accept()
	if err != nil {
		t.Fatal(err)
	}

	if got := budget.Snapshot(); got != (ConnectionSnapshot{Active: 2, Limit: 2, Peak: 2}) {
		t.Fatalf("idle listener reserved shared capacity: %+v", got)
	}

	if busy.Addr().String() != busyRaw.Addr().String() {
		t.Fatal("limited listener did not preserve its address")
	}

	for _, connection := range []net.Conn{first, second, firstClient, secondClient} {
		_ = connection.Close()
	}

	if got := budget.Snapshot(); got.Active != 0 || got.Peak != 2 {
		t.Fatalf("connections were not released: %+v", got)
	}

	if err := idle.Close(); err != nil {
		t.Fatal(err)
	}

	if accepted := waitAccept(t, idleResult); !errors.Is(accepted.err, net.ErrClosed) || accepted.connection != nil {
		t.Fatalf("idle listener did not stop cleanly: %+v", accepted)
	}

	if err := busy.Close(); err != nil {
		t.Fatal(err)
	}
}

func TestConnectionBudgetRejectsThenParksUntilRelease(t *testing.T) {
	budget := NewConnectionBudget(1)
	raw := newQueuedListener()
	limited := LimitConnections(raw, budget)

	firstClient := queuedPipe(t, raw)

	first, err := limited.Accept()
	if err != nil {
		t.Fatal(err)
	}

	overflowClient := queuedPipe(t, raw)
	nextResult := acceptAsync(limited)

	waitPeerClose(t, overflowClient)

	select {
	case result := <-nextResult:
		if result.connection != nil {
			_ = result.connection.Close()
		}

		t.Fatalf("over-limit Accept returned instead of parking: %v", result.err)
	default:
	}

	recoveredClient := queuedPipe(t, raw)
	if queued := len(raw.connections); queued != 1 {
		t.Fatalf("parked listener consumed another connection: queued=%d", queued)
	}

	if got := budget.Snapshot(); got != (ConnectionSnapshot{Active: 1, Limit: 1, Peak: 1, Rejected: 1}) {
		t.Fatalf("unexpected saturated snapshot: %+v", got)
	}

	if err := first.Close(); err != nil {
		t.Fatal(err)
	}

	recovered := waitAccept(t, nextResult)
	if recovered.err != nil || recovered.connection == nil {
		t.Fatalf("listener did not recover after release: %+v", recovered)
	}

	if got := budget.Snapshot(); got != (ConnectionSnapshot{Active: 1, Limit: 1, Peak: 1, Rejected: 1}) {
		t.Fatalf("unexpected recovered snapshot: %+v", got)
	}

	if err := recovered.connection.Close(); err != nil {
		t.Fatal(err)
	}

	// Closing either side again must not return the budget twice.
	_ = recovered.connection.Close()
	_ = firstClient.Close()
	_ = recoveredClient.Close()

	if got := budget.Snapshot(); got.Active != 0 || got.Peak != 1 || got.Rejected != 1 {
		t.Fatalf("connection close accounting was not idempotent: %+v", got)
	}

	if err := limited.Close(); err != nil {
		t.Fatal(err)
	}
}

func TestLimitedListenerCloseUnblocksSaturatedAccept(t *testing.T) {
	budget := NewConnectionBudget(1)
	raw := newQueuedListener()
	limited := LimitConnections(raw, budget)

	firstClient := queuedPipe(t, raw)

	first, err := limited.Accept()
	if err != nil {
		t.Fatal(err)
	}

	overflowClient := queuedPipe(t, raw)
	blocked := acceptAsync(limited)

	waitPeerClose(t, overflowClient)

	if err := limited.Close(); err != nil {
		t.Fatal(err)
	}

	if err := limited.Close(); err != nil {
		t.Fatalf("repeated listener close changed its result: %v", err)
	}

	result := waitAccept(t, blocked)
	if result.connection != nil || !errors.Is(result.err, net.ErrClosed) {
		t.Fatalf("closing a saturated listener returned %+v", result)
	}

	if got := budget.Snapshot(); got.Active != 1 || got.Rejected != 1 {
		t.Fatalf("listener close incorrectly released an accepted connection: %+v", got)
	}

	_ = first.Close()
	_ = firstClient.Close()

	if got := budget.Snapshot(); got.Active != 0 {
		t.Fatalf("accepted connection did not release after listener close: %+v", got)
	}
}

func TestConnectionBudgetConcurrentCeiling(t *testing.T) {
	const (
		limit   = 4
		workers = 64
	)

	budget := NewConnectionBudget(limit)
	start := make(chan struct{})

	var (
		completed sync.WaitGroup
		observed  atomic.Int64
	)

	completed.Add(workers)

	for range workers {
		go func() {
			defer completed.Done()

			<-start

			for {
				admitted, changed := budget.tryAcquire()
				if admitted {
					break
				}

				<-changed
				budget.stopWaiting(changed)
			}

			active := int64(budget.Snapshot().Active)
			for peak := observed.Load(); active > peak && !observed.CompareAndSwap(peak, active); peak = observed.Load() {
			}

			runtime.Gosched()
			budget.release()
		}()
	}

	close(start)

	done := make(chan struct{})

	go func() {
		completed.Wait()
		close(done)
	}()

	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("concurrent budget users did not complete")
	}

	snapshot := budget.Snapshot()
	if snapshot.Active != 0 || snapshot.Peak > limit || observed.Load() > limit {
		t.Fatalf("concurrent use exceeded the ceiling: snapshot=%+v observed=%d", snapshot, observed.Load())
	}
}

func TestConnectionBudgetRejectsInvalidConstruction(t *testing.T) {
	for _, test := range []struct {
		name string
		call func()
	}{
		{"zero budget", func() { NewConnectionBudget(0) }},
		{"nil listener", func() { LimitConnections(nil, NewConnectionBudget(1)) }},
		{"nil budget", func() { LimitConnections(newQueuedListener(), nil) }},
	} {
		t.Run(test.name, func(t *testing.T) {
			defer func() {
				if recover() == nil {
					t.Fatal("invalid construction did not panic")
				}
			}()

			test.call()
		})
	}
}
