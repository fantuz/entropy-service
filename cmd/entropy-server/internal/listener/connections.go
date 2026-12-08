package listener

import (
	"net"
	"sync"
)

// ConnectionBudget bounds accepted connections shared by one or more
// listeners. Accounting starts after the operating system accepts a socket and
// ends when that connection is closed, including TLS handshakes, keep-alive and
// hijacked connections.
//
// Use NewConnectionBudget to construct a budget. The zero value is not valid.
type ConnectionBudget struct {
	mu sync.Mutex

	limit    int
	active   int
	peak     int
	rejected uint64

	changed chan struct{}
	waiters int
}

// ConnectionSnapshot is a point-in-time view suitable for operational metrics.
type ConnectionSnapshot struct {
	Active   int
	Limit    int
	Peak     int
	Rejected uint64
}

// NewConnectionBudget creates a positive connection ceiling. Configuration is
// expected to validate the value before constructing runtime resources.
func NewConnectionBudget(limit int) *ConnectionBudget {
	if limit < 1 {
		panic("connection budget limit must be positive")
	}

	return &ConnectionBudget{limit: limit, changed: make(chan struct{})}
}

// Snapshot returns current use, the configured ceiling, the lifetime high-water
// mark and the number of accepted sockets closed because the ceiling was full.
func (b *ConnectionBudget) Snapshot() ConnectionSnapshot {
	b.mu.Lock()
	defer b.mu.Unlock()

	return ConnectionSnapshot{
		Active: b.active, Limit: b.limit, Peak: b.peak, Rejected: b.rejected,
	}
}

// tryAcquire runs only after a listener has accepted a connection. Acquiring
// before Accept would let an idle member of a shared budget reserve capacity
// needed by a busy sibling listener.
func (b *ConnectionBudget) tryAcquire() (bool, <-chan struct{}) {
	b.mu.Lock()
	defer b.mu.Unlock()

	if b.active >= b.limit {
		b.rejected++
		b.waiters++

		return false, b.changed
	}

	b.active++
	b.peak = max(b.peak, b.active)

	return true, nil
}

// stopWaiting removes a listener that stopped while waiting for the budget to
// change. A release replaces changed and clears the old generation's waiters.
func (b *ConnectionBudget) stopWaiting(ch <-chan struct{}) {
	b.mu.Lock()
	defer b.mu.Unlock()

	if ch == b.changed {
		b.waiters--
	}
}

func (b *ConnectionBudget) release() {
	b.mu.Lock()
	defer b.mu.Unlock()

	if b.active < 1 {
		panic("connection budget released without an active connection")
	}

	b.active--
	if b.waiters != 0 {
		close(b.changed)
		b.changed = make(chan struct{})
		b.waiters = 0
	}
}

// LimitConnections applies budget to listener. Multiple listeners may share
// one budget; an idle listener does not reserve a slot. When full, one newly
// accepted socket is closed and the accept loop parks until capacity changes,
// avoiding a denial-of-service accept/close spin.
func LimitConnections(listener net.Listener, budget *ConnectionBudget) net.Listener {
	if listener == nil {
		panic("cannot limit a nil listener")
	}

	if budget == nil {
		panic("cannot limit connections without a budget")
	}

	return &budgetListener{
		Listener: listener,
		budget:   budget,
		closed:   make(chan struct{}),
	}
}

type budgetListener struct {
	net.Listener

	budget *ConnectionBudget
	closed chan struct{}

	closeOnce sync.Once
	closeErr  error
}

func (l *budgetListener) Accept() (net.Conn, error) {
	for {
		connection, err := l.Listener.Accept()
		if err != nil {
			return nil, err
		}

		select {
		case <-l.closed:
			_ = connection.Close()

			return nil, net.ErrClosed
		default:
		}

		if admitted, changed := l.budget.tryAcquire(); admitted {
			return &budgetConnection{Conn: connection, budget: l.budget}, nil
		} else {
			_ = connection.Close()

			select {
			case <-changed:
			case <-l.closed:
			}

			l.budget.stopWaiting(changed)

			select {
			case <-l.closed:
				return nil, net.ErrClosed
			default:
			}
		}
	}
}

func (l *budgetListener) Close() error {
	l.closeOnce.Do(func() {
		close(l.closed)
		l.closeErr = l.Listener.Close()
	})

	return l.closeErr
}

type budgetConnection struct {
	net.Conn

	budget *ConnectionBudget
	once   sync.Once
}

func (c *budgetConnection) Close() error {
	err := c.Conn.Close()
	c.once.Do(c.budget.release)

	return err
}
