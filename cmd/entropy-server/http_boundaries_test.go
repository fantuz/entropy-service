package main

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestListenerRouteHandlersSeparatePrivateRoutes(t *testing.T) {
	publicMux := http.NewServeMux()
	publicMux.HandleFunc("/public", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusNoContent) })

	registerPrivate := func(mux *http.ServeMux) {
		mux.HandleFunc("/metrics", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusAccepted) })
	}

	public, private := listenerRouteHandlers(publicMux, registerPrivate, true)
	assertRouteStatus(t, public, "/public", http.StatusNoContent)
	assertRouteStatus(t, public, "/metrics", http.StatusNotFound)
	assertRouteStatus(t, private, "/public", http.StatusNoContent)
	assertRouteStatus(t, private, "/metrics", http.StatusAccepted)

	combined, absent := listenerRouteHandlers(publicMux, registerPrivate, false)
	if absent != nil {
		t.Fatal("combined mode unexpectedly returned a private handler")
	}

	assertRouteStatus(t, combined, "/public", http.StatusNoContent)
	assertRouteStatus(t, combined, "/metrics", http.StatusAccepted)
}

func TestLoopbackListenAddressUsesTheBoundAddress(t *testing.T) {
	for _, address := range []string{"127.0.0.1:6061", "[::1]:6061", "[::ffff:127.0.0.1]:6061", "localhost:6061"} {
		if !loopbackListenAddress(address) {
			t.Errorf("loopback address %q was not recognized", address)
		}
	}

	for _, address := range []string{"0.0.0.0:6061", "[::]:6061", "192.0.2.1:6061", "missing-port"} {
		if loopbackListenAddress(address) {
			t.Errorf("exposed or malformed address %q was treated as loopback", address)
		}
	}
}

func TestOperationalRoutesKeepLabOptInAndPrivate(t *testing.T) {
	respond := func(status int) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(status) })
	}

	for _, enabled := range []bool{false, true} {
		t.Run(boolLabel(enabled), func(t *testing.T) {
			publicMux := http.NewServeMux()
			publicMux.Handle("/", http.NotFoundHandler())

			var catalog, stream http.Handler

			if enabled {
				catalog, stream = respond(http.StatusAccepted), respond(http.StatusSwitchingProtocols)
			}

			public, private := listenerRouteHandlers(publicMux, func(mux *http.ServeMux) {
				registerOperationalRoutes(mux, respond(http.StatusOK), respond(http.StatusOK), catalog, stream)
			}, true)

			for _, path := range []string{"/metrics", "/metrics-1", "/metrics-2", "/lab/sources", "/lab/stream"} {
				assertRouteStatus(t, public, path, http.StatusNotFound)
			}

			for _, path := range []string{"/metrics", "/metrics-1", "/metrics-2"} {
				assertRouteStatus(t, private, path, http.StatusOK)
			}

			labStatus := http.StatusNotFound
			if enabled {
				labStatus = http.StatusAccepted
			}

			assertRouteStatus(t, private, "/lab/sources", labStatus)

			if enabled {
				assertRouteStatus(t, private, "/lab/stream", http.StatusSwitchingProtocols)
			} else {
				assertRouteStatus(t, private, "/lab/stream", http.StatusNotFound)
			}
		})
	}
}

func TestTrustedHostHandlerRejectsRebindingBeforeHandler(t *testing.T) {
	called := false
	handler := trustedHostHandler(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		called = true

		w.WriteHeader(http.StatusNoContent)
	}), []string{"service.example"})

	for _, test := range []struct {
		host string
		want int
	}{
		{host: "127.0.0.1:8080", want: http.StatusNoContent},
		{host: "service.example:8080", want: http.StatusNoContent},
		{host: "rebound.invalid:8080", want: http.StatusMisdirectedRequest},
	} {
		called = false
		req := httptest.NewRequestWithContext(t.Context(), http.MethodGet, "http://127.0.0.1/", nil)
		req.Host = test.host
		req.Header.Set("Forwarded", "host=service.example")
		req.Header.Set("X-Forwarded-Host", "service.example")

		response := httptest.NewRecorder()
		handler.ServeHTTP(response, req)

		if response.Code != test.want {
			t.Errorf("Host %q status=%d, want %d", test.host, response.Code, test.want)
		}

		if called != (test.want == http.StatusNoContent) {
			t.Errorf("Host %q handler called=%t", test.host, called)
		}
	}
}

