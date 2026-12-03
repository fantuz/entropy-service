package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
)

func TestByteFrameFormats(t *testing.T) {
	data := bytes.Repeat([]byte{0, 1, 0x7f, 0x80, 0xff}, 107)
	digest := sha256.Sum256(data)

	for _, format := range []byteFrameFormat{byteFrameJSON, byteFrameCompact, byteFramePreview, byteFrameHash} {
		t.Run(string(format), func(t *testing.T) {
			var output bytes.Buffer

			if err := encodeByteFrame(&output, data, format); err != nil {
				t.Fatal(err)
			}

			checkByteFormat(t, format, output.Bytes(), data, digest)
		})
	}
}

func TestJSONFrameWireCompatibility(t *testing.T) {
	// Cross both the output buffer boundary and all three Base64 tail lengths.
	for _, size := range []int{1, 2048, 65535, 65536, 65537} {
		data := make([]byte, size)
		for i := range data {
			data[i] = byte(i)
		}

		digest := sha256.Sum256(data)

		var want, got bytes.Buffer

		err := json.NewEncoder(&want).Encode(EntropyDataFrame{
			Hex: hex.EncodeToString(data), Base64: base64.StdEncoding.EncodeToString(data),
			Hash: hex.EncodeToString(digest[:]),
		})
		if err != nil {
			t.Fatal(err)
		}

		if err := encodeByteFrame(&got, data, byteFrameJSON); err != nil || !bytes.Equal(got.Bytes(), want.Bytes()) {
			t.Fatalf("%d sample bytes: legacy JSON wire bytes differ, err=%v", size, err)
		}
	}
}

// A connection encodes every frame with one encoder. These sample sizes move
// the end of the text across the whole scratch buffer, including the offsets
// that leave no room for the digest, and none of them may cost an allocation
// beyond the digest itself.
func TestJSONFrameEncoderReuseAcrossScratchOffsets(t *testing.T) {
	// A sample byte becomes 10/3 bytes of text.
	period := jsonScratchBytes * 3 / 10
	data := make([]byte, 2*period+64)

	for i := range data {
		data[i] = byte(i * 7)
	}

	encoder := newByteFrameEncoder(byteFrameJSON)

	var got bytes.Buffer

	got.Grow(4 * len(data))

	for size := period - 64; size <= len(data); size++ {
		sample := data[:size]
		digest := sha256.Sum256(sample)
		want := `{"hex":"` + hex.EncodeToString(sample) + `","base64":"` + base64.StdEncoding.EncodeToString(sample) +
			`","hash":"` + hex.EncodeToString(digest[:]) + "\"}\n"

		var err error

		allocations := testing.AllocsPerRun(1, func() {
			got.Reset()

			err = encoder.encode(&got, sample)
		})

		if err != nil || got.String() != want {
			t.Fatalf("%d sample bytes: reused encoder wrote different JSON, err=%v", size, err)
		}

		if allocations > 1 {
			t.Fatalf("%d sample bytes: frame cost %.0f allocations", size, allocations)
		}
	}
}

func TestPreviewFrameBoundaries(t *testing.T) {
	for _, size := range []int{1, 255, 256, 257, 8 << 20} {
		data := bytes.Repeat([]byte{0x5a}, size)

		var out bytes.Buffer
		if err := encodeByteFrame(&out, data, byteFramePreview); err != nil {
			t.Fatal(err)
		}

		checkByteFormat(t, byteFramePreview, out.Bytes(), data, sha256.Sum256(data))
	}

	w := &limitedFrameWriter{remaining: 36}
	if err := encodeByteFrame(w, []byte{42}, byteFramePreview); !errors.Is(err, io.ErrClosedPipe) {
		t.Fatalf("preview write error = %v", err)
	}
}

