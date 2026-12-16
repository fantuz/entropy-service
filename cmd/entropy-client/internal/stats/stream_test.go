package stats

import (
	"bytes"
	"context"
	"crypto/rand"
	"errors"
	"io"
	"testing"
	"testing/iotest"
	"time"
)

func TestReaderStopsAtCancellationOrSourceError(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	input := bytes.NewReader([]byte{1, 2, 3, 4})

	var calls int

	err := RunFromReader(ctx, input, 2, 0, func(result StreamResult) {
		calls++

		if result.TotalBytes != 2 {
			t.Fatalf("unexpected byte count %d", result.TotalBytes)
		}

		cancel()
	})
	if !errors.Is(err, context.Canceled) || input.Len() != 2 || calls != 1 {
		t.Fatalf("cancellation: err=%v remaining=%d calls=%d", err, input.Len(), calls)
	}

	source := io.MultiReader(input, iotest.ErrReader(io.ErrUnexpectedEOF))

	err = RunFromReader(t.Context(), source, 2, 4, func(StreamResult) {
		t.Fatal("failed reader reported a complete sample")
	})
	if !errors.Is(err, io.ErrUnexpectedEOF) {
		t.Fatalf("lost read failure: %v", err)
	}
}

func TestRunFromReader(t *testing.T) {
	// synthetic random data
	buf := make([]byte, 1<<16) // 64 KB
	_, _ = rand.Read(buf)

	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	called := 0

	err := RunFromReader(ctx, bytes.NewReader(buf), 4096, 16*4096, func(r StreamResult) {
		called++
		// expect some entropy > 7.5 for crypto/rand
		if r.Shannon < 7.5 {
			t.Fatalf("expected high entropy, got %.4f", r.Shannon)
		}
	})
	if err != nil {
		t.Fatalf("run failed: %v", err)
	}

	if called == 0 {
		t.Fatalf("callback not invoked")
	}
}
