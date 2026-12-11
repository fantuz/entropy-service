package client

import (
	"bytes"
	"compress/gzip"
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"testing"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/diag"
)

func fetchSizedFrame(tb testing.TB, reader PullFrameReader, body *sizeTestBody, size int64) StreamFrame {
	tb.Helper()

	*body = sizeTestBody{remaining: size}

	frame, err := reader.Fetch(tb.Context(), "http://entropy.test/", size)
	if err != nil || int64(len(frame.Data)) != size || frame.lease == nil || !body.closed {
		tb.Fatalf("bad leased frame: len=%d lease=%v closed=%t err=%v", len(frame.Data), frame.lease != nil, body.closed, err)
	}

	return frame
}

func TestPullFrameReaderOwnershipAndRetentionBound(t *testing.T) {
	const size = 64 << 10

	original := entropyHTTPClient

	t.Cleanup(func() { entropyHTTPClient = original })

	body := &sizeTestBody{}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: body}}
	reader := NewBufferedPullFrameReader(size)

	frames := make([]StreamFrame, pullBufferSlots+1)

	addresses := make(map[*byte]bool, len(frames))
	for i := range frames {
		frames[i] = fetchSizedFrame(t, reader, body, size)

		address := &frames[i].Data[0]
		if addresses[address] {
			t.Fatal("outstanding frame storage was reused")
		}

		addresses[address] = true
	}

	firstAddress := &frames[0].Data[0]
	duplicate := frames[0]
	frames[0].Release()
	duplicate.Release()

	if len(reader.free) != 1 {
		t.Fatalf("duplicate release returned %d buffers, want one", len(reader.free))
	}

	reused := fetchSizedFrame(t, reader, body, size)
	if &reused.Data[0] != firstAddress {
		t.Fatal("released storage was not reused")
	}

	for _, frame := range frames[1:] {
		frame.Release()
	}

	reused.Release()

	if len(reader.free) != cap(reader.free) {
		t.Fatalf("retained %d buffers, want bounded capacity %d", len(reader.free), cap(reader.free))
	}

	*body = sizeTestBody{remaining: size}

	legacyA, err := FetchEntropy(t.Context(), "http://entropy.test/", size)
	if err != nil {
		t.Fatal(err)
	}

	*body = sizeTestBody{remaining: size}

	legacyB, err := FetchEntropy(t.Context(), "http://entropy.test/", size)
	if err != nil {
		t.Fatal(err)
	}

	if &legacyA[0] == &legacyB[0] {
		t.Fatal("FetchEntropy results do not have independent ownership")
	}
}

func TestPullFrameReaderRetentionBudget(t *testing.T) {
	for _, tc := range []struct {
		name     string
		quantity int64
		slots    int
	}{
		{"invalid zero", 0, 0},
		{"invalid oversized", maxEntropyBytes + 1, 0},
		{"small", 64 << 10, 3},
		{"eight MiB", 8 << 20, 3},
		{"sixteen MiB", 16 << 20, 2},
		{"maximum", maxEntropyBytes, 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			reader := NewBufferedPullFrameReader(tc.quantity)
			if cap(reader.free) != tc.slots {
				t.Fatalf("got %d slots, want %d", cap(reader.free), tc.slots)
			}

			if retained := cap(reader.free) * reader.poolSize; retained > pullBufferRetainBytes {
				t.Fatalf("retention %d exceeds %d-byte budget", retained, pullBufferRetainBytes)
			}
		})
	}
}

func TestPullFrameReaderPoolsArePrivateAndSizeSpecific(t *testing.T) {
	const size = 64 << 10

	original := entropyHTTPClient

	t.Cleanup(func() { entropyHTTPClient = original })

	body := &sizeTestBody{}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: body}}
	firstReader := NewBufferedPullFrameReader(size)
	secondReader := NewBufferedPullFrameReader(size)

	first := fetchSizedFrame(t, firstReader, body, size)
	firstAddress := &first.Data[0]
	first.Release()

	second := fetchSizedFrame(t, secondReader, body, size)
	if &second.Data[0] == firstAddress {
		t.Fatal("independent acquisition loops shared retained storage")
	}

	if len(firstReader.free) != 1 || len(secondReader.free) != 0 {
		t.Fatalf("private pools changed unexpectedly: first=%d second=%d", len(firstReader.free), len(secondReader.free))
	}

	second.Release()

	const smaller = size / 2

	smallerBody := &sizeTestBody{remaining: smaller}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: smaller, body: smallerBody}}

	frame, err := firstReader.Fetch(t.Context(), "http://entropy.test/", smaller)
	if err != nil || len(frame.Data) != smaller || frame.lease != nil {
		t.Fatalf("different-size response changed or entered the pool: len=%d lease=%v err=%v", len(frame.Data), frame.lease != nil, err)
	}

	if len(firstReader.free) != 1 {
		t.Fatalf("different-size fetch consumed the configured pool: free=%d", len(firstReader.free))
	}
}

