package main

import (
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"sync/atomic"
	"time"

	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/client"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/config"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/diag"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/servermetrics"
	"github.com/fantuz/entropy-service/cmd/entropy-client/internal/terminal"
)

type monitorState struct {
	pacing        *acquisitionPacing
	outputTime    time.Duration
	totalAnalysis time.Duration
	cfg           *config.Config
	stats         Stats
	latest        diag.Diagnostics
	hasSample     bool
	frames        uint64
	samples       uint64
	analysedBytes uint64
	okSamples     uint64
	warnSamples   uint64
	deviceErrors  uint64
	deviceBytes   uint64
	deviceFrames  uint64
	writeout      writeoutSink
	outputBytes   uint64
	outputFrames  uint64
	outputErrors  uint64
	sampleBytes   int
	preview       string
	reportPrefix  []byte
	started       time.Time
	nextAnalysis  time.Time
	sampleAt      time.Time
	lastReceive   time.Duration
	lastCycle     time.Duration
	receiveTime   time.Duration
	analysisTime  time.Duration
	graph         *diag.EntropyGraph
	dashboard     *diag.Dashboard
	waterfall     *diag.Waterfall
	screen        []byte
	serverMetrics *servermetrics.Monitor
}

type writeoutSink interface {
	WriteContext(ctx context.Context, data []byte) (int, error)
	Close() error
}

func (m *monitorState) closeWriteout() error {
	if m.writeout == nil {
		return nil
	}

	sink := m.writeout

	m.writeout = nil
	if err := sink.Close(); err != nil {
		m.countOutputError()
		return fmt.Errorf("writeout: %w", err)
	}

	return nil
}

func (m *monitorState) writeFrame(ctx context.Context, data []byte) error {
	if m.writeout == nil || len(data) == 0 {
		return nil
	}

	frameBytes := len(data)

	if m.cfg.OutputBytes > 0 {
		if m.outputBytes >= uint64(m.cfg.OutputBytes) {
			return nil
		}

		remaining := uint64(m.cfg.OutputBytes) - m.outputBytes
		data = data[:min(uint64(len(data)), remaining)]
	}

	n, err := m.writeout.WriteContext(ctx, data)
	if n < 0 || n > len(data) {
		n, err = 0, errors.New("invalid output write byte count")
	}

	m.outputBytes += uint64(n)
	if m.cfg.WriteOut || m.cfg.OutputDevice != "" {
		m.deviceBytes += uint64(n)
	}

	if err == nil && n == len(data) {
		if n == frameBytes {
			m.outputFrames++
			if m.cfg.WriteOut || m.cfg.OutputDevice != "" {
				m.deviceFrames++
			}
		}

		return nil
	}

	if err == nil {
		err = io.ErrShortWrite
	}

	if !errors.Is(err, context.Canceled) && !errors.Is(err, context.DeadlineExceeded) {
		m.countOutputError()
	}

	return fmt.Errorf("writeout: %w", err)
}

func (m *monitorState) countOutputError() {
	m.outputErrors++
	if m.cfg.WriteOut || m.cfg.OutputDevice != "" {
		m.deviceErrors++
	}
}

func analysePayload(data []byte, cfg *config.Config) diag.Diagnostics {
	if cfg.AnalysisBytes > 0 && len(data) > cfg.AnalysisBytes {
		data = data[:cfg.AnalysisBytes]
	}

	return diag.RunDiagnosticsWithMatrix(data, cfg.ShowMatrix)
}

