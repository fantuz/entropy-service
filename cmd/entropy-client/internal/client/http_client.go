package client

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/diag"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/metrics"
)

// The same payload bound applies to HTTP bodies and WebSocket messages.
const maxEntropyBytes = 1 << 25 // 32 MiB

const (
	pullBufferSlots       = 3
	pullBufferRetainBytes = 32 << 20
)

// ErrEntropyTooLarge means the response exceeded the client's payload limit.
var ErrEntropyTooLarge = errors.New("entropy response exceeds 32 MiB limit")

// ErrInsecureRedirect means an HTTPS request tried to redirect to plaintext.
var ErrInsecureRedirect = errors.New("refusing redirect from HTTPS to an insecure endpoint")

var entropyHTTPClient = &http.Client{
	Timeout:       30 * time.Second,
	CheckRedirect: checkEntropyRedirect,
	Transport: &http.Transport{
		Proxy: http.ProxyFromEnvironment,
		DialContext: (&net.Dialer{
			Timeout:   5 * time.Second,
			KeepAlive: 30 * time.Second,
		}).DialContext,
		IdleConnTimeout:     60 * time.Second,
		TLSHandshakeTimeout: 5 * time.Second,
	},
}

func checkEntropyRedirect(req *http.Request, via []*http.Request) error {
	const secureScheme = "https"

	// net/http prepares Referer from the previous URL before this callback.
	// Entropy requests have no use for it, and its query can carry credentials.
	req.Header.Del("Referer")

	// A custom policy replaces net/http's default ten-request limit.
	if len(via) >= 10 {
		return errors.New("stopped after 10 redirects")
	}

	if len(via) > 0 && via[len(via)-1].URL.Scheme == secureScheme && req.URL.Scheme != secureScheme {
		return ErrInsecureRedirect
	}

	return nil
}

// PullFrameReader owns a bounded response-buffer pool for one HTTP acquisition
// loop. Frames remain owned by the caller until Release. Its zero value disables
// reuse, which preserves FetchEntropy's independently owned result.
type PullFrameReader struct {
	free     chan []byte
	poolSize int
}

// NewBufferedPullFrameReader retains at most 32 MiB across no more than three
// idle buffers. The slots cover the producer, one queued frame and the consumer
// for ordinary sizes without allowing three maximum-sized buffers to linger.
func NewBufferedPullFrameReader(quantity int64) PullFrameReader {
	if quantity < 1 || quantity > maxEntropyBytes {
		return PullFrameReader{}
	}

	slots := min(pullBufferSlots, pullBufferRetainBytes/int(quantity))
	if slots < 1 {
		return PullFrameReader{}
	}

	return PullFrameReader{free: make(chan []byte, slots), poolSize: int(quantity)}
}

func (r PullFrameReader) recycle(data []byte) {
	if r.free == nil || len(data) > r.poolSize || cap(data) != r.poolSize {
		return
	}

	select {
	case r.free <- data[:r.poolSize]:
	default:
	}
}

// FetchEntropy requests `quantity` bytes from `endpoint` and returns an
// independently owned result. The function takes a context so callers can
// cancel or set a deadline.
func FetchEntropy(ctx context.Context, endpoint string, quantity int64) ([]byte, error) {
	frame, err := (PullFrameReader{}).Fetch(ctx, endpoint, quantity)

	return frame.Data, err
}

