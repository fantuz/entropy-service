package main

import (
	"bytes"
	"encoding/hex"
	"html"
	"image/png"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"github.com/skip2/go-qrcode"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/config"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
)

// Every generated HTTP response is drawn from a stream that belongs to that
// request. The serving root only supplies its 64-byte seed, so concurrent
// outputs never serialize on the root for their own bytes and no response
// body is a segment of the root's stream.
func TestGeneratedHTTPOutputsUsePrivateGenerators(t *testing.T) {
	routes := []struct {
		path string
		want func(t *testing.T, child io.Reader) []byte
	}{
		{routeTest + "?bytes=4096", func(t *testing.T, child io.Reader) []byte {
			t.Helper()

			return privateBytes(t, child, 4096)
		}},
		{routeImage + "?size=64", func(t *testing.T, child io.Reader) []byte { t.Helper(); return privateImage(t, child, false) }},
		{routeHeatmap + "?size=64", func(t *testing.T, child io.Reader) []byte { t.Helper(); return privateImage(t, child, true) }},
		{routeQR, func(t *testing.T, child io.Reader) []byte {
			t.Helper()

			code, err := qrcode.Encode(hex.EncodeToString(privateBytes(t, child, 64)), qrcode.Medium, 256)
			if err != nil {
				t.Fatal(err)
			}

			return code
		}},
		{routeSound + "?duration_ms=250", func(t *testing.T, child io.Reader) []byte {
			t.Helper()

			wav, err := synthesizeSound(t.Context(), [64]byte(privateBytes(t, child, 64)), soundOptions{durationMs: 250, style: soundBloom})
			if err != nil {
				t.Fatal(err)
			}

			return wav
		}},
		{routeMeta + "?words=3", privateWords},
		{routeWordPage + "?words=3", privateWords},
	}

	for _, algorithm := range []drbg.Algorithm{drbg.ChaCha20, drbg.AES256CTR} {
		for _, route := range routes {
			t.Run(algorithm.String()+route.path, func(t *testing.T) {
				root, reference := newBenchmarkDRBG(t, algorithm), newBenchmarkDRBG(t, algorithm)
				requests := newHTTPRequestBudget(8, 64<<20)
				mux := http.NewServeMux()
				registerGenerationRoutes(mux, root, &config.Config{MaxBytes: 1 << 25, MaxWords: 3, PageRefreshMs: 5000}, newWebSocketBudget(8, 64<<20), requests)

				instances := drbg.ActiveInstances()

				// Two requests: each must restart from its own child seed.
				for range 2 {
					response := httptest.NewRecorder()
					mux.ServeHTTP(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, route.path, nil))

					if response.Code != http.StatusOK {
						t.Fatalf("status %d: %s", response.Code, response.Body.String())
					}

					child, err := drbg.NewConnectionDRBG(reference)
					if err != nil {
						t.Fatal(err)
					}

					want := route.want(t, &child)
					_ = child.Close()

					if got := response.Body.Bytes(); !bytes.Contains(got, want) {
						t.Fatalf("response was not generated from a request-private stream (%d response bytes, %d expected)", len(got), len(want))
					}

					if active := drbg.ActiveInstances(); active != instances {
						t.Fatalf("request left %d private generators open", active-instances)
					}

					if usage := requests.usage(); usage.Active != 0 || usage.Reserved != 0 {
						t.Fatalf("request retained admission: %+v", usage)
					}
				}

				// The root advanced by exactly the two derived seeds, whatever
				// the size of the responses.
				if got, want := privateBytes(t, root, 32), privateBytes(t, reference, 32); !bytes.Equal(got, want) {
					t.Fatal("serving root produced response bytes itself or derived extra seeds")
				}
			})
		}
	}
}

func privateBytes(t *testing.T, source io.Reader, count int) []byte {
	t.Helper()

	data := make([]byte, count)
	if _, err := io.ReadFull(source, data); err != nil {
		t.Fatal(err)
	}

	return data
}

func privateImage(t *testing.T, child io.Reader, heatmap bool) []byte {
	t.Helper()

	img, err := renderSampleImage(child, 64, heatmap)
	if err != nil {
		t.Fatal(err)
	}

	var encoded bytes.Buffer
	if err := writeSamplePNG(&encoded, img, heatmap); err != nil {
		t.Fatal(err)
	}

	if _, err := png.Decode(bytes.NewReader(encoded.Bytes())); err != nil {
		t.Fatal(err)
	}

	return encoded.Bytes()
}

func privateWords(t *testing.T, child io.Reader) []byte {
	t.Helper()

	frame, err := newWordFrame(child, 3)
	if err != nil {
		t.Fatal(err)
	}

	return []byte(`dir="auto">` + html.EscapeString(frame.Words) + `</div>`)
}