// Reception is counted for every frame. Statistics describe only selected
// frames and their configured prefix; no unanalysed bytes are credited to them.
func (m *monitorState) observe(frame client.StreamFrame, now time.Time) bool {
	m.frames++
	size := frame.PayloadBytes()
	m.stats.TotalBytes += int64(size)
	m.lastReceive = frame.ReceiveWait
	m.lastCycle = frame.CycleRuntime
	m.receiveTime += frame.ReceiveWait

	atomic.AddUint64(&diag.BytesFetched, uint64(size))

	if len(frame.Data) == 0 || (m.cfg.AnalysisInterval > 0 && now.Before(m.nextAnalysis)) {
		return false
	}

	started := time.Now()
	m.latest = analysePayload(frame.Data, m.cfg)
	m.analysisTime = time.Since(started)
	m.totalAnalysis += m.analysisTime
	m.sampleAt = now
	m.nextAnalysis = now.Add(m.cfg.AnalysisInterval)
	m.samples++
	m.analysedBytes += uint64(m.latest.N)
	m.sampleBytes = size

	if m.cfg.ReportWaterfall {
		// The transport may recycle its frame after observe returns. Retain only
		// this explicitly requested, bounded prefix of the analysed sample.
		m.reportPrefix = append(m.reportPrefix[:0], frame.Data[:min(m.latest.N, reportWaterfallBytes)]...)
	}

	m.hasSample = true
	if diag.ShannonAssessment(&m.latest, m.cfg.ShannonThreshold) == diag.ShannonOK {
		m.okSamples++
	} else {
		m.warnSamples++
	}

	if m.cfg.ShowPreview && !m.cfg.Headless && m.cfg.Layout != terminal.LayoutWaterfall {
		m.preview = hex.EncodeToString(frame.Data[:min(64, len(frame.Data))])
	}

	if m.graph != nil {
		m.graph.Add(m.latest.Shannon)
	}

	if m.dashboard != nil {
		m.dashboard.Add(m.latest)
	}

	if m.waterfall != nil {
		m.waterfall.Add(frame.Data[:m.latest.N], m.frames)
	}

	return true
}

func (m *monitorState) render() {
	m.renderTo(os.Stdout, terminal.Detect(m.cfg.Color))
}

func (m *monitorState) renderTo(out io.Writer, profile terminal.Profile) {
	if profile.WaterfallLayout(m.cfg.Layout) {
		m.renderWaterfall(out, profile)

		return
	}

	if profile.FullLayout(m.cfg.Layout) {
		m.renderFull(out, profile)
		return
	}

	elapsed := time.Since(m.started)
	if !m.hasSample {
		fmt.Fprintln(out, "Receiving; waiting for an analysed sample")

		return
	}

	m.stats.Rate = float64(m.stats.TotalBytes) / elapsed.Seconds()

	var summary strings.Builder

	drawUI(&summary, &m.latest, m.cfg.ShannonThreshold, profile)
	fmt.Fprintf(&summary, "Received           : %d frames, %.3f MiB\n", m.frames, float64(m.stats.TotalBytes)/(1<<20))
	p := m.performance(time.Now())

	rateLine := fmt.Sprintf("Average received   : %.3f MiB/s | %.2f / %.2f FPS (received/target)", m.stats.Rate/(1<<20), p.AverageReceivedFPS, p.EffectiveTargetFPS)
	if profile.Interactive {
		rateLine = terminal.Fit(rateLine, profile.Columns)
	}

	fmt.Fprintln(&summary, rateLine)
	fmt.Fprintf(&summary, "Analysis samples   : %d / %d received frames\n", m.samples, m.frames)
	fmt.Fprintf(&summary, "Analysed prefix    : %d / %d frame bytes\n", m.latest.N, m.sampleBytes)
	fmt.Fprintf(&summary, "Analysed total     : %.3f MiB\n", float64(m.analysedBytes)/(1<<20))
	fmt.Fprintf(&summary, "Sample age         : %.3f ms\n", time.Since(m.sampleAt).Seconds()*1000)
	fmt.Fprintln(&summary, "Statistics cover the last analysed sample.")

	showPerformance := !profile.Interactive || profile.Rows == 0 || profile.Rows >= 34
	if showPerformance {
		for line := range strings.SplitSeq(strings.TrimSuffix(m.performanceText(), "\n"), "\n") {
			if profile.Interactive {
				line = terminal.Fit(line, profile.Columns)
			}

			fmt.Fprintln(&summary, line)
		}
	} else if metrics := m.serverMetricsSnapshot(); metrics != nil {
		line := strings.TrimSuffix(serverMetricsText(*metrics), "\n")
		fmt.Fprintln(&summary, terminal.Fit(line, profile.Columns))
	}

	if m.cfg.WriteOut {
		fmt.Fprintf(&summary, "Device mixed       : %d frames, %.3f MiB (%d errors)\n", m.deviceFrames, float64(m.deviceBytes)/(1<<20), m.deviceErrors)
	} else if m.cfg.OutputEnabled() {
		fmt.Fprintf(&summary, "Output written     : %d bytes, %d full frames (%d errors)\n", m.outputBytes, m.outputFrames, m.outputErrors)
	}

	if m.cfg.ShowMatrix {
		m.latest.TMatrix.PrintHeatmapTo(&summary)
	}

	if m.cfg.ShowPreview {
		fmt.Fprintln(&summary, "preview (hex):", m.preview)
	}

	if m.cfg.ShowGraph {
		m.graph.RenderWidth(&summary, graphCells(profile))
	}

	if m.cfg.ShowDashboard {
		m.dashboard.RenderWidth(&summary, graphCells(profile))
	}

	if m.cfg.ShowHistogram {
		diag.PrintHistogramCountsTo(&summary, m.latest.Histogram)
	}

	if m.cfg.ShowDebug {
		if m.cfg.Mode == modeStream {
			fmt.Fprintf(&summary, "Last WS receive    : %.3f ms\n", m.lastReceive.Seconds()*1000)
			fmt.Fprintf(&summary, "WS runtime         : %.3f ms\n", m.receiveTime.Seconds()*1000)
		} else {
			fmt.Fprintf(&summary, "Last HTTP fetch    : %.3f ms\n", m.lastReceive.Seconds()*1000)
			fmt.Fprintf(&summary, "HTTP cycle runtime : %.3f ms\n", m.lastCycle.Seconds()*1000)
			fmt.Fprintf(&summary, "HTTP fetch runtime : %.3f ms\n", m.receiveTime.Seconds()*1000)
		}

		fmt.Fprintf(&summary, "Last analysis      : %.3f ms\n", m.analysisTime.Seconds()*1000)
		fmt.Fprintf(&summary, "Total runtime      : %.3f ms\n", elapsed.Seconds()*1000)
	}

	fmt.Fprint(out, summary.String())

	if m.waterfall != nil {
		if profile.Rows > 0 {
			// Leave the cursor on the last screen row to avoid scrolling.
			profile.Rows -= terminal.TextRows(summary.String(), profile.Columns) + 1
			if profile.Rows < 1 {
				return
			}
		}

		columns, rows := m.cfg.WaterfallColumns, m.cfg.WaterfallRows
		if columns == 0 {
			columns = 32
		}

		if rows == 0 {
			rows = 8
		}

		m.waterfall.RenderView(out, profile, columns, rows)
	}
}

