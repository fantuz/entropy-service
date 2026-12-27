package main

import (
	"context"
	"crypto/tls"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"net/http/pprof"
	"os"
	"os/signal"
	"strconv"
	"sync"
	"syscall"
	"time"

	"github.com/gorilla/websocket"
	"github.com/skip2/go-qrcode"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/config"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/lab"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/listener"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/metrics"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/rdrand"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/transport"
	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/wordlist"
)

// GoReleaser injects the release tag; development binaries report dev.
var appVersion = "dev"

const serviceCommand = "service"

type ClientPrefs struct {
	Bytes   int    `json:"bytes"`
	Refresh int    `json:"refresh"`
	Words   int    `json:"words"`
	Lang    string `json:"lang,omitempty"`
}

type EntropySource interface {
	Read(p []byte) (int, error)
}

type EntropyFrame struct {
	Words    string `json:"words"`
	Hash     string `json:"hash"`
	Language string `json:"language"`
	Wordlist string `json:"wordlist"`
}

type EntropyDataFrame struct {
	Hex    string `json:"hex"`
	Base64 string `json:"base64"`
	Hash   string `json:"hash"`
}

const (
	Reset   = "\033[0m"
	Red     = "\033[31m"
	Green   = "\033[32m"
	Yellow  = "\033[33m"
	Blue    = "\033[34m"
	Magenta = "\033[35m"
	Cyan    = "\033[36m"
	Gray    = "\033[37m"
	White   = "\033[97m"
)

const preferenceCookieName = "entropy_prefs"

func setPrefsCookie(w http.ResponseWriter, prefs ClientPrefs) error {
	cookie, err := newPrefsCookie(prefs)
	if err != nil {
		return err
	}

	http.SetCookie(w, cookie)

	return nil
}

func newPrefsCookie(prefs ClientPrefs) (*http.Cookie, error) {
	data, err := json.Marshal(prefs)
	if err != nil {
		return nil, err
	}

	// Always protect browser transport, including when TLS terminates at a
	// reverse proxy. Request headers must not downgrade this policy.
	return &http.Cookie{
		Name:     preferenceCookieName,
		Value:    base64.StdEncoding.EncodeToString(data),
		Path:     "/",
		Secure:   true,
		HttpOnly: true,
		SameSite: http.SameSiteLaxMode,
		MaxAge:   86400, // 1 day
	}, nil
}

func getPrefsCookie(r *http.Request) (*ClientPrefs, error) {
	c, err := r.Cookie(preferenceCookieName)
	if err != nil {
		return nil, err
	}

	if len(c.Value) > 4096 {
		return nil, errors.New("preference cookie is too large")
	}

	raw, err := base64.StdEncoding.DecodeString(c.Value)
	if err != nil {
		return nil, err
	}

	var prefs ClientPrefs
	if err := json.Unmarshal(raw, &prefs); err != nil {
		return nil, err
	}

	return &prefs, nil
}

/*
func extractPrefs(r *http.Request) ClientPrefs {
	q := r.URL.Query()

	prefs := ClientPrefs{
		Bytes:   524288,
		Refresh: 500,
		Words:   3,
	}

	// try cookie first
	c, cerr := getPrefsCookie(r)
	if cerr == nil {
		prefs = *c
	}

	// override with query params if present
	if v := q.Get("bytes"); v != "" {
		prefs.Bytes, _ = strconv.Atoi(v)
	}

	if v := q.Get("refresh"); v != "" {
		prefs.Refresh, _ = strconv.Atoi(v)
	}

	if v := q.Get("words"); v != "" {
		prefs.Words, _ = strconv.Atoi(v)
	}

	log.Printf("Cookie Bytes: %v\n", prefs.Bytes)
	log.Printf("Cookie Refresh: %v\n", prefs.Refresh)
	log.Printf("Cookie Words: %v\n", prefs.Words)

	return prefs
}
*/

func extractByteCount(r *http.Request, defaultBytes, maxBytes int) (int, error) {
	values, present := r.URL.Query()["bytes"]
	if !present {
		return min(defaultBytes, maxBytes), nil
	}

	if len(values) != 1 {
		return 0, errors.New("bytes must be supplied once")
	}

	n, err := strconv.Atoi(values[0])
	if err != nil || n <= 0 || n > maxBytes {
		return 0, fmt.Errorf("bytes must be between 1 and %d", maxBytes)
	}

	return n, nil
}

func extractPrefs(r *http.Request, maxBytes, maxWords int, hasCookie bool) (ClientPrefs, error) {
	dictionary, err := preferredWordList(r, hasCookie)
	if err != nil {
		return ClientPrefs{}, err
	}

	prefs := ClientPrefs{
		Bytes:   min(2097152, maxBytes),
		Refresh: 500,
		Words:   maxWords,
		Lang:    dictionary.Info().Code,
	}

	if hasCookie {
		prefs.Bytes = min(524288, maxBytes)
		prefs.Words = min(3, maxWords)

		if c, err := getPrefsCookie(r); err == nil {
			if c.Bytes > 0 && c.Bytes <= maxBytes {
				prefs.Bytes = c.Bytes
			}

			if c.Words > 0 && c.Words <= maxWords {
				prefs.Words = c.Words
			}

			if c.Refresh > 0 {
				prefs.Refresh = c.Refresh
			}
		}
	}

	prefs.Bytes, err = extractByteCount(r, prefs.Bytes, maxBytes)
	if err != nil {
		return ClientPrefs{}, err
	}

	q := r.URL.Query()
	fields := []struct {
		name string
		dst  *int
		max  int
	}{
		{"words", &prefs.Words, maxWords},
		{"refresh", &prefs.Refresh, 0},
	}

	for _, field := range fields {
		values, present := q[field.name]
		if !present {
			continue
		}

		if len(values) != 1 {
			return ClientPrefs{}, fmt.Errorf("%s must be supplied once", field.name)
		}

		v, err := strconv.Atoi(values[0])
		if err != nil || v <= 0 || (field.max > 0 && v > field.max) {
			return ClientPrefs{}, fmt.Errorf("invalid %s value", field.name)
		}

		*field.dst = v
	}

	return prefs, nil
}

