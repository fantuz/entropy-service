package main

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"sync"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/listener"
)

const (
	localhostHostName  = "localhost"
	maxHTTPHeaderBytes = 64 << 10
)

// Bind before announcing startup. Debug traffic stays outside public metrics.
func startDebugHTTP(ctx context.Context, addr string, handler http.Handler) (*managedServer, error) {
	return startDebugHTTPBounded(ctx, addr, handler, nil)
}

func startDebugHTTPBounded(ctx context.Context, addr string, handler http.Handler, budget *listener.ConnectionBudget) (*managedServer, error) {
	var lc net.ListenConfig

	ln, err := lc.Listen(ctx, "tcp", addr)
	if err != nil {
		return nil, err
	}

	if budget != nil {
		ln = listener.LimitConnections(ln, budget)
	}

	server := &http.Server{
		Addr: addr, Handler: handler, ReadHeaderTimeout: 5 * time.Second,
		MaxHeaderBytes: maxHTTPHeaderBytes,
	}

	return serveListener(ctx, server, ln, "debug"), nil
}

// serveListener reports a terminal accept-loop failure to the service supervisor.
// The one buffered result also covers a failure during the rest of startup.
func serveListener(parent context.Context, srv *http.Server, ln net.Listener, name string) *managedServer {
	s := newManagedServer(parent, srv)
	s.listenAddr = ln.Addr().String()
	s.serveFailed = make(chan error, 1)

	go func() {
		if err := s.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			s.serveFailed <- fmt.Errorf("%s listener %s: %w", name, s.listenAddr, err)
		}
	}()

	return s
}

// A disabled listener contributes a nil channel to the supervisor's select.
func (s *managedServer) failure() <-chan error {
	if s == nil {
		return nil
	}

	return s.serveFailed
}

// managedServer also waits for handlers on hijacked WebSocket connections.
type managedServer struct {
	*http.Server

	listenAddr  string
	serveFailed chan error

	cancel   context.CancelFunc
	mu       sync.Mutex
	stopping bool
	handlers sync.WaitGroup
	waitOnce sync.Once
	done     chan struct{}
}

func newManagedServer(parent context.Context, server *http.Server) *managedServer {
	ctx, cancel := context.WithCancel(parent)
	s := &managedServer{Server: server, cancel: cancel, done: make(chan struct{})}
	handler := server.Handler
	// Late rejections bypass the normal handler's request observer.
	rejectStopped := countRequests(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, "server shutting down", http.StatusServiceUnavailable)
	}))
	server.BaseContext = func(net.Listener) context.Context { return ctx }
	server.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		if s.stopping {
			s.mu.Unlock()
			rejectStopped.ServeHTTP(w, r)

			return
		}

		s.handlers.Add(1)

		s.mu.Unlock()
		defer s.handlers.Done()

		// Pass the original writer through so WebSocket hijacking still works.
		handler.ServeHTTP(w, r)
	})

	return s
}

func (s *managedServer) Shutdown(ctx context.Context) error {
	// Close admission before waiting: no handler can Add after Wait starts.
	s.mu.Lock()
	s.stopping = true
	s.mu.Unlock()
	s.cancel()

	err := s.Server.Shutdown(ctx)
	if err != nil {
		_ = s.Close()
	}

	s.waitOnce.Do(func() {
		go func() {
			s.handlers.Wait()
			close(s.done)
		}()
	})

	select {
	case <-s.done:
		return err
	case <-ctx.Done():
		return ctx.Err()
	}
}

const wsInboundPolicyReason = "inbound application messages are not accepted"

// websocketContext interrupts blocked reads AND writes on cancellation. Cleanup
// joins the reader before the handler releases its private generator. After any
// endpoint-specific handshake these are server-push streams: NextReader services
// close, ping and pong frames, but the first application message violates policy.
func websocketContext(parent context.Context, conn *websocket.Conn) (context.Context, func()) {
	conn.SetReadLimit(wsInboundLimit)

	ctx, cancel := context.WithCancel(parent)
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	done := make(chan struct{})

	go func() {
		defer close(done)
		defer cancel()

		if _, _, err := conn.NextReader(); err == nil {
			_ = conn.WriteControl(websocket.CloseMessage,
				websocket.FormatCloseMessage(websocket.ClosePolicyViolation, wsInboundPolicyReason),
				time.Now().Add(time.Second))
		}
	}()

	return ctx, func() {
		cancel()
		stop()

		_ = conn.Close()

		<-done
	}
}
