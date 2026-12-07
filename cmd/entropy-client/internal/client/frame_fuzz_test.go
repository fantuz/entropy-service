package client

import (
	"bytes"
	"context"
	"errors"
	"strconv"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func FuzzEntropyFrame(f *testing.F) {
	// Payload, advertised size (zero means unknown), retained prefix, text frame.
	f.Add([]byte{1, 2, 3}, uint8(3), uint8(1), false)
	f.Add([]byte{1, 2, 3}, uint8(3), uint8(0), false)
	f.Add([]byte{1, 2, 3}, uint8(3), uint8(3), false)
	f.Add([]byte{1, 2, 3}, uint8(3), uint8(4), false)
	f.Add([]byte{1, 2, 3}, uint8(0), uint8(1), false)
	f.Add([]byte{}, uint8(0), uint8(1), false)
	f.Add([]byte{}, uint8(1), uint8(0), false)
	f.Add([]byte{1, 2}, uint8(4), uint8(3), false)
	f.Add([]byte{1, 2}, uint8(4), uint8(2), false)
	f.Add([]byte{1, 2}, uint8(3), uint8(1), false)
	f.Add([]byte{1, 2}, uint8(1), uint8(0), false)
	f.Add([]byte{1, 2, 3}, uint8(2), uint8(1), false)
	f.Add([]byte("text"), uint8(4), uint8(1), true)
	f.Fuzz(func(t *testing.T, data []byte, requested, prefix uint8, text bool) {
		if len(data) > 256 {
			t.Skip()
		}

		endpoint := servePrefixMessages(t, func(conn *websocket.Conn) {
			kind := websocket.BinaryMessage
			if text {
				kind = websocket.TextMessage
			}

			if err := conn.WriteMessage(kind, data); err != nil {
				t.Errorf("write test message: %v", err)
			}
		})
		if requested > 0 {
			endpoint += "?bytes=" + strconv.Itoa(int(requested))
		}

		ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
		defer cancel()

		valid := !text && (requested == 0 || int(requested) == len(data))
		delivered := errors.New("test message delivered")
		err := ReceiveEntropyPrefix(ctx, endpoint, int(prefix), func(frame StreamFrame) error {
			defer frame.Release()

			want := data
			if requested > 0 && prefix > 0 {
				want = data[:min(int(prefix), len(data))]
			}

			if !valid || !bytes.Equal(frame.Data, want) || frame.PayloadBytes() != len(data) {
				t.Errorf("delivered %x (%d payload bytes), want valid=%t, %x (%d payload bytes)",
					frame.Data, frame.PayloadBytes(), valid, want, len(data))
			}

			return delivered
		})

		var readErr *streamReadError
		if (valid && !errors.Is(err, delivered)) || (!valid && !errors.As(err, &readErr)) {
			t.Fatalf("requested=%d prefix=%d text=%t size=%d: unexpected completion: %v", requested, prefix, text, len(data), err)
		}
	})
}