func runMonitor(parent context.Context, m *monitorState, report *runReport, httpURL, wsURL string) (string, error) {
	cfg := m.cfg

	ctx, cancel := context.WithCancel(parent)
	if cfg.Duration > 0 {
		cancel()

		ctx, cancel = context.WithDeadline(parent, m.started.Add(cfg.Duration))
	}

	defer cancel()

	if cfg.ServerMetricsURL != "" {
		monitor, err := servermetrics.NewWithOptions(cfg.ServerMetricsURL, servermetrics.Options{
			CAFile: cfg.ServerMetricsCAFile,
		})
		if err != nil {
			return reasonStartupError, fmt.Errorf("configure server metrics: %w", err)
		}

		if err := monitor.Start(ctx); err != nil {
			return reasonStartupError, fmt.Errorf("start server metrics: %w", err)
		}

		m.serverMetrics = monitor
		defer monitor.Stop()
	}

	diag.ClientRateMeter.Reset()
	atomic.StoreUint64(&diag.BytesFetched, 0)

	frames := make(chan client.StreamFrame, 1)

	failures := make(chan error, 1)

	m.pacing = newAcquisitionPacing(cfg)
	go receiveFramesWithPacing(ctx, cfg, httpURL, wsURL, frames, failures, m.pacing)

	defer func() {
		cancel()

		for frame := range frames {
			frame.Release()
		}
	}()

	profile := terminal.Profile{}
	if !cfg.Headless {
		profile = terminal.Detect(cfg.Color)
	}

	if cfg.ShowGraph && !cfg.Headless && cfg.Layout != terminal.LayoutWaterfall {
		m.graph = diag.NewEntropyGraph(256)
	}

	if !cfg.Headless && cfg.Layout != terminal.LayoutWaterfall && (cfg.ShowDashboard || (cfg.Layout != terminal.LayoutCompact && profile.Interactive)) {
		m.dashboard = diag.NewDashboard(256)
	}

	if cfg.ShowWaterfall && !cfg.Headless {
		columns, rows := cfg.WaterfallColumns, cfg.WaterfallRows
		if columns == 0 {
			columns = diag.MaxWaterfallColumns
			if cfg.Layout == terminal.LayoutCompact || !profile.Interactive {
				columns = 32
			}
		}

		if rows == 0 {
			rows = diag.MaxWaterfallRows
			if cfg.Layout == terminal.LayoutCompact || !profile.Interactive {
				rows = 8
			}
		}

		m.waterfall = diag.NewWaterfall(columns, rows, cfg.WaterfallMode)
	}

	interval := profile.DisplayInterval(cfg.DisplayInterval)

	display := time.NewTicker(interval)
	defer display.Stop()

	var performanceTick <-chan time.Time

	if cfg.ReportPerformance {
		performanceTicker := time.NewTicker(time.Second)
		defer performanceTicker.Stop()

		performanceTick = performanceTicker.C
	}

	for {
		select {
		case <-performanceTick:
			if err := report.performance(ctx, m); err != nil {
				if report.failure == nil && contextEnded(ctx) {
					return stopReason(parent), nil
				}

				return reasonReportError, err
			}
		case <-ctx.Done():
			return stopReason(parent), nil
		case <-display.C:
			if !cfg.Headless {
				m.render()
			}
		case frame, ok := <-frames:
			if !ok {
				if contextEnded(ctx) {
					return stopReason(parent), nil
				}

				select {
				case err := <-failures:
					return reasonTransportError, err
				default:
					return reasonTransportError, errors.New("entropy stream closed")
				}
			}

			if contextEnded(ctx) {
				frame.Release()

				return stopReason(parent), nil
			}

			processingStarted := time.Now()
			analysed := m.observe(frame, processingStarted)
			outputStarted := time.Now()
			writeErr := m.writeFrame(ctx, frame.Data)
			m.outputTime = time.Since(outputStarted)

			frame.Release()

			if analysed {
				if err := report.sample(ctx, m); err != nil {
					// Cancellation before Encode leaves a healthy reporter.
					// Preserve independent writeout errors below; cancellation
					// during an actual report write remains a report failure.
					if report.failure != nil || !contextEnded(ctx) || !errors.Is(err, ctx.Err()) {
						return reasonReportError, errors.Join(err, writeErr)
					}
				}
			}

			if cfg.Adaptive {
				m.pacing.observe(frame.ReceiveWait + time.Since(processingStarted))
			}

			if writeErr != nil {
				if contextEnded(ctx) && (errors.Is(writeErr, context.Canceled) || errors.Is(writeErr, context.DeadlineExceeded)) {
					return stopReason(parent), nil
				}

				return reasonWriteoutError, writeErr
			}

			if cfg.OutputBytes > 0 && m.outputBytes >= uint64(cfg.OutputBytes) {
				return reasonOutputLimit, nil
			}
		}
	}
}