// Fetch reads one response. The caller must Release a successful leased frame
// after its last use. Only an exact, fixed-length response can borrow storage.
func (r PullFrameReader) Fetch(ctx context.Context, endpoint string, quantity int64) (StreamFrame, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return StreamFrame{}, err
	}

	resp, err := entropyHTTPClient.Do(req)
	if err != nil {
		return StreamFrame{}, &requestError{cause: err}
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		body, _ := io.ReadAll(io.LimitReader(resp.Body, 256))

		return StreamFrame{}, &HTTPStatusError{Code: resp.StatusCode, Body: string(body), RetryAfter: retryAfter(resp.Header.Get("Retry-After"), time.Now())}
	}

	eligible := r.free != nil && r.poolSize == int(quantity) && quantity > 0 &&
		resp.ContentLength == quantity && !resp.Uncompressed &&
		resp.Header.Get("Content-Encoding") == "" && len(resp.TransferEncoding) == 0

	var spare []byte

	if eligible {
		select {
		case spare = <-r.free:
		default:
		}
	}

	data, reusable, err := readPullBodyBuffered(resp.Body, resp.ContentLength, quantity, spare, eligible)
	if err != nil {
		if reusable {
			r.recycle(data)
		} else {
			r.recycle(spare)
		}

		return StreamFrame{}, err
	}

	if len(data) > maxEntropyBytes {
		r.recycle(spare)

		return StreamFrame{}, ErrEntropyTooLarge
	}

	metrics.AddClientBytesReceived(uint64(len(data)))

	if diag.ClientRateMeter != nil {
		diag.ClientRateMeter.Update(len(data))
	}

	frame := StreamFrame{Data: data}
	if eligible && reusable {
		frame.lease = &frameLease{pool: r.free, data: data}
	} else {
		r.recycle(spare)
	}

	return frame, nil
}

func readPullBodyBuffered(body io.Reader, length, requested int64, spare []byte, allowReuse bool) ([]byte, bool, error) {
	if length > maxEntropyBytes {
		return nil, false, ErrEntropyTooLarge
	}

	// The caller checks for the extra byte before counting a response.
	limited := io.LimitReader(body, maxEntropyBytes+1)

	if allowReuse && length == requested && length > 0 {
		const prefixSize = 32 << 10

		data := spare
		borrowed := int64(len(data)) == length
		readFrom := 0

		if !borrowed {
			prefix := make([]byte, min(int(length), prefixSize))

			n, err := io.ReadFull(limited, prefix)
			if err != nil {
				if err == io.EOF {
					err = io.ErrUnexpectedEOF
				}

				return prefix[:n], false, err
			}

			if int64(len(prefix)) == length {
				data = prefix
			} else {
				data = make([]byte, int(length))
				copy(data, prefix)
			}

			readFrom = len(prefix)
		}

		n, err := io.ReadFull(limited, data[readFrom:])
		if err != nil {
			if err == io.EOF {
				err = io.ErrUnexpectedEOF
			}

			return data[:readFrom+n], true, err
		}

		var extra [1]byte

		n, err = io.ReadFull(limited, extra[:])
		if n == 0 && err == io.EOF {
			return data, true, nil
		}

		if err != nil && err != io.EOF {
			return data, true, err
		}

		// A custom transport can violate Content-Length. Preserve the legacy
		// bounded-body behavior without lending its resized result to the pool.
		result := make([]byte, len(data), min(maxEntropyBytes+1, len(data)+bytes.MinRead))
		copy(result, data)

		if n > 0 {
			result = append(result, extra[0])
		}

		remainder, readErr := io.ReadAll(limited)
		result = append(result, remainder...)

		return result, false, readErr
	}

	const prefix = 32 << 10
	if length <= prefix || length != requested {
		data, err := io.ReadAll(limited)

		return data, false, err
	}

	// Require a matching request and actual incoming data before reserving a
	// large result. A stalled peer cannot trigger the allocation with headers alone.
	buf := bytes.NewBuffer(make([]byte, 0, prefix+bytes.MinRead))
	if _, err := buf.ReadFrom(io.LimitReader(limited, prefix)); err != nil || buf.Len() < prefix {
		return buf.Bytes(), false, err
	}

	// Leave room for the overflow check and ReadFrom's final EOF read.
	buf.Grow(int(length) - buf.Len() + 1 + bytes.MinRead)
	_, err := buf.ReadFrom(limited)

	return buf.Bytes(), false, err
}