// Gorilla's default origin policy rejects cross-origin browser requests.
// Non-browser clients with no Origin header remain supported.
var upgrader = websocket.Upgrader{}

// Active reseed loop: reads from the configured entropy source and updates
// the serving generator. Former QRNGBuffer and reseed prototypes were unused.
func reseedLoop(ctx context.Context, source io.Reader, interval, size int, diagnostics seedDiagnostics, generators ...*drbg.DRBG) {
	// An internal caller must not bypass the CLI's size guard and allocate a
	// negative/huge buffer or falsely claim freshness with an empty seed.
	if size < 32 || size > 1<<20 {
		err := fmt.Errorf("invalid reseed buffer size %d bytes (expected 32..1048576)", size)
		for _, d := range generators {
			d.RecordReseedFailure(err)
		}

		return
	}

	ticker := time.NewTicker(time.Duration(interval) * time.Millisecond)
	defer ticker.Stop()

	seed := make([]byte, size)
	defer clear(seed)

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			for i, d := range generators {
				if ctx.Err() != nil {
					return
				}

				diagnostics.reads.begin()

				_, readErr := io.ReadFull(source, seed)

				if ctx.Err() != nil {
					// Shutdown cancellation is not a failed reseed.
					diagnostics.reads.finish(nil)

					return
				}

				if readErr != nil {
					clear(seed)

					publicError := publicSeedReadError(readErr)

					for _, pending := range generators[i:] {
						pending.RecordReseedFailure(publicError)
					}

					diagnostics.reads.finish(readErr)
					log.Print(diagnostics.failure("reseed entropy read failed", readErr, size))

					break
				}

				diagnostics.reads.finish(nil)

				reseedErr := d.Reseed(seed)
				clear(seed)

				if reseedErr != nil {
					d.RecordReseedFailure(reseedErr)
					log.Print(diagnostics.failure("reseed apply failed", reseedErr, size))

					continue
				}

				metrics.AddReseeds(1)
			}
		}
	}
}

// qrHandler encodes 64 generated bytes as a fixed 256-pixel PNG.
func qrHandler(d *drbg.DRBG) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodHead {
			w.Header().Set("Content-Type", "image/png")
			return
		}

		source, release := requestGenerator(d)
		defer release()

		// 1. get entropy
		buf := make([]byte, 64)
		if _, err := io.ReadFull(source, buf); err != nil {
			writeGenerationError(w, err, err.Error())

			return
		}

		// 2. encode (hex or base64 recommended)
		data := hex.EncodeToString(buf)

		// 3. generate QR
		png, err := qrcode.Encode(data, qrcode.Medium, 256)
		if err != nil {
			http.Error(w, err.Error(), http.StatusInternalServerError)

			return
		}

		// 4. return image
		w.Header().Set("Content-Type", "image/png")
		_, _ = w.Write(png)
	}
}

func randomHandler(d *drbg.DRBG, maxBytes int, budget *httpRequestBudget) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		n, err := extractByteCount(r, 1024, maxBytes)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)

			return
		}

		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("X-Entropy-Metric", "random-data")
		w.Header().Set("X-Rng-Reseed-Age-Ms-Test",
			strconv.FormatInt(d.ReseedAge().Milliseconds(), 10))

		if r.Method == http.MethodHead {
			w.Header().Set("Content-Length", strconv.Itoa(n))
			return
		}

		release, ok := budget.admit(w, r, httpReservation(n, 1))
		if !ok {
			return
		}
		defer release()

		source, closeSource := requestGenerator(d)
		defer closeSource()

		if err := streamEntropyResponse(w, r, source, n); err != nil {
			log.Printf("test entropy stream interrupted: %v", err)
		}
	}
}

func wsWordsHandler(d *drbg.DRBG, maxWords int, defaultRefresh int, maxBytes int, hasCookie bool, budget *webSocketBudget) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		dictionary, err := preferredWordList(r, hasCookie)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)
			return
		}

		quantity, refresh := maxWords, defaultRefresh
		q := r.URL.Query()
		fields := []struct {
			name string
			dst  *int
			max  int
		}{
			{"words", &quantity, maxWords},
			{"refresh", &refresh, 60000},
		}

		for _, field := range fields {
			values, present := q[field.name]
			if !present {
				continue
			}

			if len(values) != 1 {
				http.Error(w, field.name+" must be supplied once", http.StatusBadRequest)

				return
			}

			v, err := strconv.Atoi(values[0])
			if err != nil || v <= 0 || v > field.max {
				http.Error(w, "invalid "+field.name+" value", http.StatusBadRequest)

				return
			}

			*field.dst = v
		}

		var headers http.Header

		if hasCookie {
			prefs, err := extractPrefs(r, maxBytes, maxWords, true)
			if err != nil {
				http.Error(w, err.Error(), http.StatusBadRequest)
				return
			}

			cookie, err := newPrefsCookie(prefs)
			if err != nil {
				http.Error(w, "could not encode preferences", http.StatusInternalServerError)
				return
			}

			headers = http.Header{"Set-Cookie": {cookie.String()}}
		}

		release, admitted := budget.admit(w, r, wsReservation(quantity, budget.wordMemory))
		if !admitted {
			return
		}
		defer release()

		// Only a successful upgrade saves the language. Failed upgrades and
		// admission rejections must not persist request preferences.
		conn, err := upgrader.Upgrade(w, r, headers)
		if err != nil {
			log.Printf("ws upgrade failed (wsWordsHandler): %v", err)

			return
		}

		defer conn.Close()

		metrics.AddWSSession()

		source := drbg.NewConnectionReader(d)
		defer source.Close()

		ctx, cancel := generationWebSocketContext(r.Context(), conn, d)
		defer cancel()

		ticker := time.NewTicker(time.Duration(refresh) * time.Millisecond)
		defer ticker.Stop()

		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				frame, err := newWordFrameFromList(source, quantity, dictionary)
				if err != nil {
					log.Printf("ws word generation failed: %v", err)
					closeUnavailableGeneration(conn, err)

					return
				}

				_ = conn.SetWriteDeadline(time.Now().Add(5 * time.Second))
				if err := writeObservedJSON(conn, frame); err != nil {
					return
				}

				metrics.AddWSPayloads(1)
			}
		}
	}
}

