package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
)

func budgetTestServer(t *testing.T, budget *webSocketBudget, secure bool) *httptest.Server {
	t.Helper()

	parent, err := drbg.NewDRBG(make([]byte, 64))
	if err != nil {
		t.Fatal(err)
	}

	t.Cleanup(func() { _ = parent.Close() })

	mux := http.NewServeMux()
	mux.HandleFunc("/stream", wsBinaryHandler(&parent, 60000, 64, 1<<25, budget))
	mux.HandleFunc("/bytes", wsBytesHandler(&parent, 60000, 1<<25, budget))
	mux.HandleFunc("/colors", wsBytesHandler(&parent, 60000, 1<<25, budget))
	mux.HandleFunc("/words", wsWordsHandler(&parent, 20, 60000, 1024, false, budget))
	mux.HandleFunc("/metrics", metricsHandler(&parent, time.Hour, budget, newHTTPRequestBudget(128, 512<<20)))

	server := httptest.NewUnstartedServer(mux)

	managed := newManagedServer(t.Context(), server.Config)
	if secure {
		server.StartTLS()
	} else {
		server.Start()
	}

	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()

		if err := managed.Shutdown(ctx); err != nil {
			t.Error(err)
		}

		server.Close()
		waitBudgetActive(t, budget, 0)
	})

	return server
}

func budgetDial(server *httptest.Server, path string) (*websocket.Conn, *http.Response, error) {
	dialer := *websocket.DefaultDialer
	dialer.HandshakeTimeout = 2 * time.Second

	dialer.WriteBufferSize = 256 // Exercise continuation frames on larger input.
	if transport, ok := server.Client().Transport.(*http.Transport); ok {
		dialer.TLSClientConfig = transport.TLSClientConfig
	}

	return dialer.Dial("ws"+strings.TrimPrefix(server.URL, "http")+path, nil)
}

func budgetConnect(t *testing.T, server *httptest.Server, path string) *websocket.Conn {
	t.Helper()

	conn, response, err := budgetDial(server, path)
	if response != nil && response.Body != nil {
		_ = response.Body.Close()
	}

	if err != nil {
		t.Fatal(err)
	}

	t.Cleanup(func() { _ = conn.Close() })

	return conn
}

func budgetReject(t *testing.T, server *httptest.Server, path string, status int) {
	t.Helper()

	conn, response, err := budgetDial(server, path)
	if conn != nil {
		_ = conn.Close()
	}

	if response == nil {
		t.Fatalf("no rejection response: %v", err)
	}
	defer response.Body.Close()

	if err == nil || response.StatusCode != status {
		t.Fatalf("got status %d and error %v, want %d", response.StatusCode, err, status)
	}

	if status == http.StatusServiceUnavailable && response.Header.Get("Retry-After") != "1" {
		t.Fatal("transient overload must include Retry-After")
	}
}

func waitBudgetActive(t *testing.T, budget *webSocketBudget, want int) {
	t.Helper()

	deadline := time.Now().Add(2 * time.Second)

	for {
		usage := budget.usage()
		if usage.Active == want {
			if want == 0 && usage.Reserved != 0 {
				t.Fatalf("zero connections retained %d reserved bytes", usage.Reserved)
			}

			return
		}

		if time.Now().After(deadline) {
			t.Fatalf("budget did not release: %+v, want active=%d", usage, want)
		}

		time.Sleep(time.Millisecond)
	}
}