func TestJSONFrameWriteFailure(t *testing.T) {
	data := make([]byte, 128<<10)
	// Fail in each encoding and on the final flush.
	for _, limit := range []int{100, 2*len(data) + 100, 2*len(data) + base64.StdEncoding.EncodedLen(len(data)) + 40} {
		w := &limitedFrameWriter{remaining: limit}
		if err := encodeByteFrame(w, data, byteFrameJSON); !errors.Is(err, io.ErrClosedPipe) {
			t.Fatalf("failure after %d bytes: got %v", limit, err)
		}
	}
}

type limitedFrameWriter struct{ remaining int }

func (w *limitedFrameWriter) Write(data []byte) (int, error) {
	if len(data) > w.remaining {
		return w.remaining, io.ErrClosedPipe
	}

	w.remaining -= len(data)

	return len(data), nil
}

func checkByteFormat(t *testing.T, format byteFrameFormat, payload, data []byte, digest [32]byte) {
	t.Helper()

	if format == byteFramePreview {
		prefix := data[:min(len(data), 256)]
		if len(payload) != 36+len(prefix) || int(binary.BigEndian.Uint32(payload[:4])) != len(data) ||
			!bytes.Equal(payload[4:36], digest[:]) || !bytes.Equal(payload[36:], prefix) {
			t.Fatal("preview length, full-sample digest or prefix differs")
		}

		return
	}

	if format == byteFrameCompact {
		if len(payload) != sha256.Size+len(data) || !bytes.Equal(payload[:sha256.Size], digest[:]) ||
			!bytes.Equal(payload[sha256.Size:], data) {
			t.Fatal("compact message did not contain the full digest followed by the raw sample")
		}

		return
	}

	var fields map[string]json.RawMessage
	if err := json.Unmarshal(payload, &fields); err != nil {
		t.Fatal(err)
	}

	if format == byteFrameHash {
		var frame struct {
			Hash  string `json:"hash"`
			Bytes int    `json:"bytes"`
		}
		if err := json.Unmarshal(payload, &frame); err != nil || len(fields) != 2 ||
			frame.Hash != hex.EncodeToString(digest[:]) || frame.Bytes != len(data) {
			t.Fatal("hash response contains raw encodings or incorrect sample metadata")
		}

		return
	}

	var frame EntropyDataFrame
	if err := json.Unmarshal(payload, &frame); err != nil || len(fields) != 3 ||
		frame.Hex != hex.EncodeToString(data) || frame.Base64 != base64.StdEncoding.EncodeToString(data) ||
		frame.Hash != hex.EncodeToString(digest[:]) {
		t.Fatal("legacy JSON schema or content changed")
	}
}