func randomWordsHandler(source io.Reader, quantity int, refreshMs int, maxBytes int, hasCookie bool, budget *httpRequestBudget) http.HandlerFunc {
	page := template.Must(template.New("page").Parse(`
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="{{.Refresh}}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title data-i18n="Entropy Service — Random Words">Entropy Service — Random Words</title>
<script src="/i18n.js"></script>
<script src="/theme.js"></script>
<link rel="stylesheet" href="/theme.css">
</head>
<body class="page-word-response">
<nav class="site-toolbar" aria-label="Site and appearance" data-i18n-aria-label="Site and appearance"><a href="/">Entropy Service</a><button type="button" data-theme-toggle hidden>Dark mode</button></nav>
<main class="panel">
<h1 data-i18n="Random Words">Random Words</h1>
<p data-i18n="{list} · {size} entries · {bits} bits/word of uniform selection" data-i18n-param-list="{{.LanguageName}}" data-i18n-param-size="{{.ListSize}}" data-i18n-param-bits="{{.Bits}}">{{.LanguageName}} · {{.ListSize}} entries · {{.Bits}} bits/word of uniform selection</p>
<div class="words" lang="{{.Language}}" dir="auto">{{.Words}}</div>
<div class="hash">{{.Hash}}</div>
</main>
</body>
</html>
`))

	return func(w http.ResponseWriter, r *http.Request) {
		prefs, err := extractPrefs(r, maxBytes, quantity, hasCookie)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)

			return
		}

		dictionary, _ := wordlist.Lookup(prefs.Lang)
		info := dictionary.Info()
		w.Header().Set("Content-Language", info.Code)
		w.Header().Set("X-Wordlist-Id", info.ID)
		w.Header().Set("X-Wordlist-Size", strconv.Itoa(info.Size))
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Type", "text/html; charset=utf-8")

		if r.Method == http.MethodHead {
			return
		}

		release, ok := budget.admit(w, r, httpReservation(prefs.Words, budget.wordMemory))
		if !ok {
			return
		}
		defer release()

		// One private stream serves every word of this page.
		words, closeWords := requestGenerator(source)
		defer closeWords()

		frame, err := newWordFrameFromList(words, prefs.Words, dictionary)
		if err != nil {
			writeGenerationError(w, err, "word generation failed")

			return
		}

		if hasCookie {
			_ = setPrefsCookie(w, prefs)
		}

		// HTML meta refresh uses integer seconds, so round milliseconds up.
		refreshSeconds := refreshMs / 1000
		if refreshMs%1000 != 0 {
			refreshSeconds++
		}

		data := struct {
			Words        string
			Hash         string
			Refresh      int
			Language     string
			LanguageName string
			ListSize     int
			Bits         string
		}{
			Language:     frame.Language,
			LanguageName: info.Name,
			ListSize:     dictionary.Size(),
			Bits:         fmt.Sprintf("%.2f", info.SelectionBitsPerWord),
			Words:        frame.Words,
			Hash:         frame.Hash,
			Refresh:      refreshSeconds,
		}

		if err := page.Execute(w, data); err != nil {
			log.Printf("word page write failed: %v", err)

			return
		}
	}
}

func randomBytesHandler(d *drbg.DRBG, maxBytes, maxWords int, hasCookie bool, budget *httpRequestBudget) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		prefs, err := extractPrefs(r, maxBytes, maxWords, hasCookie)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)

			return
		}

		w.Header().Set("Content-Type", "application/octet-stream")

		if r.Method == http.MethodHead {
			d.WriteHeaders(w)
			w.Header().Set("Content-Length", strconv.Itoa(prefs.Bytes))

			return
		}

		release, ok := budget.admit(w, r, httpReservation(prefs.Bytes, 1))
		if !ok {
			return
		}
		defer release()

		// Create a per-request DRBG using the parent's selected backend.
		child, err := drbg.NewConnectionDRBG(d)
		if err != nil {
			writeGenerationError(w, err, "DRBG child creation failed")

			return
		}
		defer func() { _ = child.Close() }()

		if hasCookie {
			_ = setPrefsCookie(w, prefs)
		}

		d.WriteHeaders(w)
		// Stream from this request's private DRBG, checking cancellation each chunk.
		if err := streamEntropyResponse(w, r, &child, prefs.Bytes); err != nil {
			// A response may already have started: never append an HTTP error body.
			log.Printf("random bytes stream interrupted: %v", err)
		}
	}
}

func wsBytesHandler(d *drbg.DRBG, defaultRefresh int, maxBytes int, budget *webSocketBudget) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		format, err := parseByteFrameFormat(r.URL.Query())
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)

			return
		}

		n, err := extractByteCount(r, 2048, maxBytes)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)

			return
		}

		refresh := defaultRefresh

		if q := r.URL.Query().Get("refresh"); q != "" {
			if v, err := strconv.Atoi(q); err == nil && v > 0 && v <= 60000 {
				refresh = v
			}
		}

		release, admitted := budget.admit(w, r, wsByteReservation(n, format == byteFrameJSON))
		if !admitted {
			return
		}
		defer release()

		conn, err := byteFrameUpgrader(format).Upgrade(w, r, nil)
		if err != nil {
			log.Printf("ws upgrade failed (wsBytesHandler): %v", err)

			return
		}

		defer conn.Close()

		metrics.AddWSSession()

		source := drbg.NewConnectionReader(d)
		defer source.Close()

		ctx, cancel := generationWebSocketContext(r.Context(), conn, d)
		defer cancel()

		ticker := time.NewTicker(time.Duration(refresh) * time.Millisecond)
		defer ticker.Stop()

		buf := make([]byte, n)
		frames := newByteFrameEncoder(format)

		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				if _, err := io.ReadFull(source, buf); err != nil {
					log.Printf("ws entropy read failed: %v", err)
					closeUnavailableGeneration(conn, err)

					return
				}

				_ = conn.SetWriteDeadline(time.Now().Add(5 * time.Second))

				if err := writeByteFrame(conn, buf, frames); err != nil {
					return
				}

				metrics.AddWSPayloads(1)
			}
		}
	}
}

