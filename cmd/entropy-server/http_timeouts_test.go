package main

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/config"
)

func TestSampleWriteWindowCapsRenewals(t *testing.T) {
	now := time.Now()
	w := newSampleWriteWindow(now, config.HTTPTimeouts{SampleIdle: time.Second, SampleMax: 3 * time.Second})

	if !w.deadline.Equal(now.Add(time.Second)) {
		t.Fatal("initial idle window was not installed")
	}

	w.progress(now.Add(800 * time.Millisecond))

	if !w.deadline.Equal(now.Add(1800 * time.Millisecond)) {
		t.Fatal("chunk progress did not renew the idle window")
	}

	w.progress(now.Add(2800 * time.Millisecond))

	if !w.deadline.Equal(now.Add(3 * time.Second)) {
		t.Fatal("progress extended the absolute transfer window")
	}
}

type pacedSample struct {
	data   *bytes.Reader
	pause  time.Duration
	chunks int
}

func (s *pacedSample) Read(p []byte) (int, error) {
	if s.chunks > 0 {
		time.Sleep(s.pause)
	}

	s.chunks++

	return s.data.Read(p)
}

func TestSampleHTTPListenersAllowProgressAndRejectStalls(t *testing.T) {
	fixture := httptest.NewTLSServer(http.NotFoundHandler())
	certificate := fixture.TLS.Certificates[0]
	roots := x509.NewCertPool()
	roots.AddCert(fixture.Certificate())
	fixture.Close()

	data := bytes.Repeat([]byte{0x5a}, 5*(32<<10))

	for _, secure := range []bool{false, true} {
		t.Run(boolLabel(secure), func(t *testing.T) {
			timeouts := config.DefaultHTTPTimeouts()
			timeouts.Write = 200 * time.Millisecond
			timeouts.SampleIdle = 600 * time.Millisecond
			timeouts.SampleMax = 3 * time.Second
			mux := http.NewServeMux()
			results := make(chan error, 2)

			mux.HandleFunc(routeTest, func(w http.ResponseWriter, r *http.Request) {
				pause := 85 * time.Millisecond // 4 waits outlast the ordinary listener deadline
				if r.URL.Query().Has("stall") {
					pause = timeouts.SampleIdle + 60*time.Millisecond
				}

				results <- streamEntropyResponse(w, withSampleTimeouts(r, timeouts), &pacedSample{
					data: bytes.NewReader(data), pause: pause,
				}, len(data))
			})
			mux.HandleFunc("/live", livenessHandler)

			var (
				server *managedServer
				err    error
			)

			scheme := "http"
			if secure {
				scheme = "https"
				server, err = startHTTPS(t.Context(), "127.0.0.1:0", countRequests(mux),
					&tls.Config{MinVersion: tls.VersionTLS13, Certificates: []tls.Certificate{certificate}}, timeouts)
			} else {
				server, err = startHTTP(t.Context(), "127.0.0.1:0", countRequests(mux), timeouts)
			}

			if err != nil {
				t.Fatal(err)
			}

			t.Cleanup(func() { _ = server.Close() })

			transport := &http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS13, RootCAs: roots}}
			t.Cleanup(transport.CloseIdleConnections)
			client := http.Client{Transport: transport, Timeout: 5 * time.Second}
			get := func(path string) ([]byte, error) {
				t.Helper()

				r, err := http.NewRequestWithContext(t.Context(), http.MethodGet, scheme+"://"+server.listenAddr+path, nil)
				if err != nil {
					t.Fatal(err)
				}

				resp, err := client.Do(r)
				if err != nil {
					t.Fatal(err)
				}
				defer resp.Body.Close()

				return io.ReadAll(resp.Body)
			}

			body, err := get(routeTest)
			if err != nil || !bytes.Equal(data, body) {
				t.Fatalf("progressing sample: len=%d, err=%v", len(body), err)
			}

			if err := <-results; err != nil {
				t.Fatalf("progressing sample server error: %v", err)
			}

			// The keep-alive connection must still work after resetting the
			// sample deadline. The /live route doesn't receive the sample policy.
			body, err = get("/live")
			if err != nil || !bytes.Contains(body, []byte("ok")) {
				t.Fatalf("next request after sample: %q, %v", body, err)
			}

			body, err = get(routeTest + "?stall=1")
			if !errors.Is(err, io.ErrUnexpectedEOF) || len(body) != 32<<10 {
				t.Fatalf("stalled sample: len=%d, err=%v", len(body), err)
			}

			if err := <-results; !errors.Is(err, os.ErrDeadlineExceeded) {
				t.Fatalf("stalled sample server error: %v", err)
			}
		})
	}
}

type singleSamplePipe struct {
	server    net.Conn
	closed    chan struct{}
	closeOnce sync.Once
}

func (l *singleSamplePipe) Accept() (net.Conn, error) {
	if l.server != nil {
		server := l.server
		l.server = nil

		return server, nil
	}

	<-l.closed

	return nil, net.ErrClosed
}

func (l *singleSamplePipe) Close() error {
	l.closeOnce.Do(func() { close(l.closed) })
	return nil
}

func (l *singleSamplePipe) Addr() net.Addr { return &net.TCPAddr{} }

func TestSampleBlockedSocketWriteExpires(t *testing.T) {
	peer, client := net.Pipe()

	t.Cleanup(func() { _ = client.Close() })

	listener := &singleSamplePipe{server: peer, closed: make(chan struct{})}
	timeouts := config.DefaultHTTPTimeouts()
	timeouts.SampleIdle = 100 * time.Millisecond
	timeouts.SampleMax = 2 * time.Second
	done := make(chan error, 1)

	server := &http.Server{
		ReadHeaderTimeout: time.Second,
		WriteTimeout:      5 * time.Second,
		Handler: countRequests(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			done <- streamEntropyResponse(w, withSampleTimeouts(r, timeouts), bytes.NewReader(make([]byte, 64<<10)), 64<<10)
		})),
	}
	go func() { _ = server.Serve(listener) }()

	t.Cleanup(func() { _ = server.Close() })

	// net.Pipe has no socket buffer: don't read the response, so the first
	// write must wait for its deadline instead of completing synchronously.
	if err := client.SetWriteDeadline(time.Now().Add(time.Second)); err != nil {
		t.Fatal(err)
	}

	if _, err := io.WriteString(client, "GET /v1/data/random HTTP/1.1\r\nHost: localhost\r\n\r\n"); err != nil {
		t.Fatal(err)
	}

	select {
	case err := <-done:
		if !errors.Is(err, os.ErrDeadlineExceeded) {
			t.Fatalf("blocked writer returned %v", err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("blocked writer did not stop within the sample deadline")
	}
}
