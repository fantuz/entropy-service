package main

import (
	"fmt"
	"strings"
	"sync/atomic"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/config"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/servermetrics"
)

// The acquisition goroutine reads only interval; smoothing/recovery belong to
// the monitor goroutine. Fixed pacing does not use feedback or change scheduling.
type acquisitionPacing struct {
	interval      atomic.Int64
	base, ceiling time.Duration
	smoothed      time.Duration
	recovery      int
}

func newAcquisitionPacing(cfg *config.Config) *acquisitionPacing {
	p := &acquisitionPacing{base: cfg.Refresh, ceiling: cfg.AdaptiveMaxInterval}
	p.interval.Store(int64(cfg.Refresh))

	return p
}

func (p *acquisitionPacing) observe(work time.Duration) {
	work = min(max(work, 0), time.Minute)
	if p.smoothed == 0 {
		p.smoothed = work
	} else {
		p.smoothed += (work - p.smoothed) / 5
	}

	target := max(p.base, min(p.ceiling, p.smoothed+p.smoothed/4))

	current := time.Duration(p.interval.Load())
	switch {
	case target > current:
		// Back off decisively, while jumping directly to measured demand when
		// it exceeds a 33% step. The configured ceiling remains authoritative.
		p.interval.Store(int64(min(p.ceiling, max(target, current+current*33/100))))
		p.recovery = 0
	case target < current-current/10 || target == p.base && current > p.base:
		p.recovery++
		if p.recovery >= 8 {
			p.interval.Store(int64(max(target, current-current/2)))
			p.recovery = 0
		}
	default:
		p.recovery = 0
	}
}

type performanceValues struct {
	RequestedFPS          float64 `json:"requested_fps"`
	EffectiveTargetFPS    float64 `json:"effective_target_fps"`
	AverageReceivedFPS    float64 `json:"average_received_fps"`
	RequestedMiBPerSecond float64 `json:"requested_mib_per_second"`
	EffectiveIntervalMS   float64 `json:"effective_interval_ms"`
	OutputMS              float64 `json:"output_ms"`
	TotalAnalysisMS       float64 `json:"total_analysis_ms"`
	PacingStatus          string  `json:"pacing_status"`
}

func (m *monitorState) performance(now time.Time) performanceValues {
	interval := m.cfg.Refresh
	if m.pacing != nil {
		interval = time.Duration(m.pacing.interval.Load())
	}

	p := performanceValues{PacingStatus: "warming up", OutputMS: m.outputTime.Seconds() * 1000, TotalAnalysisMS: m.totalAnalysis.Seconds() * 1000}
	if m.cfg.Refresh > 0 {
		p.RequestedFPS = 1 / m.cfg.Refresh.Seconds()
		p.RequestedMiBPerSecond = float64(m.cfg.Slice) / (1 << 20) / m.cfg.Refresh.Seconds()
	}

	if interval > 0 {
		p.EffectiveTargetFPS = 1 / interval.Seconds()
		p.EffectiveIntervalMS = interval.Seconds() * 1000
	}

	elapsed := now.Sub(m.started)
	if !m.started.IsZero() && elapsed > 0 {
		p.AverageReceivedFPS = float64(m.frames) / elapsed.Seconds()
	}

	if !m.started.IsZero() && elapsed >= max(time.Second, 2*m.cfg.Refresh) {
		p.PacingStatus = "on target"
		if p.AverageReceivedFPS < p.EffectiveTargetFPS*.85 {
			p.PacingStatus = "below target"
		}
	}

	if m.cfg.Adaptive && interval > m.cfg.Refresh {
		p.PacingStatus = "adaptive paced"
		if interval >= m.cfg.AdaptiveMaxInterval {
			p.PacingStatus = "adaptive ceiling"
		}
	}

	return p
}

func (m *monitorState) performanceText() string {
	p := m.performance(time.Now())
	text := fmt.Sprintf("Acquisition FPS    : %.2f requested / %.2f effective / %.2f average received\nPacing             : %s; %.3f ms interval\nReceive / analysis : %.3f / %.3f ms (receive includes server wait and transfer)\nOutput write       : %.3f ms\n", p.RequestedFPS, p.EffectiveTargetFPS, p.AverageReceivedFPS, p.PacingStatus, p.EffectiveIntervalMS, m.lastReceive.Seconds()*1000, m.analysisTime.Seconds()*1000, m.outputTime.Seconds()*1000)

	if metrics := m.serverMetricsSnapshot(); metrics != nil {
		text += serverMetricsText(*metrics)
	}

	return text
}

func (m *monitorState) serverMetricsSnapshot() *servermetrics.Snapshot {
	if m.serverMetrics == nil {
		return nil
	}

	snapshot := m.serverMetrics.Snapshot()

	return &snapshot
}

func serverMetricsText(snapshot servermetrics.Snapshot) string {
	detail := strings.ToUpper(snapshot.State)
	if snapshot.State == servermetrics.StateReady {
		detail = fmt.Sprintf("AVAILABLE; %d series", snapshot.Series)
		if snapshot.Ready != nil {
			ready := "degraded"
			if *snapshot.Ready == 1 {
				ready = servermetrics.StateReady
			}

			detail += "; rng " + ready
		}

		if snapshot.ReseedAgeSeconds != nil {
			detail += fmt.Sprintf("; seed age %.3fs", *snapshot.ReseedAgeSeconds)
		}
	} else if snapshot.Error != "" {
		detail += "; " + snapshot.Error
	}

	return "Server metrics     : " + detail + "\n"
}