/*
// replaced october 2026
func wsBytesHandler(d *drbg.DRBG, refresh time.Duration) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ticker := time.NewTicker(refresh * time.Millisecond)

		metrics.AddHTTPRequests(1)

		conn, cerr := upgrader.Upgrade(w, r, nil)
		if cerr != nil {
			log.Println("ws upgrade failed (wsBytesHandler)")
			log.Println(cerr)

			return
		}

		ctx, cancel := context.WithCancel(r.Context())
		defer cancel()
		defer conn.Close()
		defer ticker.Stop()

		n := 2048

		if q := r.URL.Query().Get("bytes"); q != "" {
			v, verr := strconv.Atoi(q)
			if verr == nil && v > 0 && v <= 1<<25 {
				n = v
			}
		}

		if x := r.URL.Query().Get("refresh"); x != "" {
			if z, zerr := strconv.Atoi(x); zerr == nil && z > 0 && z <= 60000 {
				dtime := time.Duration(z)
				refresh = dtime
				// log.Printf("Nothing to see here: %d", dtime)
			}
		}

		// read cycle, to detect ghost clients and ensure proper close
		go func() {
			defer cancel()

			for {
				if _, _, err := conn.ReadMessage(); err != nil {
					// ctx.Done() <- 0
					break
				}
			}
		}()

		// buf := make([]byte, n)
		buf, _ := bufPool.Get().([]byte)

		if buf == nil {
			http.Error(w, "failed to create buf", http.StatusInternalServerError)

			return
		}

		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				// bufPool.Put(buf)
				// defer bufPool.Put(buf)
				_, _ = io.ReadFull(d, buf)

				// d.Read(buf[:n]) // n
				_ = conn.SetWriteDeadline(time.Now().Add(5 * time.Second))

				// entropy, _ := io.ReadFull(&d, buf)

				// two options available here, raw encode or b64 encode
				base64 := base64.StdEncoding.EncodeToString(buf[:n]) // n
				// base64 := base64.StdEncoding.EncodeToString(entropy) //buf[:n])
				// conv := hex.EncodeToString(buf)
				hash := sha256.Sum256(buf)

				frame := EntropyDataFrame{
					Hex:    hex.EncodeToString(buf[:n]),
					Base64: base64,
					Hash:   hex.EncodeToString(hash[:]),
				}

				// w.Header().Set("Content-Type", "application/octet-stream")
				// w.Header().Set("X-Entropy-Metric", "random-data-websocket")
				// w.Header().Set("X-RNG-Reseed-Age-ms-test",
				//	strconv.FormatInt(d.ReseedAge().Milliseconds(), 10))

				err := conn.WriteJSON(frame)
				if err != nil {
					return
				}

				metrics.AddBytesGenerated(len(buf))
				metrics.AddWSPayloads(1)
			default:
				{
					// log.Println("Nothing to see here")
					// continue
				}
			}
		}
	}
}
*/

func wsBinaryHandler(d *drbg.DRBG, defaultRefresh int, defaultQuantity, maxBytes int, budget *webSocketBudget) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		quantity, err := extractByteCount(r, defaultQuantity, maxBytes)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)

			return
		}

		refresh := defaultRefresh

		if q := r.URL.Query().Get("refresh"); q != "" {
			if v, err := strconv.Atoi(q); err == nil && v > 0 && v <= 60000 {
				refresh = v
			}
		}

		release, admitted := budget.admit(w, r, wsByteReservation(quantity, false))
		if !admitted {
			return
		}
		defer release()

		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			log.Printf("ws upgrade failed (wsBinaryHandler): %v", err)

			return
		}

		defer conn.Close()

		metrics.AddWSSession()

		source := drbg.NewConnectionReader(d)
		defer source.Close()

		ctx, cancel := generationWebSocketContext(r.Context(), conn, d)
		defer cancel()

		ticker := time.NewTicker(time.Duration(refresh) * time.Millisecond)
		defer ticker.Stop()

		buf := make([]byte, quantity)

		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				if _, err := io.ReadFull(source, buf); err != nil {
					log.Printf("ws entropy read failed: %v", err)
					closeUnavailableGeneration(conn, err)

					return
				}

				_ = conn.SetWriteDeadline(time.Now().Add(5 * time.Second))

				if err := conn.WriteMessage(websocket.BinaryMessage, buf); err != nil {
					return
				}

				metrics.AddWSPayloadBytes(uint64(len(buf)))
				metrics.AddWSPayloads(1)
			}
		}
	}
}