func stopReason(parent context.Context) string {
	if contextEnded(parent) {
		return reasonInterrupted
	}

	return reasonDuration
}

// Socket deadlines may fire just before the context timer is scheduled.
func contextEnded(ctx context.Context) bool {
	if ctx.Err() != nil {
		return true
	}

	deadline, ok := ctx.Deadline()

	return ok && !time.Now().Before(deadline)
}

func pullFramesWithPacing(ctx context.Context, cfg *config.Config, endpoint string, out chan<- client.StreamFrame, pacing *acquisitionPacing) error {
	var reader client.PullFrameReader
	if cfg.Headless {
		reader = client.NewBufferedPullFrameReader(cfg.Slice)
	}

	ticker := time.NewTicker(cfg.Refresh)
	defer ticker.Stop()

	previousStart := time.Now()

	for {
		cycleStarted := time.Now()

		if cfg.Adaptive && pacing != nil {
			interval := time.Duration(pacing.interval.Load())
			if !waitContext(ctx, max(0, interval-time.Since(previousStart))) {
				return ctx.Err()
			}
		} else {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-ticker.C:
			}
		}

		started := time.Now()
		previousStart = started
		requestCtx, cancel := context.WithTimeout(ctx, cfg.PullRequestTimeout())
		frame, err := reader.Fetch(requestCtx, endpoint, cfg.Slice)
		wait := time.Since(started)

		cancel()

		if err != nil {
			return fmt.Errorf("fetch entropy: %w", err)
		}

		frame.ReceiveWait = wait
		frame.CycleRuntime = time.Since(cycleStarted)

		select {
		case out <- frame:
		case <-ctx.Done():
			frame.Release()

			return ctx.Err()
		}
	}
}