func expectInboundRejection(t *testing.T, conn *websocket.Conn, code int, reason, description string) {
	t.Helper()

	_ = conn.SetReadDeadline(time.Now().Add(2 * time.Second))

	for {
		// A server-push frame may already be buffered when the reader observes
		// the prohibited client message. Read through those frames to the
		// terminal close result.
		_, _, err := conn.ReadMessage()
		if err == nil {
			continue
		}

		var closeErr *websocket.CloseError
		if errors.As(err, &closeErr) {
			if closeErr.Code == code && (reason == "" || closeErr.Text == reason) {
				return
			}

			// The server sends its close frame best-effort and then promptly closes
			// the rejected connection. An operating system may report that close as
			// 1006 when unread inbound payload forces a TCP reset.
			if closeErr.Code == websocket.CloseAbnormalClosure {
				return
			}

			t.Fatalf("unexpected %s close = %v", description, err)
		}

		var networkError interface{ Timeout() bool }
		if errors.As(err, &networkError) && networkError.Timeout() {
			t.Fatalf("%s connection remained open: %v", description, err)
		}

		// A non-timeout transport close is the platform-level equivalent of
		// the abnormal 1006 result above (notably WSAECONNABORTED/RESET).
		return
	}
}

func expectInboundPolicyRejection(t *testing.T, conn *websocket.Conn) {
	t.Helper()
	expectInboundRejection(t, conn, websocket.ClosePolicyViolation, wsInboundPolicyReason, "policy-violating")
}

func TestWebSocketInboundMessageLimit(t *testing.T) {
	for _, size := range []int{wsInboundLimit + 1, 128 << 10} {
		t.Run(strconv.Itoa(size), func(t *testing.T) {
			budget := newWebSocketBudget(4, 1<<20)
			server := budgetTestServer(t, budget, false)
			dialer := *websocket.DefaultDialer
			dialer.HandshakeTimeout = 2 * time.Second
			// Put the complete declared length in the first frame. Fragmented
			// application messages are rejected immediately as policy violations
			// when their first frame is observed, before their total size is known.
			dialer.WriteBufferSize = size + 32

			conn, response, err := dialer.Dial("ws"+strings.TrimPrefix(server.URL, "http")+"/stream?bytes=64", nil)
			if response != nil && response.Body != nil {
				_ = response.Body.Close()
			}

			if err != nil {
				t.Fatal(err)
			}

			defer conn.Close()

			_ = conn.WriteMessage(websocket.BinaryMessage, make([]byte, size))

			expectInboundRejection(t, conn, websocket.CloseMessageTooBig, "", "oversized message")

			waitBudgetActive(t, budget, 0)
		})
	}
}

func TestWebSocketRejectsInboundApplicationMessages(t *testing.T) {
	for _, path := range []string{
		"/stream?bytes=64", "/bytes?bytes=64", "/colors?bytes=64", "/words?words=3",
		"/bytes?bytes=64&format=compact", "/colors?bytes=64&format=hash",
	} {
		for _, kind := range []int{websocket.BinaryMessage, websocket.TextMessage} {
			name := "binary"
			if kind == websocket.TextMessage {
				name = "text"
			}

			t.Run(path+"/"+name, func(t *testing.T) {
				budget := newWebSocketBudget(4, 1<<20)
				server := budgetTestServer(t, budget, false)
				conn := budgetConnect(t, server, path)

				// The server rejects on the first data frame, so a fragmented client
				// write may be interrupted before WriteMessage returns.
				_ = conn.WriteMessage(kind, make([]byte, wsInboundLimit))

				expectInboundPolicyRejection(t, conn)

				waitBudgetActive(t, budget, 0)
			})
		}
	}
}

