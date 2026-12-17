// Package servermetrics provides bounded, optional observation of an
// entropy-server canonical Prometheus endpoint. Monitoring is deliberately
// independent from entropy acquisition: scrape failures never stop a run.
package servermetrics

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"math"
	"math/rand/v2"
	"mime"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const (
	PollInterval       = 5 * time.Second
	requestTimeout     = 2 * time.Second
	maxPollBackoff     = 30 * time.Second
	maxResponseSize    = 128 << 10
	pollJitterFraction = 5 // Up to a fifth in either direction; backoff still honors its final cap.
)

const (
	StateChecking    = "checking"
	StateReady       = "ready"
	StateUnavailable = "unavailable"
	StateInvalid     = "invalid"
)

// Snapshot is a bounded operational summary. It intentionally retains only
// four canonical gauges/counters rather than copying an arbitrary metrics
// document into the entropy-client process.
type Snapshot struct {
	State               string    `json:"state"`
	Series              int       `json:"series"`
	CheckedAt           time.Time `json:"checked_at,omitzero"`
	Ready               *float64  `json:"rng_ready,omitempty"`
	ReseedAgeSeconds    *float64  `json:"rng_reseed_age_seconds,omitempty"`
	ReseedFailuresTotal *float64  `json:"rng_reseed_failures_total,omitempty"`
	BytesGeneratedTotal *float64  `json:"rng_bytes_generated_total,omitempty"`
	Error               string    `json:"error,omitempty"`
}

// Monitor polls an operator-selected endpoint. New validates the endpoint but
// does not perform network I/O.
type Monitor struct {
	endpoint  string
	client    *http.Client
	transport *http.Transport
	randomN   func(int64) int64

	mu       sync.RWMutex
	snapshot Snapshot
	cancel   context.CancelFunc
	done     chan struct{}
}

func New(endpoint string) (*Monitor, error) {
	if err := validateEndpoint(endpoint); err != nil {
		return nil, err
	}

	endpoint = strings.TrimSuffix(endpoint, "/")

	defaultTransport, ok := http.DefaultTransport.(*http.Transport)
	if !ok {
		return nil, errors.New("default HTTP transport is unavailable")
	}

	transport := defaultTransport.Clone()
	transport.MaxIdleConns = 2
	transport.MaxIdleConnsPerHost = 1
	transport.IdleConnTimeout = 2 * PollInterval

	return &Monitor{
		endpoint:  endpoint,
		transport: transport,
		client: &http.Client{
			Transport: transport,
			CheckRedirect: func(_ *http.Request, _ []*http.Request) error {
				return errors.New("metrics redirects are disabled")
			},
		},
		randomN:  rand.Int64N,
		snapshot: Snapshot{State: StateChecking},
	}, nil
}

func validateEndpoint(raw string) error {
	if raw == "" || len(raw) > 2048 || strings.ContainsAny(raw, "\x00\r\n\t ?#") {
		return errors.New("invalid server metrics URL")
	}

	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" ||
		u.Opaque != "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || u.RawPath != "" ||
		!strings.HasSuffix(strings.TrimSuffix(u.Path, "/"), "/metrics") {
		return errors.New("invalid server metrics URL")
	}

	if port := u.Port(); port != "" {
		number, err := strconv.Atoi(port)
		if err != nil || number < 1 || number > 65535 {
			return errors.New("invalid server metrics URL")
		}
	}

	return nil
}

// Start begins one immediate scrape followed by jittered polling. Successful
// scrapes retain a nominal five-second cadence; repeated failures back off to
// 30 seconds so an unavailable endpoint cannot synchronize or overload clients.
func (m *Monitor) Start(parent context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()

	if m.done != nil {
		return errors.New("server metrics monitor already started")
	}

	ctx, cancel := context.WithCancel(parent)
	m.cancel = cancel
	m.done = make(chan struct{})

	go m.run(ctx, m.done)

	return nil
}

func (m *Monitor) run(ctx context.Context, done chan struct{}) {
	defer close(done)
	defer m.transport.CloseIdleConnections()

	schedule := pollSchedule{
		interval:     PollInterval,
		backoffLimit: maxPollBackoff,
		randomN:      m.randomN,
	}

	for {
		snapshot := m.scrape(ctx)
		if ctx.Err() != nil {
			return
		}

		m.store(snapshot)

		if !waitForPoll(ctx, schedule.next(snapshot.State == StateReady)) {
			return
		}
	}
}

type pollSchedule struct {
	failures     int
	interval     time.Duration
	backoffLimit time.Duration
	randomN      func(int64) int64
}

