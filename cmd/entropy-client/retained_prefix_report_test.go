package main

import (
	"bytes"
	"errors"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestRetainedPrefixHeadlessReports(t *testing.T) {
	const frameBytes = 256

	frames := [][]byte{make([]byte, frameBytes), bytes.Repeat([]byte{0xff}, frameBytes)}
	for i := range frames[0] {
		frames[0][i] = byte(i)
	}

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var upgrader websocket.Upgrader

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		for _, frame := range frames {
			if err := conn.WriteMessage(websocket.BinaryMessage, frame); err != nil {
				return
			}
		}

		if err := conn.WriteMessage(websocket.CloseMessage, websocket.FormatCloseMessage(websocket.CloseNormalClosure, "")); err == nil {
			_, _, _ = conn.ReadMessage() // Complete the closing handshake.
		}
	}))
	defer server.Close()

	endpoint := "ws" + strings.TrimPrefix(server.URL, "http")

	for _, tc := range []struct {
		name          string
		cap, analysed int
		shannon       float64
	}{
		{"prefix", 32, 32, 5},
		{"whole", 0, frameBytes, 8},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cfg := experimentConfig(modeStream, endpoint, filepath.Join(t.TempDir(), "report.jsonl"))
			cfg.Slice = frameBytes
			cfg.AnalysisBytes = tc.cap
			cfg.AnalysisInterval = time.Hour
			cfg.ReportWaterfall = true
			cfg.Duration = 0
			err := runConfigured(t.Context(), cfg)

			var closeErr *websocket.CloseError
			if !errors.As(err, &closeErr) || closeErr.Code != websocket.CloseNormalClosure {
				t.Fatalf("expected a normal WebSocket close after both frames, got %v", err)
			}

			records := readReport(t, cfg.ReportPath)
			if len(records) != 4 {
				t.Fatalf("expected one sample, got %d report records", len(records))
			}

			sample := decodeRecord[sampleRecord](t, records[2])
			if sample.FrameBytes != frameBytes || sample.SampleBytes != tc.analysed || sample.Shannon != tc.shannon || !bytes.Equal(sample.WaterfallPrefix, frames[0][:tc.analysed]) {
				t.Fatalf("wrong statistics or visible prefix: frame=%d sample=%d Shannon=%v waterfall=%x", sample.FrameBytes, sample.SampleBytes, sample.Shannon, sample.WaterfallPrefix)
			}

			s := decodeRecord[summaryRecord](t, records[3])
			// A peer closing an unbounded monitor run is a transport stop.
			if !s.Failed || s.Termination != reasonTransportError || s.ReceivedFrames != uint64(len(frames)) || s.ReceivedBytes != int64(len(frames)*frameBytes) || s.AnalysedSamples != 1 || s.AnalysedBytes != uint64(tc.analysed) || s.OutputBytes != 0 || s.OutputErrors != 0 {
				t.Fatalf("wrong report totals: %+v", s)
			}
		})
	}
}