type pullErrorBody struct {
	remaining int
	err       error
	closed    bool
}

func (b *pullErrorBody) Read(p []byte) (int, error) {
	if b.remaining == 0 {
		return 0, b.err
	}

	n := min(len(p), b.remaining)
	clear(p[:n])
	b.remaining -= n

	return n, nil
}

func (b *pullErrorBody) Close() error {
	b.closed = true
	return nil
}

type pullBodyTransport struct {
	length           int64
	body             io.ReadCloser
	header           http.Header
	uncompressed     bool
	transferEncoding []string
}

func (transport pullBodyTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	header := transport.header
	if header == nil {
		header = make(http.Header)
	}

	return &http.Response{
		StatusCode:       http.StatusOK,
		Header:           header,
		Body:             transport.body,
		Request:          req,
		ContentLength:    transport.length,
		Uncompressed:     transport.uncompressed,
		TransferEncoding: transport.transferEncoding,
	}, nil
}

func TestPullFrameReaderRecyclesEveryFailurePath(t *testing.T) {
	const size = 64 << 10

	original := entropyHTTPClient

	t.Cleanup(func() { entropyHTTPClient = original })

	reader := NewBufferedPullFrameReader(size)
	body := &sizeTestBody{}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: body}}
	warm := fetchSizedFrame(t, reader, body, size)
	warmAddress := &warm.Data[0]
	warm.Release()

	coldReader := NewBufferedPullFrameReader(size)
	coldFailure := &pullErrorBody{remaining: 40 << 10, err: errors.New("cold read failed")}
	entropyHTTPClient = &http.Client{Transport: pullBodyTransport{length: size, body: coldFailure}}
	before := diag.ClientRateMeter.Total()

	if frame, err := coldReader.Fetch(t.Context(), "http://entropy.test/", size); err == nil || frame.Data != nil || len(coldReader.free) != 1 {
		t.Fatalf("newly allocated failed buffer was not recycled: frame=%+v free=%d err=%v", frame, len(coldReader.free), err)
	}

	if diag.ClientRateMeter.Total() != before {
		t.Fatal("failed response was counted as received entropy")
	}

	for _, tc := range []struct {
		name string
		err  error
	}{
		{"read error", errors.New("read failed")},
		{"cancellation", context.Canceled},
	} {
		t.Run(tc.name, func(t *testing.T) {
			failedBody := &pullErrorBody{remaining: 1024, err: tc.err}
			entropyHTTPClient = &http.Client{Transport: pullBodyTransport{length: size, body: failedBody}}
			before := diag.ClientRateMeter.Total()

			frame, fetchErr := reader.Fetch(t.Context(), "http://entropy.test/", size)
			if !errors.Is(fetchErr, tc.err) || frame.Data != nil || !failedBody.closed || len(reader.free) != 1 {
				t.Fatalf("failed fetch leaked storage: frame=%+v free=%d closed=%t err=%v", frame, len(reader.free), failedBody.closed, fetchErr)
			}

			if diag.ClientRateMeter.Total() != before {
				t.Fatal("failed response was counted as received entropy")
			}

			body = &sizeTestBody{}
			entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: body}}

			next := fetchSizedFrame(t, reader, body, size)
			if &next.Data[0] != warmAddress {
				t.Fatal("storage was lost after a failed fetch")
			}

			next.Release()
		})
	}

	shortBody := &sizeTestBody{remaining: size - 1}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: shortBody}}

	frame, err := reader.Fetch(t.Context(), "http://entropy.test/", size)
	if !errors.Is(err, io.ErrUnexpectedEOF) || frame.Data != nil || len(reader.free) != 1 || !shortBody.closed {
		t.Fatalf("truncated body lost storage or succeeded: free=%d closed=%t err=%v", len(reader.free), shortBody.closed, err)
	}

	extraBody := &sizeTestBody{remaining: size + 1}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: extraBody}}

	frame, err = reader.Fetch(t.Context(), "http://entropy.test/", size)
	if err != nil || len(frame.Data) != size+1 || frame.lease != nil || len(reader.free) != 1 || !extraBody.closed {
		t.Fatalf("mismatched body was pooled or lost storage: len=%d lease=%v free=%d err=%v", len(frame.Data), frame.lease != nil, len(reader.free), err)
	}
}