func (s *pollSchedule) next(success bool) time.Duration {
	if success {
		s.failures = 0
	} else if s.failures < 64 { // Enough doublings to saturate any time.Duration interval.
		s.failures++
	}

	interval := s.interval
	if interval <= 0 {
		interval = PollInterval
	}

	limit := s.backoffLimit
	if limit <= 0 {
		limit = maxPollBackoff
	}
	// Backoff must never shorten an injected polling interval above the
	// production limit.
	limit = max(limit, interval)

	base := interval
	for failure := 1; failure < s.failures && base < limit; failure++ {
		base = scaledDuration(base, 2, limit)
	}

	spread := base / pollJitterFraction

	jittered := base - spread + time.Duration(s.randomN(int64(2*spread)+1))
	if !success {
		// An outage must not be polled faster than the configured healthy
		// interval, even when the first jitter sample is negative.
		jittered = max(interval, jittered)
	}

	return min(limit, jittered)
}

func scaledDuration(duration time.Duration, factor int64, limit time.Duration) time.Duration {
	if duration >= limit/time.Duration(factor) {
		return limit
	}

	return time.Duration(factor) * duration
}

func waitForPoll(ctx context.Context, delay time.Duration) bool {
	timer := time.NewTimer(delay)
	defer timer.Stop()

	select {
	case <-ctx.Done():
		return false
	case <-timer.C:
		return true
	}
}

func (m *Monitor) scrape(parent context.Context) (result Snapshot) {
	result.State = StateUnavailable
	// This defer is registered first so CheckedAt includes response draining and
	// close work performed by the later defers.
	defer func() { result.CheckedAt = time.Now().UTC() }()

	ctx, cancel := context.WithTimeout(parent, requestTimeout)
	defer cancel()

	request, err := http.NewRequestWithContext(ctx, http.MethodGet, m.endpoint, nil)
	if err != nil {
		result.State, result.Error = StateInvalid, "invalid metrics request"

		return result
	}

	request.Header.Set("Accept", "text/plain; version=0.0.4, application/openmetrics-text; version=1.0.0")
	request.Header.Set("Cache-Control", "no-cache")

	response, err := m.client.Do(request)
	if err != nil {
		result.Error = "metrics endpoint could not be reached"

		return result
	}

	// Every response shares one read budget. Early rejection paths consume a
	// small response through EOF for keep-alive reuse, while an attacker cannot
	// make cleanup read more than the accepted metrics size plus one byte.
	limitedBody := &io.LimitedReader{R: response.Body, N: maxResponseSize + 1}
	defer func() {
		_, _ = io.Copy(io.Discard, limitedBody)
		_ = response.Body.Close()
	}()

	if response.StatusCode != http.StatusOK {
		result.Error = fmt.Sprintf("metrics endpoint returned HTTP %d", response.StatusCode)

		return result
	}

	if response.ContentLength > maxResponseSize {
		result.State, result.Error = StateInvalid, "metrics response exceeds 128 KiB"

		return result
	}

	mediaType, _, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || mediaType != "text/plain" && mediaType != "application/openmetrics-text" {
		result.State, result.Error = StateInvalid, "metrics endpoint returned an unexpected content type"

		return result
	}

	body, err := io.ReadAll(limitedBody)
	if err != nil {
		result.Error = "metrics response could not be read"

		return result
	}

	if len(body) > maxResponseSize {
		result.State, result.Error = StateInvalid, "metrics response exceeds 128 KiB"

		return result
	}

	series, values, err := parse(body)
	if err != nil {
		result.State, result.Error = StateInvalid, "metrics endpoint returned invalid Prometheus text"

		return result
	}

	ready, ok := values["rng_ready"]
	if !ok || ready != 0 && ready != 1 {
		result.State, result.Error = StateInvalid, "metrics response does not identify entropy-server readiness"

		return result
	}

	result.State = StateReady
	result.Series = series
	result.Ready = new(ready)
	result.ReseedAgeSeconds = valuePointer(values, "rng_reseed_age_seconds")
	result.ReseedFailuresTotal = valuePointer(values, "rng_reseed_failures_total")
	result.BytesGeneratedTotal = valuePointer(values, "rng_bytes_generated_total")

	return result
}

func parse(data []byte) (int, map[string]float64, error) {
	values := make(map[string]float64, 4)
	series := 0

	for line := range bytes.Lines(data) {
		line = bytes.TrimSpace(line)
		if len(line) == 0 || line[0] == '#' {
			continue
		}

		name, value, labelled, ok := parseSeriesLine(string(line))
		if !ok {
			return 0, nil, errors.New("invalid metrics series")
		}

		series++

		if !labelled {
			switch name {
			case "rng_ready", "rng_reseed_age_seconds", "rng_reseed_failures_total", "rng_bytes_generated_total":
				if _, duplicate := values[name]; duplicate || math.IsNaN(value) || math.IsInf(value, 0) || value < 0 {
					return 0, nil, errors.New("invalid canonical metrics value")
				}

				values[name] = value
			}
		}
	}

	if series == 0 {
		return 0, nil, errors.New("empty metrics response")
	}

	return series, values, nil
}

