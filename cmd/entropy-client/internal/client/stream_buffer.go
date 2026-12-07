package client

import (
	"errors"
	"fmt"
	"io"
	"math"
	"net/url"
	"strconv"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

type frameLease struct {
	once sync.Once
	pool chan []byte
	data []byte
}

func (l *frameLease) release() {
	l.once.Do(func() {
		select {
		case l.pool <- l.data:
		default:
		}

		l.data = nil
	})
}

type streamSettings struct {
	frameSize int
	prefix    int // Retained analysis bytes for a known-size frame. Zero keeps the whole frame.
	idle      time.Duration
}

// A validated request size avoids incremental buffer growth. The cadence also
// covers slow streams, including custom endpoints with intervals above a minute.
func parseStreamSettings(endpoint string) (streamSettings, error) {
	u, err := url.Parse(endpoint)
	if err != nil {
		return streamSettings{}, errors.New("invalid WebSocket endpoint URL")
	}

	query := u.Query()
	cadence, _ := time.ParseDuration(query.Get("refresh") + "ms")
	settings := streamSettings{idle: StreamReadTimeout(cadence, 30*time.Second)}

	values, present := query["bytes"]
	if !present {
		return settings, nil
	}

	if len(values) != 1 {
		return streamSettings{}, errors.New("bytes must be supplied once")
	}

	n, err := strconv.Atoi(values[0])
	if err != nil || n < 1 || n > maxEntropyBytes {
		return streamSettings{}, fmt.Errorf("bytes must be between 1 and %d", maxEntropyBytes)
	}

	settings.frameSize = n

	return settings, nil
}

// StreamReadTimeout allows three requested frame intervals, bounded below by
// the caller's minimum when the cadence is fast or unspecified.
func StreamReadTimeout(cadence, minimum time.Duration) time.Duration {
	if cadence <= minimum/3 {
		return minimum
	}

	return 3 * min(cadence, time.Duration(math.MaxInt64/3))
}

// All methods run on the WebSocket reader goroutine. Renewing before blocking
// excludes time spent waiting for the local consumer. Reuse one deadline for a
// short window so a fast stream doesn't reprogram the socket timer per packet.
type streamReader struct {
	conn      *websocket.Conn
	idle      time.Duration
	renewAt   time.Time
	payload   io.Reader
	tailBytes int
	scratch   []byte
}

func (r *streamReader) renewDeadline() error {
	now := time.Now()
	if now.Before(r.renewAt) {
		return nil
	}

	r.renewAt = now.Add(min(time.Second, r.idle/10))

	return r.conn.SetReadDeadline(r.renewAt.Add(r.idle))
}

func (r *streamReader) Read(p []byte) (int, error) {
	if err := r.renewDeadline(); err != nil {
		return 0, err
	}

	return r.payload.Read(p)
}

func (r *streamReader) readFrame(pool chan []byte, size int) (StreamFrame, error) {
	if err := r.renewDeadline(); err != nil {
		return StreamFrame{}, err
	}

	kind, payload, err := r.conn.NextReader()
	if err != nil {
		return StreamFrame{}, err
	}

	if kind != websocket.BinaryMessage {
		return StreamFrame{}, errors.New("expected a binary entropy message")
	}

	r.payload = payload
	if size == 0 {
		data, err := io.ReadAll(r)

		return StreamFrame{Data: data}, err
	}

	var buf []byte

	select {
	case buf = <-pool:
	default:
		buf = make([]byte, size-r.tailBytes)
	}

	if err := r.readSizedPayload(buf); err != nil {
		return StreamFrame{}, err
	}

	return StreamFrame{
		Data:         buf,
		lease:        &frameLease{pool: pool, data: buf},
		drainedBytes: r.tailBytes,
	}, nil
}

// Validate the entire binary message before delivering the retained bytes.
// Reads through r renew the idle deadline during a slow, fragmented message.
func (r *streamReader) readSizedPayload(buf []byte) error {
	if _, err := io.ReadFull(r, buf); err != nil {
		return err
	}

	for remaining := r.tailBytes; remaining > 0; {
		chunk := r.scratch[:min(remaining, len(r.scratch))]
		if _, err := io.ReadFull(r, chunk); err != nil {
			if err == io.EOF {
				return io.ErrUnexpectedEOF
			}

			return err
		}

		remaining -= len(chunk)
	}

	// Read the boundary even if the requested byte count ends on a fragment.
	var extra [1]byte
	if n, err := io.ReadFull(r, extra[:]); n != 0 || err != io.EOF {
		if err != nil && err != io.EOF {
			return err
		}

		return errors.New("entropy message exceeds requested size")
	}

	return nil
}