func TestTrustedHostHandlerRejectsWebSocketDNSRebinding(t *testing.T) {
	var upgradeAttempts atomic.Int64

	handler := trustedHostHandler(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgradeAttempts.Add(1)

		conn, err := upgrader.Upgrade(w, r, nil)
		if err == nil {
			_ = conn.Close()
		}
	}), []string{"service.example"})

	server := httptest.NewServer(handler)
	defer server.Close()

	_, port, err := net.SplitHostPort(server.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}

	dialer := websocket.Dialer{
		HandshakeTimeout: time.Second,
		NetDialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "tcp", server.Listener.Addr().String())
		},
	}

	t.Run("matching attacker Host and Origin", func(t *testing.T) {
		host := "rebound.invalid:" + port
		headers := http.Header{
			"Origin":           {"http://" + host},
			"Forwarded":        {"host=service.example"},
			"X-Forwarded-Host": {"service.example"},
		}

		conn, response, err := dialer.DialContext(t.Context(), "ws://"+host+"/stream", headers)
		if conn != nil {
			_ = conn.Close()
		}

		if response != nil && response.Body != nil {
			defer response.Body.Close()
		}

		if err == nil || response == nil || response.StatusCode != http.StatusMisdirectedRequest {
			t.Fatalf("rebinding upgrade status=%v error=%v", response, err)
		}

		if response.Header.Get("Cache-Control") != "no-store" {
			t.Fatal("Host rejection is cacheable")
		}

		if got := upgradeAttempts.Load(); got != 0 {
			t.Fatalf("untrusted Host reached upgrader %d times", got)
		}
	})

	t.Run("explicit trusted Host and matching Origin", func(t *testing.T) {
		host := "service.example:" + port

		conn, response, err := dialer.DialContext(t.Context(), "ws://"+host+"/stream", http.Header{"Origin": {"http://" + host}})
		if response != nil && response.Body != nil && err != nil {
			defer response.Body.Close()
		}

		if err != nil || conn == nil {
			t.Fatalf("trusted same-origin upgrade failed: response=%v error=%v", response, err)
		}

		_ = conn.Close()

		if got := upgradeAttempts.Load(); got != 1 {
			t.Fatalf("trusted Host reached upgrader %d times, want 1", got)
		}
	})

	t.Run("explicit trusted Host with mismatched Origin", func(t *testing.T) {
		host := "service.example:" + port
		origin := "http://other.example:" + port

		conn, response, err := dialer.DialContext(t.Context(), "ws://"+host+"/stream", http.Header{"Origin": {origin}})
		if conn != nil {
			_ = conn.Close()
		}

		if response != nil && response.Body != nil {
			defer response.Body.Close()
		}

		if err == nil || response == nil || response.StatusCode != http.StatusForbidden {
			t.Fatalf("mismatched Origin status=%v error=%v", response, err)
		}

		if got := upgradeAttempts.Load(); got != 2 {
			t.Fatalf("trusted Host reached upgrader %d times, want 2", got)
		}
	})
}

func TestLocalHostHandlerRejectsNonLoopbackHost(t *testing.T) {
	handler := localHostHandler(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))

	assertHostStatus(t, handler, "localhost:6060", http.StatusNoContent)
	assertHostStatus(t, handler, "127.0.0.1:6060", http.StatusNoContent)
	assertHostStatus(t, handler, "192.0.2.1:6060", http.StatusMisdirectedRequest)
}

func assertRouteStatus(t *testing.T, handler http.Handler, path string, want int) {
	t.Helper()

	response := httptest.NewRecorder()
	handler.ServeHTTP(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, path, nil))

	if response.Code != want {
		t.Fatalf("%s status=%d, want %d", path, response.Code, want)
	}
}

func assertHostStatus(t *testing.T, handler http.Handler, host string, want int) {
	t.Helper()

	request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, "http://127.0.0.1/", nil)
	request.Host = host

	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)

	if response.Code != want {
		t.Fatalf("Host %q status=%d, want %d", host, response.Code, want)
	}
}

func BenchmarkTrustedHostHandler(b *testing.B) {
	next := http.HandlerFunc(func(http.ResponseWriter, *http.Request) {})
	guarded := trustedHostHandler(next, []string{"service.example"})

	for _, test := range []struct {
		name    string
		host    string
		handler http.Handler
	}{
		{name: "direct", host: "127.0.0.1:8080", handler: next},
		{name: "literal-ip", host: "127.0.0.1:8080", handler: guarded},
		{name: "configured-dns", host: "service.example:8080", handler: guarded},
	} {
		b.Run(test.name, func(b *testing.B) {
			request := httptest.NewRequestWithContext(b.Context(), http.MethodGet, "http://127.0.0.1/", nil)
			request.Host = test.host
			response := httptest.NewRecorder()

			b.ReportAllocs()
			b.ResetTimer()

			for range b.N {
				test.handler.ServeHTTP(response, request)
			}
		})
	}
}
