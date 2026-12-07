package client

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/diag"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/metrics"
)

func servePrefixMessages(t *testing.T, serve func(*websocket.Conn)) string {
	t.Helper()

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{WriteBufferSize: 1024}

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			t.Errorf("upgrade: %v", err)
			return
		}
		defer conn.Close()

		serve(conn)
	}))
	t.Cleanup(server.Close)

	return "ws" + strings.TrimPrefix(server.URL, "http")
}

func TestRetainedWebSocketPrefixCountsOnlyCompleteMessages(t *testing.T) {
	const (
		size   = 2*(64<<10) + 123
		prefix = 47
	)

	chunk := make([]byte, 16<<10)
	for i := range chunk {
		chunk[i] = byte(3*i + 11)
	}

	for _, tc := range []struct {
		name                  string
		kind, requested, sent int
		wantRetained          int // zero for a rejected message
		wantError             error
	}{
		{"fragmented", websocket.BinaryMessage, size, size, prefix, nil},
		{"unsized", websocket.BinaryMessage, 0, prefix + 5, prefix + 5, nil},
		{"smaller than prefix", websocket.BinaryMessage, prefix - 1, prefix - 1, prefix - 1, nil},
		{"maximum", websocket.BinaryMessage, maxEntropyBytes, maxEntropyBytes, prefix, nil},
		{"oversized", websocket.BinaryMessage, size, size + 1, 0, nil},
		{"over maximum", websocket.BinaryMessage, maxEntropyBytes, maxEntropyBytes + 1, 0, websocket.ErrReadLimit},
		{"short tail", websocket.BinaryMessage, size, size - 1, 0, io.ErrUnexpectedEOF},
		{"short prefix", websocket.BinaryMessage, size, prefix - 1, 0, io.ErrUnexpectedEOF},
		{"text", websocket.TextMessage, size, size, 0, nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			endpoint := servePrefixMessages(t, func(conn *websocket.Conn) {
				writer, err := conn.NextWriter(tc.kind)
				if err != nil {
					return
				}
				defer writer.Close()

				for remaining := tc.sent; remaining > 0; {
					n := min(remaining, len(chunk))
					if _, err := writer.Write(chunk[:n]); err != nil {
						return
					}

					remaining -= n
				}
			})
			if tc.requested != 0 {
				endpoint += "?bytes=" + strconv.Itoa(tc.requested)
			}

			ctx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
			defer cancel()

			beforeBytes := metrics.ClientBytesReceived()
			beforeMessages := metrics.ClientWSSMessages()
			beforeMeter := diag.ClientRateMeter.Total()
			done := errors.New("received complete message")

			err := ReceiveEntropyPrefix(ctx, endpoint, prefix, func(frame StreamFrame) error {
				defer frame.Release()

				if !bytes.Equal(frame.Data, chunk[:tc.wantRetained]) || frame.PayloadBytes() != tc.sent {
					t.Errorf("got %d retained bytes and %d payload bytes, want %d and %d",
						len(frame.Data), frame.PayloadBytes(), tc.wantRetained, tc.sent)
				}

				return done
			})
			if err == nil || ctx.Err() != nil || errors.Is(err, done) != (tc.wantRetained > 0) {
				t.Fatalf("unexpected completion: %v (context %v)", err, ctx.Err())
			}

			if tc.wantError != nil && !errors.Is(err, tc.wantError) {
				t.Fatalf("got %v, want %v", err, tc.wantError)
			}

			var messages, count uint64
			if tc.wantRetained > 0 {
				messages, count = 1, uint64(tc.sent)
			}

			if delta := metrics.ClientWSSMessages() - beforeMessages; delta != messages {
				t.Errorf("counted %d messages, want %d", delta, messages)
			}

			if delta := metrics.ClientBytesReceived() - beforeBytes; delta != count {
				t.Errorf("counted %d transport bytes, want %d", delta, count)
			}

			if delta := diag.ClientRateMeter.Total() - beforeMeter; delta != count {
				t.Errorf("meter counted %d bytes, want %d", delta, count)
			}
		})
	}
}

func TestRetainedWebSocketPrefixRemainsOwnedUntilRelease(t *testing.T) {
	const size, prefix = 4096, 23

	endpoint := servePrefixMessages(t, func(conn *websocket.Conn) {
		for i := range 5 {
			if err := conn.WriteMessage(websocket.BinaryMessage, bytes.Repeat([]byte{byte(i)}, size)); err != nil {
				return
			}
		}
	})

	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()

	var held StreamFrame

	var received int

	done := errors.New("received all messages")
	err := ReceiveEntropyPrefix(ctx, endpoint+"?bytes="+strconv.Itoa(size), prefix, func(frame StreamFrame) error {
		if received == 0 {
			held = frame
		} else {
			defer frame.Release()
		}

		if !bytes.Equal(frame.Data, bytes.Repeat([]byte{byte(received)}, prefix)) {
			t.Errorf("incorrect prefix on message %d", received)
		}

		received++
		if received == 5 {
			return done
		}

		return nil
	})

	defer held.Release()

	if !errors.Is(err, done) || held.PayloadBytes() != size || !bytes.Equal(held.Data, make([]byte, prefix)) {
		t.Fatalf("held frame changed while other leases were reused: prefix %x, size %d, error %v", held.Data, held.PayloadBytes(), err)
	}
}

func TestRetainedWebSocketPrefixCancelsDuringTail(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()

	endpoint := servePrefixMessages(t, func(conn *websocket.Conn) {
		writer, err := conn.NextWriter(websocket.BinaryMessage)
		if err != nil {
			return
		}

		if _, err := writer.Write(make([]byte, 8192)); err != nil {
			return
		}

		// Receiving the pong proves the client processed a fragment past the
		// prefix. Keep the data message unfinished while canceling the read.
		const token = "cancel-partial-tail"

		conn.SetPongHandler(func(data string) error {
			if data == token {
				cancel()
			}

			return nil
		})

		if err := conn.WriteControl(websocket.PingMessage, []byte(token), time.Now().Add(5*time.Second)); err != nil {
			return
		}

		_, _, _ = conn.ReadMessage()
	})
	before := metrics.ClientBytesReceived()

	err := ReceiveEntropyPrefix(ctx, endpoint+"?bytes=1048576", 32, func(frame StreamFrame) error {
		frame.Release()
		t.Error("partial message delivered")

		return errors.New("partial message")
	})
	if !errors.Is(err, context.Canceled) || metrics.ClientBytesReceived() != before {
		t.Fatalf("partial cancellation: %v, counted %d bytes", err, metrics.ClientBytesReceived()-before)
	}
}