func TestPullFrameReaderRequiresPlainFixedLengthMetadata(t *testing.T) {
	const size = 64 << 10

	original := entropyHTTPClient

	t.Cleanup(func() { entropyHTTPClient = original })

	reader := NewBufferedPullFrameReader(size)
	warmBody := &sizeTestBody{}
	entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: warmBody}}
	warm := fetchSizedFrame(t, reader, warmBody, size)
	warm.Release()

	for _, tc := range []struct {
		name      string
		transport pullBodyTransport
	}{
		{
			name: "content encoding",
			transport: pullBodyTransport{
				length: size,
				body:   &sizeTestBody{remaining: size},
				header: http.Header{"Content-Encoding": {"identity"}},
			},
		},
		{
			name:      "automatically decompressed",
			transport: pullBodyTransport{length: size, body: &sizeTestBody{remaining: size}, uncompressed: true},
		},
		{
			name: "transfer encoding",
			transport: pullBodyTransport{
				length:           size,
				body:             &sizeTestBody{remaining: size},
				transferEncoding: []string{"chunked"},
			},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			entropyHTTPClient = &http.Client{Transport: tc.transport}

			frame, err := reader.Fetch(t.Context(), "http://entropy.test/", size)
			if err != nil || len(frame.Data) != size || frame.lease != nil || len(reader.free) != 1 {
				t.Fatalf("encoded response was pooled or changed: len=%d lease=%v free=%d err=%v", len(frame.Data), frame.lease != nil, len(reader.free), err)
			}
		})
	}
}

func TestPullFrameReaderDoesNotPoolUnboundedEncodings(t *testing.T) {
	payload := bytes.Repeat([]byte("entropy"), 12<<10)

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/chunked":
			w.Header().Set("Trailer", "X-Complete")
			w.WriteHeader(http.StatusOK)

			if err := http.NewResponseController(w).Flush(); err != nil {
				t.Errorf("flush chunked response: %v", err)
				return
			}

			_, _ = w.Write(payload)
			w.Header().Set("X-Complete", "yes")
		case "/gzip":
			w.Header().Set("Content-Encoding", "gzip")
			writer := gzip.NewWriter(w)
			_, _ = writer.Write(payload)
			_ = writer.Close()
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()

	original := entropyHTTPClient
	entropyHTTPClient = server.Client()

	t.Cleanup(func() { entropyHTTPClient = original })

	reader := NewBufferedPullFrameReader(int64(len(payload)))
	for _, path := range []string{"/chunked", "/gzip"} {
		frame, err := reader.Fetch(t.Context(), server.URL+path, int64(len(payload)))
		if err != nil || !bytes.Equal(frame.Data, payload) || frame.lease != nil {
			t.Fatalf("%s changed or pooled an unbounded response: len=%d lease=%v err=%v", path, len(frame.Data), frame.lease != nil, err)
		}
	}

	if len(reader.free) != 0 {
		t.Fatalf("unbounded responses populated %d pool slots", len(reader.free))
	}
}

func BenchmarkFetchEntropySizedLeased(b *testing.B) {
	original := entropyHTTPClient

	b.Cleanup(func() { entropyHTTPClient = original })

	for _, size := range []int64{64 << 10, 8 << 20, maxEntropyBytes} {
		b.Run(strconv.FormatInt(size>>10, 10)+"KiB", func(b *testing.B) {
			body := &sizeTestBody{}
			entropyHTTPClient = &http.Client{Transport: sizeTestTransport{length: size, body: body}}
			reader := NewBufferedPullFrameReader(size)
			first := fetchSizedFrame(b, reader, body, size)
			first.Release()

			b.SetBytes(size)
			b.ReportAllocs()
			b.ResetTimer()

			for b.Loop() {
				frame := fetchSizedFrame(b, reader, body, size)
				frame.Release()
			}

			b.ReportMetric(float64(cap(reader.free)*reader.poolSize), "retained-max-B")
		})
	}
}
