package client

import (
	"bytes"
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestSizedFramesRemainOwnedUntilReleased(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{}

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		for i := range 12 {
			writer, err := conn.NextWriter(websocket.BinaryMessage)
			if err != nil {
				return
			}

			// Multiple writes also exercise fragmented message assembly.
			for range 8 {
				if _, err := writer.Write(bytes.Repeat([]byte{byte(i)}, 1024)); err != nil {
					return
				}
			}

			if err := writer.Close(); err != nil {
				return
			}
		}
	}))
	defer server.Close()

	ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
	defer cancel()

	frames, err := StreamEntropy(ctx, "ws"+strings.TrimPrefix(server.URL, "http")+"?bytes=8192")
	if err != nil {
		t.Fatal(err)
	}

	var retained []StreamFrame

	count := 0
	for frame := range frames {
		if !bytes.Equal(frame.Data, bytes.Repeat([]byte{byte(count)}, 8192)) {
			t.Fatalf("frame %d was overwritten or truncated", count)
		}

		if count < 3 {
			retained = append(retained, frame)
		} else {
			frame.Release()
			frame.Release() // Releasing copies twice must not return two leases.
		}

		count++
	}

	if count != 12 {
		t.Fatalf("received %d frames, want 12", count)
	}

	for i, frame := range retained {
		if !bytes.Equal(frame.Data, bytes.Repeat([]byte{byte(i)}, 8192)) {
			t.Fatal("retained frame changed before Release")
		}

		frame.Release()
	}
}

func TestFrameReleaseIsIdempotentAcrossCopies(t *testing.T) {
	pool := make(chan []byte, 3)
	frame := StreamFrame{lease: &frameLease{pool: pool, data: make([]byte, 64)}}

	var wg sync.WaitGroup
	for range 8 {
		wg.Add(1)
		go func(copyOfFrame StreamFrame) {
			defer wg.Done()

			copyOfFrame.Release()
		}(frame)
	}

	wg.Wait()

	if len(pool) != 1 {
		t.Fatalf("returned %d buffers for one frame", len(pool))
	}
}

func TestSizedStreamRejectsWrongLengths(t *testing.T) {
	for _, length := range []int{63, 65} {
		t.Run(strconv.Itoa(length), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				upgrader := websocket.Upgrader{}

				conn, err := upgrader.Upgrade(w, r, nil)
				if err != nil {
					return
				}
				defer conn.Close()

				_ = conn.WriteMessage(websocket.BinaryMessage, make([]byte, length))
			}))
			defer server.Close()

			ctx, cancel := context.WithTimeout(t.Context(), time.Second)
			defer cancel()

			frames, err := StreamEntropy(ctx, "ws"+strings.TrimPrefix(server.URL, "http")+"?bytes=64")
			if err != nil {
				t.Fatal(err)
			}

			select {
			case frame, ok := <-frames:
				if ok {
					frame.Release()
					t.Fatal("mismatched frame was accepted")
				}
			case <-ctx.Done():
				t.Fatal("length error did not close the stream")
			}
		})
	}
}

func TestSizedReadCancellation(t *testing.T) {
	ready, closed := make(chan struct{}), make(chan struct{})

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer close(closed)

		upgrader := websocket.Upgrader{}

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		writer, err := conn.NextWriter(websocket.BinaryMessage)
		if err != nil {
			return
		}
		defer writer.Close()

		_, _ = writer.Write(make([]byte, 8192))

		close(ready)

		_, _, _ = conn.ReadMessage()
	}))
	defer server.Close()

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	frames, err := StreamEntropy(ctx, "ws"+strings.TrimPrefix(server.URL, "http")+"?bytes=1048576")
	if err != nil {
		t.Fatal(err)
	}

	<-ready
	cancel()

	select {
	case <-closed:
	case <-time.After(time.Second):
		t.Fatal("partial frame read ignored cancellation")
	}

	for frame := range frames {
		frame.Release()
	}
}

func serveBenchmarkStream(b *testing.B, size int) string {
	b.Helper()

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{}

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		data := make([]byte, size)
		for {
			if err := conn.WriteMessage(websocket.BinaryMessage, data); err != nil {
				return
			}
		}
	}))
	b.Cleanup(server.Close)

	return "ws" + strings.TrimPrefix(server.URL, "http") + "?bytes=" + strconv.Itoa(size)
}

func BenchmarkSizedStream16MiB(b *testing.B) {
	endpoint := serveBenchmarkStream(b, 16<<20)

	ctx, cancel := context.WithCancel(b.Context())

	defer cancel()

	frames, err := StreamEntropy(ctx, endpoint)
	if err != nil {
		b.Fatal(err)
	}
	defer func() {
		cancel()

		for frame := range frames {
			frame.Release()
		}
	}()
	// Populate the small reuse pool before measuring the steady state.
	for range 8 {
		frame := <-frames
		frame.Release()
	}

	b.SetBytes(16 << 20)
	b.ReportAllocs()
	b.ResetTimer()

	for b.Loop() {
		frame, ok := <-frames
		if !ok || len(frame.Data) != 16<<20 {
			b.Fatal("unexpected frame")
		}

		frame.Release()
	}
}

func BenchmarkReceiveEntropyPrefix16MiB(b *testing.B) {
	const size = 16 << 20

	endpoint := serveBenchmarkStream(b, size)
	for _, tc := range []struct {
		name     string
		prefix   int
		retained int
	}{
		{"Full", 0, size},
		{"Prefix1MiB", 1 << 20, 1 << 20},
	} {
		b.Run(tc.name, func(b *testing.B) {
			b.SetBytes(size)
			b.ReportAllocs()

			done := errors.New("completed benchmark")
			frames := 0

			err := ReceiveEntropyPrefix(b.Context(), endpoint, tc.prefix, func(frame StreamFrame) error {
				if len(frame.Data) != tc.retained || frame.PayloadBytes() != size {
					b.Fatalf("retained %d of %d bytes, want %d of %d", len(frame.Data), frame.PayloadBytes(), tc.retained, size)
				}

				frame.Release()

				frames++

				if frames == 1 {
					// Exclude the handshake and populate the synchronous receiver's buffer pool.
					b.ResetTimer()
				} else if frames-1 == b.N {
					b.StopTimer()
					return done
				}

				return nil
			})
			if !errors.Is(err, done) {
				b.Fatalf("stream stopped early: %v", err)
			}
		})
	}
}
