package client

import (
	"context"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestStreamCadenceReadBudget(t *testing.T) {
	for _, tc := range []struct {
		refresh string
		want    time.Duration
	}{
		{"", 30 * time.Second},
		{"50", 30 * time.Second},
		{"60000", 3 * time.Minute},
		{"120000", 6 * time.Minute},
	} {
		cfg, err := parseStreamSettings("ws://example.test/stream?refresh=" + tc.refresh)
		if err != nil || cfg.idle != tc.want {
			t.Errorf("refresh %q: got %s, %v; want %s", tc.refresh, cfg.idle, err, tc.want)
		}
	}

	if got := StreamReadTimeout(time.Minute, 3*time.Second); got != 3*time.Minute {
		t.Errorf("slow preflight budget = %s", got)
	}
}

func TestStreamIdleDeadlineBeforeFirstFrame(t *testing.T) {
	finish := make(chan struct{})

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{}

		conn, err := upgrader.Upgrade(w, r, nil)
		if err == nil {
			defer conn.Close()

			<-finish
		}
	}))
	defer server.Close()
	defer close(finish)

	ctx, cancel := context.WithTimeout(t.Context(), 4*time.Second)
	defer cancel()

	conn, err := dialWebSocket(ctx, "ws"+strings.TrimPrefix(server.URL, "http"))
	if err != nil {
		t.Fatal(err)
	}

	err = receiveStream(ctx, conn, streamSettings{idle: 100 * time.Millisecond}, func(_ StreamFrame) error {
		t.Fatal("unexpected frame")
		return nil
	})

	var network net.Error
	if _, retryable := RetryableFailure(err); !retryable || !errors.As(err, &network) || !network.Timeout() || ctx.Err() != nil {
		t.Fatalf("expected a retryable idle read timeout, got %v (ctx=%v)", err, ctx.Err())
	}
}

func TestStreamReadDeadlineTracksPayloadProgress(t *testing.T) {
	// Fragment a sample across several network reads. The total transfer and
	// subsequent local processing each last longer than the test idle budget.
	const (
		idle       = 400 * time.Millisecond
		fragments  = 8
		chunkBytes = 1024
	)

	ctx, cancel := context.WithTimeout(t.Context(), 6*time.Second)
	defer cancel()

	ready := make(chan struct{})

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{WriteBufferSize: 128}

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		if err := conn.WriteControl(websocket.PongMessage, nil, time.Now().Add(time.Second)); err != nil {
			return
		}

		writer, err := conn.NextWriter(websocket.BinaryMessage)
		if err != nil {
			return
		}

		payload := make([]byte, chunkBytes)
		for range fragments {
			if _, err := writer.Write(payload); err != nil {
				return
			}

			time.Sleep(idle / 4)
		}

		if err := writer.Close(); err != nil {
			return
		}

		select {
		case <-ready:
			_ = conn.WriteMessage(websocket.BinaryMessage, make([]byte, fragments*chunkBytes))
		case <-ctx.Done():
		}
	}))
	defer server.Close()

	conn, err := dialWebSocket(ctx, "ws"+strings.TrimPrefix(server.URL, "http"))
	if err != nil {
		t.Fatal(err)
	}

	received := 0
	done := errors.New("received both frames")

	err = receiveStream(ctx, conn, streamSettings{idle: idle, frameSize: fragments * chunkBytes}, func(frame StreamFrame) error {
		defer frame.Release()

		received++
		if received == 1 {
			time.Sleep(idle + idle/2)
			close(ready)

			return nil
		}

		return done
	})
	if !errors.Is(err, done) || received != 2 {
		t.Fatalf("received %d frames; error %v", received, err)
	}
}