/*
// replaced october 2026
func wsBinaryHandler(d *drbg.DRBG, refresh time.Duration, quantity int) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ticker := time.NewTicker(refresh * time.Millisecond)

		metrics.AddHTTPRequests(1)

		// ua := r.Header.Get("Connection")
		// log.Println(ua)
		// w.Header().Del("Connection")
		// w.Header().Set("Connection", "Upgrade")
		// w.Header().Set("Upgrade", "websocket")
		// log.Println(ua)

		conn, cerr := upgrader.Upgrade(w, r, nil)
		if cerr != nil {
			log.Println("ws upgrade failed (wsBinaryHandler)")
			log.Println(cerr)

			return
		}

		ctx, cancel := context.WithCancel(r.Context())
		defer cancel()
		defer conn.Close()
		defer ticker.Stop()

		if q := r.URL.Query().Get("bytes"); q != "" {
			if v, verr := strconv.Atoi(q); verr == nil && v > 0 && v <= 1<<25 {
				quantity = v
			}
		}

		if x := r.URL.Query().Get("refresh"); x != "" {
			if z, zerr := strconv.Atoi(x); zerr == nil && z > 0 && z <= 60000 {
				dtime := time.Duration(z)
				refresh = dtime
				// log.Printf("Nothing to see here: %d", dtime)
			}
		}

		// read cycle, to detect ghost clients and ensure proper close
		go func() {
			// cancel context when read fails
			defer cancel()

			for {
				if _, _, err := conn.ReadMessage(); err != nil {
					break
				}
			}
		}()

		// io.Copy(buf, d)
		// buf := io.Reader(&d)
		buf := make([]byte, quantity)

		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				_, _ = io.ReadFull(d, buf)
				_ = conn.SetWriteDeadline(time.Now().Add(5 * time.Second))
				// d.Read(buf[:quantity])
				// d.Read(buf[quantity:])
				// d.Read(buf)

				err := conn.WriteMessage(websocket.BinaryMessage, buf)
				if err != nil {
					return
				}

				metrics.AddBytesGenerated(len(buf))
				metrics.AddWSPayloads(1)
			default:
				{
					// d.Read(buf[:quantity])
					// d.Read(buf[quantity:])
					// io.ReadFull(&d, buf)
					// d.Read(buf)
					// log.Println("Nothing to see here")
					continue
				}
			}
		}
	}
}
*/

// func startHTTP(ctx context.Context, addr string, handler http.Handler, master drbg.DRBG) (*http.Server, error)
// func startHTTP(ctx context.Context, addr string, handler http.Handler, master *drbg.DRBG) (*http.Server, error)
func startHTTP(ctx context.Context, addr string, handler http.Handler, timeouts config.HTTPTimeouts) (*managedServer, error) {
	return startHTTPBounded(ctx, addr, handler, timeouts, "HTTP", nil)
}

func startHTTPBounded(ctx context.Context, addr string, handler http.Handler, timeouts config.HTTPTimeouts, name string, budget *listener.ConnectionBudget) (*managedServer, error) {
	timeouts = timeouts.WithDefaults()
	// ln, err := net.Listen("tcp", addr)
	// if err != nil { return nil, err }
	// tln := newTunedListener(ln)
	ln, err := listener.NewTunedListener(ctx, addr, 4<<20)
	if err != nil {
		return nil, err
	}

	if budget != nil {
		ln = listener.LimitConnections(ln, budget)
	}

	srv := &http.Server{
		Addr:              addr,
		ReadHeaderTimeout: timeouts.ReadHeader,
		ReadTimeout:       timeouts.Read,
		WriteTimeout:      timeouts.Write,
		IdleTimeout:       timeouts.Idle,
		MaxHeaderBytes:    maxHTTPHeaderBytes,
		Handler:           handler,
		ConnContext:       observeConnection,
		/*
			ConnContext: func(cctx context.Context, c net.Conn) context.Context {
				// seed, _ := master.Derive(32)
				// nonce, _ := master.Derive(12)
				// derive per-connection DRBG from master
				// childDRBG, _ := qrng.NewDRBG(seed)
				childDRBG, childerr := drbg.NewConnectionDRBG(master) // (DRBG)
				if childerr != nil {
					return ctx
				}

				// attach to context for handlers
				// return context.WithValue(cctx, connDRBGKey, childDRBG)
				return context.WithValue(cctx, connDRBGKey, &childDRBG)
			},
		*/
	}

	return serveListener(ctx, srv, ln, name), nil
}

// func startHTTPS(ctx context.Context, addr string, handler http.Handler, tlsConfig *tls.Config, master drbg.DRBG) (*http.Server, error)
// func startHTTPS(ctx context.Context, addr string, handler http.Handler, tlsConfig *tls.Config, master *drbg.DRBG) (*http.Server, error)
func startHTTPS(ctx context.Context, addr string, handler http.Handler, tlsConfig *tls.Config, timeouts config.HTTPTimeouts) (*managedServer, error) {
	return startHTTPSBounded(ctx, addr, handler, tlsConfig, timeouts, nil)
}

