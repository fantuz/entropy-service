// Package capabilities defines the bounded public acquisition contract.
package capabilities

import "errors"

const (
	SchemaVersion      = 1
	TransportHTTP      = "http"
	TransportWebSocket = "websocket"
)

// HTTPTimeouts reports listener limits in milliseconds. Sample limits apply
// only to the raw byte response routes, not to other HTTP or WebSocket output.
type HTTPTimeouts struct {
	ReadMS       int64 `json:"read_ms"`
	ReadHeaderMS int64 `json:"read_header_ms"`
	WriteMS      int64 `json:"write_ms"`
	IdleMS       int64 `json:"idle_ms"`
	SampleIdleMS int64 `json:"sample_idle_ms"`
	SampleMaxMS  int64 `json:"sample_max_ms"`
}

type Document struct {
	SchemaVersion         int           `json:"schema_version"`
	Service               string        `json:"service"`
	Version               string        `json:"version"`
	MaxBytes              int64         `json:"max_bytes"`
	Transports            []string      `json:"transports"`
	WebSocketMinRefreshMS int64         `json:"websocket_min_refresh_ms"`
	WebSocketMaxRefreshMS int64         `json:"websocket_max_refresh_ms"`
	HTTPTimeouts          *HTTPTimeouts `json:"http_timeouts,omitempty"`
}

func (d Document) Validate() error {
	if d.SchemaVersion != SchemaVersion || d.Service != "entropy-service" || len(d.Version) > 128 || d.MaxBytes < 1 || d.MaxBytes > 1<<25 || len(d.Transports) < 1 || len(d.Transports) > 2 || d.WebSocketMinRefreshMS < 1 || d.WebSocketMaxRefreshMS < d.WebSocketMinRefreshMS || d.WebSocketMaxRefreshMS > 60000 {
		return errors.New("invalid or unsupported acquisition capabilities")
	}

	seen := make(map[string]bool)
	for _, transport := range d.Transports {
		if (transport != TransportHTTP && transport != TransportWebSocket) || seen[transport] {
			return errors.New("invalid capability transport")
		}

		seen[transport] = true
	}

	return nil
}