func TestByteFrameFormatValidation(t *testing.T) {
	for _, query := range []string{"format=", "format=raw", "format=compact&format=json", "format=hash&format=hash"} {
		values, err := url.ParseQuery(query)
		if err != nil {
			t.Fatal(err)
		}

		if _, err := parseByteFrameFormat(values); err == nil {
			t.Fatalf("accepted ambiguous or invalid format %q", query)
		}

		budget := newWebSocketBudget(1, 1<<20)
		w := httptest.NewRecorder()
		wsBytesHandler(observableTestDRBG(t), 1, 64, budget)(w,
			httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/bytes?"+query, nil))

		if w.Code != http.StatusBadRequest || !strings.Contains(w.Body.String(), "format") || budget.usage().Active != 0 {
			t.Fatal("invalid format reached admission or WebSocket upgrade")
		}
	}
}

func TestByteFormatsUsePrivateGeneratorsAndReleaseBudget(t *testing.T) {
	for _, algorithm := range []drbg.Algorithm{drbg.ChaCha20, drbg.AES256CTR} {
		for _, format := range []byteFrameFormat{byteFrameCompact, byteFramePreview, byteFrameHash} {
			t.Run(algorithm.String()+"/"+string(format), func(t *testing.T) {
				seed := bytes.Repeat([]byte{0x5a}, 64)

				parent, err := drbg.NewDRBGWithAlgorithm(seed, algorithm)
				if err != nil {
					t.Fatal(err)
				}

				defer func() { _ = parent.Close() }()

				reference, err := drbg.NewDRBGWithAlgorithm(seed, algorithm)
				if err != nil {
					t.Fatal(err)
				}
				defer func() { _ = reference.Close() }()

				budget := newWebSocketBudget(4, 1<<20)

				server := httptest.NewServer(wsBytesHandler(&parent, 1, 4096, budget))
				defer server.Close()
				defer waitBudgetActive(t, budget, 0)

				for _, path := range []string{"/bytes", "/colors"} {
					conn := budgetConnect(t, server, path+"?bytes=4096&format="+string(format))
					defer conn.Close()

					_ = conn.SetReadDeadline(time.Now().Add(3 * time.Second))

					child, err := drbg.NewConnectionDRBG(&reference)
					if err != nil {
						t.Fatal(err)
					}
					defer func() { _ = child.Close() }()

					for range 2 {
						kind, payload, err := conn.ReadMessage()
						if err != nil {
							t.Fatal(err)
						}

						if (format != byteFrameHash && kind != websocket.BinaryMessage) ||
							(format == byteFrameHash && kind != websocket.TextMessage) {
							t.Fatal("incorrect WebSocket message type")
						}

						want := make([]byte, 4096)
						if _, err := io.ReadFull(&child, want); err != nil {
							t.Fatal(err)
						}

						checkByteFormat(t, format, payload, want, sha256.Sum256(want))
					}

					if budget.usage().Reserved != wsByteReservation(4096, false) {
						t.Fatal("non-JSON mode reserved the JSON encoder allowance")
					}

					_ = conn.Close()

					waitBudgetActive(t, budget, 0)
				}
			})
		}
	}
}

func TestByteFormatMemoryAdmission(t *testing.T) {
	for _, secure := range []bool{false, true} {
		budget := newWebSocketBudget(4, 2<<20)
		server := budgetTestServer(t, budget, secure)

		// A sample as large as the whole budget cannot fit in any format.
		for _, path := range []string{"/bytes?bytes=2097152", "/colors?bytes=2097152&format=compact", "/bytes?bytes=2097152&format=preview"} {
			budgetReject(t, server, path, http.StatusRequestEntityTooLarge)
		}

		// One MiB fits in every format. Each keeps one raw sample plus fixed
		// overhead; JSON adds its bounded encoder scratch, never a multiple of
		// the sample.
		for path, jsonFrame := range map[string]bool{
			"/bytes?bytes=1048576": true, "/colors?bytes=1048576&format=json": true,
			"/bytes?bytes=1048576&format=compact": false, "/bytes?bytes=1048576&format=preview": false,
			"/colors?bytes=1048576&format=hash": false,
		} {
			conn := budgetConnect(t, server, path)
			if usage := budget.usage(); usage.Reserved != wsByteReservation(1<<20, jsonFrame) {
				t.Fatalf("%s: incorrect reservation: %+v", path, usage)
			}

			_ = conn.Close()

			waitBudgetActive(t, budget, 0)
		}
	}
}

func BenchmarkByteFrameFormats(b *testing.B) {
	for _, size := range []int{2 << 10, 512 << 10, 8 << 20} {
		for _, format := range []byteFrameFormat{byteFrameJSON, byteFrameCompact, byteFramePreview, byteFrameHash} {
			b.Run(fmt.Sprintf("%dKiB/%s", size>>10, format), func(b *testing.B) {
				data := bytes.Repeat([]byte{0x5a}, size)
				encoder := newByteFrameEncoder(format) // One per connection, as in wsBytesHandler.

				b.SetBytes(int64(size))
				b.ReportAllocs()

				for b.Loop() {
					if err := encoder.encode(io.Discard, data); err != nil {
						b.Fatal(err)
					}
				}
			})
		}
	}
}