func parseSeriesLine(line string) (string, float64, bool, bool) {
	if !utf8.ValidString(line) {
		return "", 0, false, false
	}

	boundary := strings.IndexAny(line, "{ \t")
	if boundary <= 0 {
		return "", 0, false, false
	}

	name := line[:boundary]
	if !validMetricName(name) {
		return "", 0, false, false
	}

	labelled := line[boundary] == '{'
	valueStart := boundary

	if labelled {
		var ok bool

		valueStart, ok = labelSetEnd(line, boundary)
		if !ok || valueStart >= len(line) || line[valueStart] != ' ' && line[valueStart] != '\t' {
			return "", 0, false, false
		}
	}

	fields := strings.Fields(line[valueStart:])
	if len(fields) < 1 || len(fields) > 2 {
		return "", 0, false, false
	}

	value, err := strconv.ParseFloat(fields[0], 64)
	if err != nil {
		return "", 0, false, false
	}

	if len(fields) == 2 {
		if _, err := strconv.ParseInt(fields[1], 10, 64); err != nil {
			return "", 0, false, false
		}
	}

	return name, value, labelled, true
}

func labelSetEnd(line string, start int) (int, bool) {
	if start < 0 || start >= len(line) || line[start] != '{' {
		return 0, false
	}

	labels := make(map[string]struct{})

	index := skipLabelSpace(line, start+1)
	if index < len(line) && line[index] == '}' {
		return index + 1, true
	}

	for index < len(line) {
		nameStart := index
		if !validLabelNameStart(line[index]) {
			return 0, false
		}

		index++
		for index < len(line) && validLabelNameContinue(line[index]) {
			index++
		}

		name := line[nameStart:index]
		if name == "__name__" { // The series prefix already supplies the reserved metric-name label.
			return 0, false
		}

		if _, duplicate := labels[name]; duplicate {
			return 0, false
		}

		labels[name] = struct{}{}

		index = skipLabelSpace(line, index)
		if index >= len(line) || line[index] != '=' {
			return 0, false
		}

		index = skipLabelSpace(line, index+1)
		if index >= len(line) || line[index] != '"' {
			return 0, false
		}

		index++
		closed := false

		for index < len(line) {
			switch line[index] {
			case '"':
				index++
				closed = true
			case '\\':
				index++
				if index >= len(line) || line[index] != '\\' && line[index] != '"' && line[index] != 'n' {
					return 0, false
				}

				index++
			case '\n':
				return 0, false
			default:
				index++
			}

			if closed {
				break
			}
		}

		if !closed {
			return 0, false
		}

		index = skipLabelSpace(line, index)
		if index >= len(line) {
			return 0, false
		}

		switch line[index] {
		case '}':
			return index + 1, true
		case ',':
			index = skipLabelSpace(line, index+1)
			if index < len(line) && line[index] == '}' { // Prometheus permits a trailing comma.
				return index + 1, true
			}
		default:
			return 0, false
		}
	}

	return 0, false
}

func skipLabelSpace(line string, index int) int {
	for index < len(line) && (line[index] == ' ' || line[index] == '\t') {
		index++
	}

	return index
}

func validLabelNameStart(character byte) bool {
	return character == '_' || character >= 'a' && character <= 'z' || character >= 'A' && character <= 'Z'
}

func validLabelNameContinue(character byte) bool {
	return validLabelNameStart(character) || character >= '0' && character <= '9'
}

func validMetricName(name string) bool {
	for index, character := range name {
		if character == '_' || character == ':' || character >= 'a' && character <= 'z' ||
			character >= 'A' && character <= 'Z' || index > 0 && character >= '0' && character <= '9' {
			continue
		}

		return false
	}

	return name != ""
}

func valuePointer(values map[string]float64, name string) *float64 {
	value, ok := values[name]
	if !ok {
		return nil
	}

	return new(value)
}

func (m *Monitor) store(snapshot Snapshot) {
	m.mu.Lock()
	m.snapshot = snapshot
	m.mu.Unlock()
}

func (m *Monitor) Snapshot() Snapshot {
	m.mu.RLock()
	defer m.mu.RUnlock()

	snapshot := m.snapshot
	snapshot.Ready = copyFloat64(snapshot.Ready)
	snapshot.ReseedAgeSeconds = copyFloat64(snapshot.ReseedAgeSeconds)
	snapshot.ReseedFailuresTotal = copyFloat64(snapshot.ReseedFailuresTotal)
	snapshot.BytesGeneratedTotal = copyFloat64(snapshot.BytesGeneratedTotal)

	return snapshot
}

func copyFloat64(value *float64) *float64 {
	if value == nil {
		return nil
	}

	cloned := *value

	return &cloned
}

// Stop cancels an in-flight request and waits for the bounded polling worker.
func (m *Monitor) Stop() {
	m.mu.RLock()
	cancel, done := m.cancel, m.done
	m.mu.RUnlock()

	if cancel == nil || done == nil {
		return
	}

	cancel()
	<-done
}