func startHTTPSBounded(ctx context.Context, addr string, handler http.Handler, tlsConfig *tls.Config, timeouts config.HTTPTimeouts, budget *listener.ConnectionBudget) (*managedServer, error) {
	timeouts = timeouts.WithDefaults()

	ln, err := listener.NewTunedListener(ctx, addr, 4<<20)
	if err != nil {
		return nil, err
	}

	if budget != nil {
		ln = listener.LimitConnections(ln, budget)
	}

	// cert, err := tls.LoadX509KeyPair(CertFile, KeyFile)
	// tlsConfig.Certificates = []tls.Certificate{cert}
	tlsConfig.ClientAuth = tls.NoClientCert
	tlsLn := tls.NewListener(ln, tlsConfig)

	srv := &http.Server{
		Addr:              addr,
		ReadHeaderTimeout: timeouts.ReadHeader,
		ReadTimeout:       timeouts.Read,
		WriteTimeout:      timeouts.Write,
		IdleTimeout:       timeouts.Idle,
		MaxHeaderBytes:    maxHTTPHeaderBytes,
		Handler:           handler,
		ConnContext:       observeConnection,
		TLSConfig:         tlsConfig,
		/*
			ConnContext: func(cctx context.Context, c net.Conn) context.Context {
				childDRBG, cerr := drbg.NewConnectionDRBG(master)
				if cerr != nil {
					return ctx
				}
				// attach to context for handlers
				// return context.WithValue(cctx, connDRBGKey, childDRBG)
				return context.WithValue(cctx, connDRBGKey, &childDRBG)
			},
		*/
	}

	// enable HTTP/2
	/*
		http2.ConfigureServer(srv, &http2.Server{
			MaxConcurrentStreams: 1024,
			//InitialWindowSize:    1 << 20,
			//InitialConnWindowSize: 4 << 20,
			MaxReadFrameSize:     1 << 25,
		})
	*/

	return serveListener(ctx, srv, tlsLn, "HTTPS"), nil
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == serviceCommand {
		os.Exit(runServiceCommand(os.Args[2:], os.Stdout, os.Stderr))
	}

	if len(os.Args) > 1 && os.Args[1] == "hardware" {
		ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
		defer stop()

		code := runHardwareCommand(ctx, os.Args[2:], os.Stdout, os.Stderr)

		stop()
		os.Exit(code)
	}

	if len(os.Args) > 1 && os.Args[1] == "generate-cert" {
		os.Exit(runCertificateCommand(os.Args[2:], os.Stderr))
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := runServer(ctx, config.ParseConfig(), func() {}); err != nil {
		log.Fatal(err)
	}
}

// runServer shares the same startup, freshness and joined shutdown paths with
// console execution and the Windows Service Control Manager.
func runServer(ctx context.Context, cfg *config.Config, ready func()) error {
	ctx, stop := context.WithCancel(ctx)
	defer stop()

	log.SetPrefix("entropy-server ")

	started := time.Now()

	if err := cfg.ValidatePlatform(); err != nil {
		return err
	}

	if cfg.DescribeJSON {
		return writeServerDescription(os.Stdout, cfg)
	}

	startup := serverInvocation(os.Stderr, cfg)

	var (
		labRegistry *lab.Registry
		err         error
	)
	if cfg.EnableLab {
		labRegistry, err = lab.Load(cfg.LabSources)
		if err != nil {
			return fmt.Errorf("lab configuration: %w", err)
		}
		defer labRegistry.Close()

		startup.Check("Lab registry", "OK", fmt.Sprintf("%d registered sources (experimental bridges)", len(labRegistry.List())))
	} else {
		startup.Check("Lab registry", "OFF", "server-side LAB bridge routes disabled; use -enable-lab=true to opt in")
	}

	algorithm, err := drbg.ParseAlgorithm(cfg.DRBG)
	if err != nil {
		return err
	}

	switch algorithm {
	case drbg.ChaCha20, drbg.AES256CTR:
	// Standard software backends need no experimental warning.
	case drbg.Barzakh521:
		log.Print("EXPERIMENTAL Barzakh-521: variable-time arithmetic, no independent security audit; use for local research only")
	case drbg.RDRAND:
		log.Print("EXPERIMENTAL direct RDRAND: CPU-only output trust; external seeds do not condition output; hardware failure stops all generation until restart")
	}

	maxReseedAge := time.Duration(cfg.MaxReseedAgeMs) * time.Millisecond

	// Validate HTTPS before opening a device or reading hardware seed material.
	var tlsCfg *tls.Config
	if cfg.EnableHTTPS {
		tlsCfg, err = transport.NewTLSConfig(cfg.CertFile, cfg.KeyFile)
		if err != nil {
			return fmt.Errorf("%w%s", err, tlsStartupHint(cfg.CertFile, cfg.KeyFile, err))
		}
	}

	reportTLS(startup, tlsCfg, time.Now())

	if tlsCfg != nil {
		certificateContext, stopCertificate := context.WithCancel(ctx)

		certificateDone := make(chan struct{})
		go func() {
			defer close(certificateDone)

			watchCertificateExpiry(certificateContext, tlsCfg.Certificates[0].Leaf, func(message string) {
				log.Printf("TLS certificate warning: %s", message)
			})
		}()

		defer func() { stopCertificate(); <-certificateDone }()
	}

	// Select and open exactly one source. Report the opened reader's identity,
	// not merely the path requested before potential fallback.
	qrngdev, actualSource, err := openEntropySource(cfg.DevicePath, cfg.RequireDevice)
	reseedReads := &reseedReadMonitor{}
	diagnostics := seedDiagnostics{requested: cfg.DevicePath, active: actualSource, opened: qrngdev, reads: reseedReads}

	if err != nil {
		return diagnostics.failure("open entropy source", err, 0)
	}

	defer qrngdev.Close()

	var seedReader io.Reader = qrngdev

	reportSource(startup, cfg.DevicePath, actualSource)

	if cfg.MixCPU {
		seedReader = rdrand.NewCPUMixer(seedReader, func(err error) {
			log.Printf("CPU seed mixing unavailable: %v; continuing with configured entropy source", err)
		})

		log.Printf("Seed source: configured entropy source with optional CPU mixing (supported RDSEED=%t, RDRAND=%t)", rdrand.RDSEEDAvailable(), rdrand.Available())
	} else if cfg.MixRDRAND {
		mixed, err := rdrand.NewMixer(seedReader, func(err error) {
			log.Printf("RDRAND mixing unavailable: %v; continuing with configured entropy source", err)
		})
		if err != nil {
			return fmt.Errorf("enable RDRAND mixing: %w", err)
		}

		seedReader = mixed

		log.Print("Seed source: configured entropy source with optional RDRAND mixing")
	}

	deadlineSource, ok := qrngdev.(seedDeadlineSource)
	if !ok {
		return diagnostics.failure("check seed reader", errors.New("entropy source does not support bounded reads"), 0)
	}

	boundedSeed := &seedInput{source: deadlineSource, reader: seedReader, timeout: cfg.SourceTimeout}

	sourceReadDetail := fmt.Sprintf("%s per complete seed; nonblocking source", cfg.SourceTimeout)
	sourceReadStatus := "OK"

	if windowsBuild {
		if actualSource == DefaultCSPRNG || actualSource == sourceOSFallback {
			sourceReadDetail = fmt.Sprintf("%s checked between bounded OS RNG calls; an in-flight native call cannot be interrupted", cfg.SourceTimeout)
		} else {
			sourceReadStatus = reportWarning
			sourceReadDetail = fmt.Sprintf("%s; experimental overlapped PCI reads; cancellation depends on the installed kernel driver", cfg.SourceTimeout)
		}
	}

	if isUSBEntropySource(actualSource) || isChaosKeyEntropySource(actualSource) {
		sourceReadStatus = reportWarning
		sourceReadDetail = fmt.Sprintf("%s; experimental asynchronous USB transfers; completion/cancellation depends on OS/driver", cfg.SourceTimeout)
	}

	startup.Check("Source read deadline", sourceReadStatus, sourceReadDetail)

	seedReader = boundedSeed.Reader(ctx)

	seed := make([]byte, 64)
	if _, err := io.ReadFull(seedReader, seed); err != nil {
		return diagnostics.failure("read root seed", err, len(seed))
	}

	startup.Check("Root seed read", "OK", "64 bytes; seed contents never logged")

	root, err := drbg.NewDRBGWithAlgorithm(seed, algorithm)
	clear(seed)

	if err != nil {
		return err
	}

	defer root.Close()

	// Set Metadata, for example PCI card "QRNG-idQuantique-QuantisPCI".
	root.SetMetadata(appVersion, actualSource, algorithm.String(), time.Duration(cfg.ReseedMs)*time.Millisecond, cfg.ReseedSize*8)

	if err := root.ConfigureReseedPolicy(cfg.OnReseedFailure, maxReseedAge); err != nil {
		return fmt.Errorf("configure generation freshness policy: %w", err)
	}

	if algorithm == drbg.RDRAND {
		var probe [64]byte

		_, probeErr := root.Read(probe[:])
		clear(probe[:])

		if probeErr != nil {
			return fmt.Errorf("CPU output startup probe: %w", probeErr)
		}

		startup.Check("CPU output", "OK", "RDRAND64 probe passed; not a hardware security certification")
	}

	startup.Check("Root generator", "OK", "initialized; metadata set")

	wsBudget := newWebSocketBudget(cfg.WSMaxConnections, cfg.WSMemoryMiB*(1<<20))
	httpBudget := newHTTPRequestBudget(cfg.HTTPMaxRequests, cfg.HTTPMemoryMiB*(1<<20))
	publicConnections := listener.NewConnectionBudget(cfg.PublicMaxConnections)

	var privateConnections, debugConnections *listener.ConnectionBudget

	if cfg.PrivateHTTPAddr != "" {
		privateConnections = listener.NewConnectionBudget(cfg.PrivateMaxConnections)
	}

	if cfg.ShowDebug {
		debugConnections = listener.NewConnectionBudget(cfg.DebugMaxConnections)
	}

	activityMonitor := startActivityPeakMonitor(ctx, wsBudget, httpBudget)

	publicMux := http.NewServeMux()

	staticAssets, err := newWebAssetHandler()
	if err != nil {
		return fmt.Errorf("prepare web interface assets: %w", err)
	}

	publicMux.Handle("/", staticAssets)
	registerWordUI(publicMux, cfg.WantsCookie)

	publicMux.HandleFunc("GET /v1/capabilities", capabilitiesHandler(cfg.MaxBytes, cfg.HTTPTimeouts))
	publicMux.Handle("/live", readOnlyHandler(http.HandlerFunc(livenessHandler)))
	publicMux.Handle("/ready", readOnlyHandler(healthHandler(&root, maxReseedAge, reseedReads)))

	// Keep numbered health and metrics routes as aliases of the same root.
	publicMux.Handle("/health-1", readOnlyHandler(healthHandler(&root, maxReseedAge, reseedReads)))
	publicMux.Handle("/health-2", readOnlyHandler(healthHandler(&root, maxReseedAge, reseedReads)))

	sources := metricSources{
		activity: activityMonitor, reseedReads: reseedReads,
		connections: connectionMetricSources{
			public: publicConnections, private: privateConnections, debug: debugConnections,
		},
	}

	registerGenerationRoutes(publicMux, &root, cfg, wsBudget, httpBudget)
	publicMux.HandleFunc("/files", uploadHandler(cfg.BytesFingerprint, httpBudget))

	canonicalMetrics := readOnlyHandler(withTLSMetrics(canonicalMetricsHandler(&root, maxReseedAge, wsBudget, httpBudget, sources), tlsCfg))
	legacyMetrics := readOnlyHandler(metricsHandler(&root, maxReseedAge, wsBudget, httpBudget, sources))

	var labCatalog, labStream http.Handler

	if cfg.EnableLab {
		labBudget := newWebSocketBudget(cfg.LabMaxConnections, cfg.LabMemoryMiB*(1<<20))
		labCatalog = labCatalogHandler(labRegistry, labBudget, min(lab.MaxBytes, cfg.MaxBytes), cfg.LabAllowRemote, cfg.LabAllowedHosts...)
		labStream = labStreamHandler(labRegistry, labBudget, min(lab.MaxBytes, cfg.MaxBytes), cfg.LabAllowRemote, cfg.LabAllowedHosts...)
	}

	registerPrivate := func(mux *http.ServeMux) {
		registerOperationalRoutes(mux, canonicalMetrics, legacyMetrics, labCatalog, labStream)
	}

	publicRoutes, privateRoutes := listenerRouteHandlers(publicMux, registerPrivate, cfg.PrivateHTTPAddr != "")
	publicHandler := browserPolicyHandler(trustedHostHandler(countRequests(publicRoutes), cfg.TrustedHosts))

	var privateHandler http.Handler

	if privateRoutes != nil {
		privateHandler = browserPolicyHandler(trustedHostHandler(countRequests(privateRoutes), cfg.TrustedHosts))
	}

	// placeholder for public/private key generation
	// mux.HandleFunc("/v1/cert/random", healthHandler(drbg))

	// context was here
	// ctx, cancel := context.WithCancel(context.Background())
	// defer cancel()
	// start HTTP & HTTPS servers on the same mux
	// os.Getenv("TLS") == "1"

	var (
		httpSrv    *managedServer
		httpsSrv   *managedServer
		privateSrv *managedServer
		debugSrv   *managedServer
		httpErr    error
		httpsErr   error
	)

	httpSrv, httpErr = startHTTPBounded(ctx, cfg.HTTPAddr, publicHandler, cfg.HTTPTimeouts, "HTTP", publicConnections)
	if httpErr != nil {
		return httpErr
	} else {
		defer httpSrv.Close()

		startup.Check("HTTP listener", "OK", httpSrv.listenAddr)
	}

	if cfg.EnableHTTPS {
		httpsSrv, httpsErr = startHTTPSBounded(ctx, cfg.HTTPSAddr, publicHandler, tlsCfg, cfg.HTTPTimeouts, publicConnections)
		if httpsErr != nil {
			return httpsErr
		} else {
			defer httpsSrv.Close()

			startup.Check("HTTPS listener", "OK", httpsSrv.listenAddr)
		}
	}

	if cfg.PrivateHTTPAddr != "" {
		privateSrv, err = startHTTPBounded(ctx, cfg.PrivateHTTPAddr, privateHandler, cfg.HTTPTimeouts, "private HTTP", privateConnections)
		if err != nil {
			return fmt.Errorf("startup private HTTP listener: %w", err)
		}
		defer privateSrv.Close()

		startup.Check("Private HTTP listener", "OK", privateSrv.listenAddr+" (metrics and optional LAB; routing isolation is not authentication)")

		if !loopbackListenAddress(privateSrv.listenAddr) {
			startup.Check("Private listener exposure", reportWarning, "non-loopback bind; restrict it with a host firewall or authenticated reverse proxy")
		}
	} else {
		startup.Check("Private HTTP listener", reportWarning, "disabled; metrics and enabled LAB routes share the public listeners")
	}

	if cfg.ShowDebug {
		muxdebug := http.NewServeMux()
		muxdebug.HandleFunc("/debug/pprof/", pprof.Index)
		muxdebug.HandleFunc("/debug/pprof/profile", pprof.Profile)
		muxdebug.HandleFunc("/debug/pprof/heap", pprof.Handler("heap").ServeHTTP)
		muxdebug.HandleFunc("/debug/pprof/cmdline", pprof.Cmdline)
		muxdebug.HandleFunc("/debug/pprof/symbol", pprof.Symbol)
		muxdebug.HandleFunc("/debug/pprof/trace", pprof.Trace)

		debugSrv, err = startDebugHTTPBounded(ctx, "127.0.0.1:6060", browserPolicyHandler(localHostHandler(muxdebug)), debugConnections)
		if err != nil {
			return fmt.Errorf("startup debug listener: %w", err)
		}

		defer debugSrv.Close()

		startup.Check("Debug listener", "OK", debugSrv.listenAddr+"/debug/pprof/")
	}

	// Run permanent reseed loop

	reseedDone := make(chan struct{})
	go func() {
		defer close(reseedDone)

		reseedLoop(ctx, seedReader, cfg.ReseedMs, cfg.ReseedSize, diagnostics, &root)
	}()

	defer func() { stop(); <-reseedDone }()

	startup.Check("Reseed loop", "OK", fmt.Sprintf("scheduled every %s", time.Duration(cfg.ReseedMs)*time.Millisecond))
	startup.Value("Health endpoints", "/live (process) /ready (seed freshness; public for client and service probes)")

	if privateSrv != nil {
		startup.Value("Operational endpoints", "private HTTP /metrics; /lab/* only when enabled")
	}

	fmt.Fprintln(os.Stderr)
	log.Printf("ready: startup completed in %s", time.Since(started).Round(time.Millisecond))
	ready()

	return superviseListeners(ctx, stop, started, httpSrv, httpsSrv, privateSrv, debugSrv)
}

func superviseListeners(ctx context.Context, stop context.CancelFunc, started time.Time, servers ...*managedServer) error {
	failures := make(chan error, len(servers))
	for _, srv := range servers {
		if srv == nil {
			continue
		}

		go func() {
			select {
			case err := <-srv.failure():
				failures <- err
			case <-ctx.Done():
			}
		}()
	}

	var serveErr error

	select {
	case <-ctx.Done():
	case serveErr = <-failures:
	}

	stop()
	log.Println("shutdown: draining listeners and active requests")

	shutdownCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
	defer cancel()

	// Stop listeners together and join all handlers, including WebSockets.
	var shutdown sync.WaitGroup

	shutdownErrors := make(chan error, len(servers))

	for _, srv := range servers {
		if srv == nil {
			continue
		}

		shutdown.Go(func() {
			if err := srv.Shutdown(shutdownCtx); err != nil {
				shutdownErrors <- err

				log.Printf("shutdown %s: %v", srv.Addr, err)
			}
		})
	}

	shutdown.Wait()

	logServingSummary(log.Default(), time.Since(started), len(shutdownErrors) == 0, metrics.ServingSnapshot())
	log.Println("shutdown complete")

	return serveErr
}

/*
func entropyJSONHandler(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")

	frame := generateEntropyFrame(8)

	json.NewEncoder(w).Encode(frame)
}

type EntropyFrame struct {
	Words string `json:"words"`
	Hash  string `json:"hash"`
}
*/

/*
func main() {

    cfg := config.Load()

    qrngDev := qrng.NewDevice(cfg.QRNGDevice)

    drbg := drbg.NewChaCha()

    svc := entropyservice.New(qrngDev, drbg)

    server := transport.NewHTTPServer(cfg.ListenAddr)

    server.Handle("/entropy", svc.FetchHandler)

    log.Fatal(server.Start())
}
*/