// Private streams keep the serving decision of their root: a request admitted
// just before the root is closed or denied must not produce output.
func TestPrivateHTTPGeneratorsFollowTheServingRoot(t *testing.T) {
	for _, path := range []string{
		routeTest + "?bytes=64", routeImage + "?size=64", routeHeatmap + "?size=64",
		routeQR, routeSound + "?duration_ms=250", routeMeta + "?words=2",
	} {
		t.Run(path, func(t *testing.T) {
			root := observableTestDRBG(t)
			requests := newHTTPRequestBudget(8, 64<<20)
			handlers := map[string]http.HandlerFunc{
				routeTest:    randomHandler(root, 1<<25, requests),
				routeImage:   randomImageHandler(root, requests),
				routeHeatmap: entropyHeatmapHandler(root, requests),
				routeQR:      requests.wrap(qrHandler(root), 4<<20),
				routeSound:   requests.wrap(randomSoundHandler(root), 8<<20),
				routeMeta:    randomWordsHandler(root, 3, 5000, 1<<25, false, requests),
			}
			handler := handlers[strings.SplitN(path, "?", 2)[0]]

			// HEAD describes the representation without seeding a generator.
			instances := drbg.ActiveInstances()

			handler(httptest.NewRecorder(), httptest.NewRequestWithContext(t.Context(), http.MethodHead, path, nil))

			if drbg.ActiveInstances() != instances {
				t.Fatal("HEAD created a private generator")
			}

			var clients sync.WaitGroup

			for range 8 {
				clients.Go(func() {
					response := httptest.NewRecorder()
					handler(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, path, nil))

					// Sound synthesis has its own two-slot limit.
					busy := strings.HasPrefix(path, routeSound) && response.Code == http.StatusServiceUnavailable
					if response.Code != http.StatusOK && !busy {
						t.Errorf("concurrent request: status %d", response.Code)
					}
				})
			}

			clients.Wait()

			if err := root.Close(); err != nil {
				t.Fatal(err)
			}

			response := httptest.NewRecorder()
			handler(response, httptest.NewRequestWithContext(t.Context(), http.MethodGet, path, nil))

			if response.Code == http.StatusOK && response.Body.Len() != 0 {
				t.Fatalf("closed serving root still produced %d bytes", response.Body.Len())
			}

			if drbg.ActiveInstances() != instances-1 {
				t.Fatalf("requests leaked private generators: %d live, want %d", drbg.ActiveInstances(), instances-1)
			}

			if usage := requests.usage(); usage.Active != 0 || usage.Reserved != 0 {
				t.Fatalf("requests retained admission: %+v", usage)
			}
		})
	}
}

// BenchmarkGeneratedHTTPOutputsParallel drives one generated route from every
// benchmark goroutine against a single serving root, without a network. Compare
// the same route across -cpu values to see how concurrent requests scale:
//
//	go test ./cmd/entropy-server -run '^$' -bench GeneratedHTTPOutputsParallel -cpu=1,2,4
//
// The small outputs show what a request-private generator costs when the body
// itself is tiny; bulk and word routes show what it saves on the root's mutex.
func BenchmarkGeneratedHTTPOutputsParallel(b *testing.B) {
	for _, algorithm := range []drbg.Algorithm{drbg.AES256CTR, drbg.ChaCha20} {
		for _, route := range []struct{ name, path string }{
			{"test-64B", routeTest + "?bytes=64"},
			{"test-64KiB", routeTest + "?bytes=65536"},
			{"test-1MiB", routeTest + "?bytes=1048576"},
			{"random-1MiB", routeRandom + "?bytes=1048576"},
			{"words-20", routeMeta + "?words=20"},
			{"image-256", routeImage + "?size=256"},
			{"qr", routeQR},
		} {
			b.Run(algorithm.String()+"/"+route.name, func(b *testing.B) {
				root := newBenchmarkDRBG(b, algorithm)
				mux := http.NewServeMux()
				registerGenerationRoutes(mux, root, &config.Config{MaxBytes: 1 << 25, MaxWords: 20, PageRefreshMs: 5000},
					newWebSocketBudget(8, 64<<20), newHTTPRequestBudget(1<<20, 1<<40))

				b.ReportAllocs()
				b.ResetTimer()

				b.RunParallel(func(pb *testing.PB) {
					request := httptest.NewRequestWithContext(b.Context(), http.MethodGet, route.path, nil)

					for pb.Next() {
						response := &streamDiscardWriter{header: make(http.Header)}
						mux.ServeHTTP(response, request)

						if response.count == 0 {
							b.Error("route produced no body")

							return
						}
					}
				})
			})
		}
	}
}
