package main

import (
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/config"
)

func TestServerContextCancellationAndReadiness(t *testing.T) {
	cfg, err := config.ParseArguments([]string{"-http=127.0.0.1:0", "-private-http=127.0.0.1:0", "-enable-https=false", "-require-device=false"}, io.Discard)
	if err != nil {
		t.Fatal(err)
	}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	ready := make(chan struct{})

	done := make(chan error, 1)
	go func() { done <- runServer(ctx, cfg, func() { close(ready) }) }()

	select {
	case <-ready:
	case err := <-done:
		t.Fatalf("server returned before readiness: %v", err)
	case <-time.After(5 * time.Second):
		t.Fatal("server did not report readiness")
	}

	cancel()

	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(8 * time.Second):
		t.Fatal("server did not join shutdown after external cancellation")
	}
}

func TestTerminalListenerFailureDrainsAndReturnsCause(t *testing.T) {
	for _, name := range []string{"HTTP", "HTTPS", "private HTTP", "debug"} {
		t.Run(name, func(t *testing.T) {
			ctx, stop := context.WithCancel(t.Context())
			defer stop()

			var lc net.ListenConfig

			listener, err := lc.Listen(ctx, "tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}

			failed := serveListener(ctx, &http.Server{Handler: http.NotFoundHandler(), ReadHeaderTimeout: time.Second}, listener, name)

			t.Cleanup(func() { _ = failed.Close() })

			entered, finished := make(chan struct{}), make(chan struct{})

			peer, err := startHTTP(ctx, "127.0.0.1:0", http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
				close(entered)
				<-r.Context().Done()
				close(finished)
			}), config.DefaultHTTPTimeouts())
			if err != nil {
				t.Fatal(err)
			}

			t.Cleanup(func() { _ = peer.Close() })

			request, err := http.NewRequestWithContext(t.Context(), http.MethodGet, "http://"+peer.listenAddr, nil)
			if err != nil {
				t.Fatal(err)
			}

			client := &http.Client{Timeout: 8 * time.Second}
			go func() {
				if response, err := client.Do(request); err == nil {
					_ = response.Body.Close()
				}
			}()

			select {
			case <-entered:
			case <-time.After(3 * time.Second):
				t.Fatal("peer listener did not start serving")
			}

			var httpSrv, httpsSrv, privateSrv, debugSrv *managedServer

			switch name {
			case "HTTP":
				httpSrv, httpsSrv = failed, peer
			case "HTTPS":
				httpSrv, httpsSrv = peer, failed
			case "private HTTP":
				httpSrv, privateSrv = peer, failed
			case "debug":
				httpSrv, debugSrv = peer, failed
			}

			// Closing the underlying listener (rather than http.Server) simulates a
			// terminal accept error. The peer still has a request in progress.
			if err := listener.Close(); err != nil {
				t.Fatal(err)
			}

			done := make(chan error, 1)
			go func() { done <- superviseListeners(ctx, stop, time.Now(), httpSrv, httpsSrv, privateSrv, debugSrv) }()

			select {
			case err := <-done:
				if !errors.Is(err, net.ErrClosed) || !strings.Contains(err.Error(), name+" listener "+failed.listenAddr) {
					t.Fatalf("lost serving failure: %v", err)
				}
			case <-time.After(8 * time.Second):
				t.Fatal("listener failure did not stop the service")
			}

			select {
			case <-finished:
			default:
				t.Fatal("service returned before its peer's active handler stopped")
			}

			var dialer net.Dialer

			if connection, err := dialer.DialContext(t.Context(), "tcp", peer.listenAddr); err == nil {
				_ = connection.Close()

				t.Fatal("peer listener still accepts connections")
			}
		})
	}
}