func TestWebSocketControlFramesAndNormalClose(t *testing.T) {
	budget := newWebSocketBudget(4, 1<<20)
	server := budgetTestServer(t, budget, false)
	conn := budgetConnect(t, server, "/stream?bytes=64")
	pong := make(chan string, 1)
	errCh := make(chan error, 1)

	conn.SetPongHandler(func(data string) error {
		pong <- data
		return nil
	})

	go func() {
		_, _, err := conn.ReadMessage()
		errCh <- err
	}()

	deadline := time.Now().Add(time.Second)
	if err := conn.WriteControl(websocket.PongMessage, []byte("unsolicited"), deadline); err != nil {
		t.Fatal(err)
	}

	if err := conn.WriteControl(websocket.PingMessage, []byte("probe"), deadline); err != nil {
		t.Fatal(err)
	}

	select {
	case data := <-pong:
		if data != "probe" {
			t.Fatalf("pong payload = %q", data)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("ping did not receive pong")
	}

	if err := conn.WriteControl(websocket.CloseMessage,
		websocket.FormatCloseMessage(websocket.CloseNormalClosure, "done"), time.Now().Add(time.Second)); err != nil {
		t.Fatal(err)
	}

	select {
	case err := <-errCh:
		var closeErr *websocket.CloseError
		if !errors.As(err, &closeErr) || closeErr.Code != websocket.CloseNormalClosure {
			t.Fatalf("normal close response = %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("normal close was not handled")
	}

	waitBudgetActive(t, budget, 0)
}

func TestWebSocketConnectionBudgetSharedAcrossListeners(t *testing.T) {
	budget := newWebSocketBudget(2, 64<<20)
	httpServer := budgetTestServer(t, budget, false)
	httpsServer := budgetTestServer(t, budget, true)
	first := budgetConnect(t, httpServer, "/stream?bytes=64")
	_ = budgetConnect(t, httpsServer, "/words?words=3")
	budgetReject(t, httpsServer, "/colors?bytes=64", http.StatusServiceUnavailable)

	_ = first.Close()

	waitBudgetActive(t, budget, 1)
	_ = budgetConnect(t, httpsServer, "/colors?bytes=64")

	if usage := budget.usage(); usage.Active != 2 || usage.RejectedConnections != 1 {
		t.Fatalf("shared connection cap or recovery failed: %+v", usage)
	}
}

func TestWebSocketMemoryBudgetAndMetrics(t *testing.T) {
	budget := newWebSocketBudget(8, 2*wsByteReservation(64<<10, true))
	server := budgetTestServer(t, budget, false)
	first := budgetConnect(t, server, "/bytes?bytes=65536")
	_ = budgetConnect(t, server, "/stream?bytes=65536")

	// The budget is shared and a JSON stream reserves only fixed scratch on top
	// of its sample, so while the budget is in use both kinds are asked to
	// retry. Only a sample that could never fit is refused as too large.
	budgetReject(t, server, "/bytes?bytes=65536", http.StatusServiceUnavailable)
	budgetReject(t, server, "/stream?bytes=131072", http.StatusServiceUnavailable)
	budgetReject(t, server, "/bytes?bytes=393216", http.StatusRequestEntityTooLarge)

	_ = first.Close()

	waitBudgetActive(t, budget, 1)
	_ = budgetConnect(t, server, "/bytes?bytes=65536")

	request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/metrics", nil)
	response := httptest.NewRecorder()
	server.Config.Handler.ServeHTTP(response, request)
	values, kinds := parseMetricSamples(t, response.Body.String())

	usage := budget.usage()
	if values["ws_connections_active"] != 2 || values["ws_connections_limit"] != 8 ||
		values["ws_memory_reserved_bytes"] != float64(usage.Reserved) || values["ws_memory_budget_bytes"] != float64(usage.MaxMemory) ||
		usage.Reserved != budget.maxMemory-wsJSONEncodeMemory ||
		values["ws_rejected_memory_total"] != 2 || values["ws_rejected_size_total"] != 1 ||
		kinds["ws_memory_reserved_bytes"] != "gauge" || kinds["ws_rejected_memory_total"] != "counter" {
		t.Fatalf("incorrect WebSocket admission metrics: %s", response.Body.String())
	}
}

func TestWebSocketFailedUpgradeReleasesBudget(t *testing.T) {
	budget := newWebSocketBudget(1, 1<<20)

	server := budgetTestServer(t, budget, false)
	for range 16 {
		request, err := http.NewRequestWithContext(t.Context(), http.MethodGet, server.URL+"/stream?bytes=64", nil)
		if err != nil {
			t.Fatal(err)
		}

		response, err := server.Client().Do(request)
		if err != nil {
			t.Fatal(err)
		}

		_, _ = io.Copy(io.Discard, response.Body)

		_ = response.Body.Close()
		if response.StatusCode != http.StatusBadRequest {
			t.Fatalf("bad upgrade returned %d", response.StatusCode)
		}

		waitBudgetActive(t, budget, 0)
	}

	_ = budgetConnect(t, server, "/stream?bytes=64")
}

func TestWebSocketConcurrentAdmission(t *testing.T) {
	for _, memoryLimited := range []bool{false, true} {
		t.Run(boolLabel(memoryLimited), func(t *testing.T) {
			budget := newWebSocketBudget(4, 64<<20)
			if memoryLimited {
				budget = newWebSocketBudget(128, 4*wsByteReservation(64, false))
			}

			server := budgetTestServer(t, budget, false)
			connections := make(chan *websocket.Conn, 64)
			failures := make(chan error, 64)

			var attempts sync.WaitGroup

			for range 64 {
				attempts.Go(func() {
					conn, response, err := budgetDial(server, "/stream?bytes=64")
					if response != nil && response.Body != nil {
						_ = response.Body.Close()
					}

					if err == nil {
						connections <- conn
					} else if response == nil || response.StatusCode != http.StatusServiceUnavailable {
						failures <- fmt.Errorf("unexpected dial failure: %w", err)
					}
				})
			}

			attempts.Wait()
			close(connections)
			close(failures)

			for err := range failures {
				t.Error(err)
			}

			usage := budget.usage()
			if len(connections) != 4 || usage.Active != 4 || usage.Reserved > usage.MaxMemory ||
				usage.RejectedConnections+usage.RejectedMemory != 60 {
				t.Errorf("concurrent admission exceeded budget: %+v, connections=%d", usage, len(connections))
			}

			for conn := range connections {
				_ = conn.Close()
			}

			waitBudgetActive(t, budget, 0)
			_ = budgetConnect(t, server, "/stream?bytes=64")
		})
	}
}

func TestWebSocketWordReservationCannotOverflow(t *testing.T) {
	maxWords := int(^uint(0) >> 1)
	budget := newWebSocketBudget(128, 1<<30)
	response := httptest.NewRecorder()
	request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/words?words="+strconv.Itoa(maxWords), nil)
	wsWordsHandler(nil, maxWords, 60000, 1024, false, budget)(response, request)

	if response.Code != http.StatusRequestEntityTooLarge || budget.usage().Reserved != 0 {
		t.Fatalf("large word request bypassed accounting: %d, %+v", response.Code, budget.usage())
	}
}

// Admit streams of one reservation until the budget refuses, as handlers do.
func admittedStreams(t *testing.T, budget *webSocketBudget, reservation int64) int {
	t.Helper()

	for admitted := 0; ; admitted++ {
		response := httptest.NewRecorder()
		request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/bytes", nil)

		if _, ok := budget.admit(response, request, reservation); !ok {
			if response.Code != http.StatusServiceUnavailable {
				t.Fatalf("stream %d refused with status %d", admitted+1, response.Code)
			}

			return admitted
		}
	}
}

// A JSON frame is hex, Base64 and a digest of one sample, streamed through
// bounded scratch. It needs the sample plus a fixed allowance, so JSON clients
// can no longer exhaust the shared budget sixteen times faster than binary ones.
func TestJSONStreamsReserveTheSamplePlusFixedScratch(t *testing.T) {
	const sample = 32 << 20 // The default -max-bytes.

	// Server defaults: -ws-max-connections=128 -ws-memory-mib=1024.
	binary := admittedStreams(t, newWebSocketBudget(128, 1024<<20), wsByteReservation(sample, false))
	text := admittedStreams(t, newWebSocketBudget(128, 1024<<20), wsByteReservation(sample, true))

	if binary != 31 || text != 31 {
		t.Fatalf("default budget admits %d binary and %d JSON full-size streams, want 31 of each", binary, text)
	}

	for _, size := range []int{1, 2048, sample} {
		scratch := wsByteReservation(size, true) - wsByteReservation(size, false)
		if scratch <= 0 || scratch != wsByteReservation(1, true)-wsByteReservation(1, false) {
			t.Fatalf("JSON allowance for %d bytes is %d; it must be positive and independent of the sample size", size, scratch)
		}
	}

	// Invalid quantities still saturate instead of wrapping.
	for _, jsonFrame := range []bool{false, true} {
		if wsByteReservation(0, jsonFrame) != 1<<63-1 || wsByteReservation(-1, jsonFrame) != 1<<63-1 {
			t.Fatal("invalid sample size produced an admissible reservation")
		}
	}
}

// discardFrames reads whole messages without allocating per message.
func discardFrames(t *testing.T, conn *websocket.Conn, count int, scratch []byte) {
	t.Helper()

	_ = conn.SetReadDeadline(time.Now().Add(20 * time.Second))

	for range count {
		_, reader, err := conn.NextReader()
		if err != nil {
			t.Fatal(err)
		}

		for err == nil {
			_, err = reader.Read(scratch)
		}

		if !errors.Is(err, io.EOF) {
			t.Fatal(err)
		}
	}
}

// The reservation is honest only while a stream really is its sample plus
// fixed overhead. Two things are held to it over a real connection, for every
// format: everything the process allocates to open a stream and deliver its
// first frame (this test's own client included) fits the reservation, and a
// later frame allocates a few fixed objects, never an amount that grows with
// the sample. Per-frame garbage is not live memory, but the collector lets the
// heap grow towards twice its live size before it runs.
func TestByteStreamsStayWithinTheirReservation(t *testing.T) {
	const (
		frames         = 8
		frameAllowance = 2 << 10
	)

	budget := newWebSocketBudget(2, 1<<30)
	server := httptest.NewServer(wsBytesHandler(observableTestDRBG(t), 1, 1<<25, budget))
	t.Cleanup(server.Close)

	scratch := make([]byte, 32<<10)

	// Sizes 512 times apart expose any cost that follows the sample.
	for _, size := range []int{2048, 1 << 20} {
		for _, format := range []byteFrameFormat{byteFrameJSON, byteFrameCompact, byteFramePreview, byteFrameHash} {
			t.Run(fmt.Sprintf("%s/%d", format, size), func(t *testing.T) {
				path := fmt.Sprintf("/bytes?bytes=%d&refresh=1&format=%s", size, format)
				opening, perFrame := int64(1<<63-1), int64(1<<63-1)

				// The least of a few runs discards unrelated runtime activity.
				for range 3 {
					var start, first, last runtime.MemStats

					runtime.ReadMemStats(&start)

					conn := budgetConnect(t, server, path)
					discardFrames(t, conn, 1, scratch)
					runtime.ReadMemStats(&first)
					discardFrames(t, conn, frames, scratch)
					runtime.ReadMemStats(&last)

					_ = conn.Close()

					waitBudgetActive(t, budget, 0)

					opening = min(opening, int64(first.TotalAlloc-start.TotalAlloc))
					perFrame = min(perFrame, int64(last.TotalAlloc-first.TotalAlloc)/frames)
				}

				reserved := wsByteReservation(size, format == byteFrameJSON)
				t.Logf("opening allocated %d of %d reserved bytes; each later frame allocated %d bytes", opening, reserved, perFrame)

				if opening > reserved {
					t.Errorf("opening the stream allocated %d bytes; admission reserved %d", opening, reserved)
				}

				if perFrame > frameAllowance {
					t.Errorf("each frame allocated %d bytes; a stream may allocate at most %d per frame, whatever its sample size", perFrame, frameAllowance)
				}
			})
		}
	}
}
