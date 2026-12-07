package client

import (
	"context"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/diag"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/metrics"
)

// StreamFrame carries timing with its payload. ReceiveWait covers a complete
// message read, including waiting for the server; it is not network latency.
// Call Release after the last use of Data. Data must not be used after Release.
// Callers that retain frames without releasing them still receive owned buffers,
// but forfeit reuse. Copies share the same idempotent release operation.
type StreamFrame struct {
	Data         []byte // Complete payload or the analysis prefix requested by ReceiveEntropyPrefix.
	ReceiveWait  time.Duration
	CycleRuntime time.Duration // HTTP request pacing plus fetch; zero for WS.
	lease        *frameLease
	drainedBytes int // Fully read bytes following a retained analysis prefix.
}

// PayloadBytes counts the validated complete message, including a drained tail.
func (f StreamFrame) PayloadBytes() int {
	return len(f.Data) + f.drainedBytes
}

func (f StreamFrame) Release() {
	if f.lease != nil {
		f.lease.release()
	}
}

func StreamEntropy(ctx context.Context, endpoint string) (<-chan StreamFrame, error) {
	conn, settings, err := openEntropyStream(ctx, endpoint)
	if err != nil {
		return nil, err
	}

	out := make(chan StreamFrame, 1)
	go func() {
		defer close(out)

		_ = receiveStream(ctx, conn, settings, func(frame StreamFrame) error {
			select {
			case out <- frame:
				return nil
			case <-ctx.Done():
				frame.Release()
				return ctx.Err()
			}
		})
	}()

	return out, nil
}

// ReceiveEntropy synchronously delivers complete frames and returns the actual
// disconnect cause. consume owns each delivered lease, including on error.
// A caller can use one producer/queue across reconnects without adding buffers.
func ReceiveEntropy(ctx context.Context, endpoint string, consume func(StreamFrame) error) error {
	return ReceiveEntropyPrefix(ctx, endpoint, 0, consume)
}

// ReceiveEntropyPrefix validates the full message while retaining at most prefix
// bytes for the consumer. A zero prefix or unknown message size keeps all bytes.
func ReceiveEntropyPrefix(ctx context.Context, endpoint string, prefix int, consume func(StreamFrame) error) error {
	conn, settings, err := openEntropyStream(ctx, endpoint)
	if err != nil {
		return err
	}

	if prefix > 0 && prefix < settings.frameSize {
		settings.prefix = prefix
	}

	return receiveStream(ctx, conn, settings, consume)
}

func openEntropyStream(ctx context.Context, endpoint string) (*websocket.Conn, streamSettings, error) {
	settings, err := parseStreamSettings(endpoint)
	if err != nil {
		return nil, streamSettings{}, err
	}

	conn, err := dialWebSocket(ctx, endpoint)
	if err != nil {
		return nil, streamSettings{}, err
	}

	return conn, settings, nil
}

func receiveStream(ctx context.Context, conn *websocket.Conn, settings streamSettings, consume func(StreamFrame) error) error {
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	defer conn.Close()

	conn.SetReadLimit(maxEntropyBytes)
	reader := streamReader{conn: conn, idle: settings.idle}

	if settings.prefix > 0 {
		reader.tailBytes = settings.frameSize - settings.prefix
		reader.scratch = make([]byte, min(64<<10, reader.tailBytes))
	}

	// One queued frame, one reader and one consumer. Only the consumer returns
	// its buffer; the producer never overwrites a queued or retained payload.
	pool := make(chan []byte, 3)

	for ctx.Err() == nil {
		started := time.Now()
		frame, err := reader.readFrame(pool, settings.frameSize)
		frame.ReceiveWait = time.Since(started)

		if err != nil {
			if ctx.Err() != nil {
				return ctx.Err()
			}

			return &streamReadError{cause: err}
		}

		size := frame.PayloadBytes()
		if diag.ClientRateMeter != nil {
			diag.ClientRateMeter.Update(size)
		}

		metrics.AddClientBytesReceived(uint64(size))
		metrics.IncClientWSSMessages()

		if err := consume(frame); err != nil {
			return err
		}
	}

	return ctx.Err()
}
