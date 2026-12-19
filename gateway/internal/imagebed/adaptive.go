package imagebed

import (
	"context"
	"math"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Adaptive upload scheduling (1.9.82).
//
// Upload concurrency used to be a fixed semaphore (IMAGEBED_UPLOAD_CONCURRENCY,
// default 16).  The adaptive scheduler below treats that as a baseline, raises
// the gate only when uploads are actually waiting for a slot AND the host has
// measurable CPU/memory headroom, then backs off when the host is busy, an
// attempt failed recently, or upload latency is already abnormal.  It never
// changes retry counts, timeouts, coalescing, or fallback policy.

const (
	// DefaultAdaptiveInterval is how often the scheduler samples resources.
	DefaultAdaptiveInterval = 2 * time.Second
	adaptiveCPUHigh         = 75.0
	adaptiveCPULow          = 35.0
	adaptiveMemHigh         = 85.0
	adaptiveMemLow          = 60.0
	adaptiveLatencyGuardMs  = 60_000.0
	adaptiveFailureCooldown = 90 * time.Second
)

// ResourceSample is a point-in-time host resource reading.  Valid=false means
// the probe could not produce both a CPU delta and a memory reading yet (for
// example the first /proc/stat sample or non-Linux hosts); the scheduler then
// holds its current limit unchanged.
type ResourceSample struct {
	CPUPercent    float64
	MemoryPercent float64
	Valid         bool
	At            time.Time
}

// ResourceProbe supplies host resource readings.  Tests use a fake probe;
// production uses NewProcResourceProbe.
type ResourceProbe interface {
	Sample() ResourceSample
}

type gateSnapshot struct {
	Limit   int
	InUse   int
	Waiting int
}

// uploadGate is a context-aware counting gate whose limit can change at run
// time.  Unlike a buffered channel it can grow and shrink without dropping in-
// flight slots or leaking woken waiters.
type uploadGate struct {
	mu      sync.Mutex
	limit   int
	inUse   int
	waiters []chan struct{}
}

func newUploadGate(limit int) *uploadGate {
	if limit < 1 {
		limit = 1
	}
	return &uploadGate{limit: limit}
}

func (g *uploadGate) acquire(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	g.mu.Lock()
	if g.inUse < g.limit {
		g.inUse++
		g.mu.Unlock()
		return nil
	}
	waiter := make(chan struct{}, 1)
	g.waiters = append(g.waiters, waiter)
	g.mu.Unlock()

	select {
	case <-waiter:
		return nil
	case <-ctx.Done():
		g.mu.Lock()
		for i, candidate := range g.waiters {
			if candidate == waiter {
				g.waiters = append(g.waiters[:i], g.waiters[i+1:]...)
				g.mu.Unlock()
				return ctx.Err()
			}
		}
		g.mu.Unlock()
		// release() may have granted this waiter between our select and lock.
		// Drain that buffered grant and give the slot back, then report ctx.
		select {
		case <-waiter:
		default:
		}
		g.release()
		return ctx.Err()
	}
}

func (g *uploadGate) release() {
	g.mu.Lock()
	if g.inUse > 0 {
		g.inUse--
	}
	g.wakeLocked()
	g.mu.Unlock()
}

func (g *uploadGate) wakeLocked() {
	for g.inUse < g.limit && len(g.waiters) > 0 {
		waiter := g.waiters[0]
		g.waiters = g.waiters[1:]
		g.inUse++
		waiter <- struct{}{} // buffered (cap 1); never blocks under lock
	}
}

func (g *uploadGate) setLimit(limit int) {
	if limit < 1 {
		limit = 1
	}
	g.mu.Lock()
	if g.limit != limit {
		g.limit = limit
		g.wakeLocked()
	}
	g.mu.Unlock()
}

func (g *uploadGate) snapshot() gateSnapshot {
	g.mu.Lock()
	defer g.mu.Unlock()
	return gateSnapshot{Limit: g.limit, InUse: g.inUse, Waiting: len(g.waiters)}
}

// --------------------------------------------------------------------------
// /proc resource probe (Linux).  Non-Linux hosts read errors -> Valid=false.
// --------------------------------------------------------------------------

type procResourceProbe struct {
	mu        sync.Mutex
	haveCPU   bool
	prevTotal uint64
	prevIdle  uint64
}

// NewProcResourceProbe returns a host CPU/memory sampler backed by /proc.
func NewProcResourceProbe() ResourceProbe {
	return &procResourceProbe{}
}

func (p *procResourceProbe) Sample() ResourceSample {
	p.mu.Lock()
	defer p.mu.Unlock()
	sample := ResourceSample{At: time.Now()}
	memOK := false
	if raw, err := os.ReadFile("/proc/meminfo"); err == nil {
		if percent, ok := parseMeminfoPercent(string(raw)); ok {
			sample.MemoryPercent = percent
			memOK = true
		}
	}
	cpuOK := false
	if raw, err := os.ReadFile("/proc/stat"); err == nil {
		total, idle, ok := parseProcStatCPU(string(raw))
		if ok {
			if p.haveCPU && total > p.prevTotal && idle >= p.prevIdle {
				totalDelta := total - p.prevTotal
				idleDelta := idle - p.prevIdle
				if idleDelta > totalDelta {
					idleDelta = totalDelta
				}
				sample.CPUPercent = 100 * (1 - float64(idleDelta)/float64(totalDelta))
				if sample.CPUPercent < 0 {
					sample.CPUPercent = 0
				} else if sample.CPUPercent > 100 {
					sample.CPUPercent = 100
				}
				cpuOK = true
			}
			p.prevTotal = total
			p.prevIdle = idle
			p.haveCPU = true
		}
	}
	sample.Valid = cpuOK && memOK
	return sample
}

// parseProcStatCPU returns aggregate CPU jiffies and idle+iowait jiffies from
// the first "cpu ..." line of /proc/stat.
func parseProcStatCPU(text string) (total uint64, idle uint64, ok bool) {
	for _, line := range strings.Split(text, "\n") {
		fields := strings.Fields(line)
		if len(fields) < 5 || fields[0] != "cpu" {
			continue
		}
		for index, raw := range fields[1:] {
			value, err := strconv.ParseUint(raw, 10, 64)
			if err != nil {
				return 0, 0, false
			}
			total += value
			if index == 3 || index == 4 { // idle, iowait
				idle += value
			}
		}
		return total, idle, total > 0
	}
	return 0, 0, false
}

// parseMeminfoPercent returns used memory percent from MemTotal and
// MemAvailable (falling back to MemFree when MemAvailable is absent).
func parseMeminfoPercent(text string) (float64, bool) {
	var total, available uint64
	var haveFree bool
	for _, line := range strings.Split(text, "\n") {
		fields := strings.Fields(line)
		if len(fields) < 2 {
			continue
		}
		value, err := strconv.ParseUint(fields[1], 10, 64)
		if err != nil {
			continue
		}
		switch fields[0] {
		case "MemTotal:":
			total = value
		case "MemAvailable:":
			available = value
		case "MemFree:":
			if !haveFree {
				available = value
				haveFree = true
			}
		}
	}
	if total == 0 || available > total {
		return 0, false
	}
	return 100 * float64(total-available) / float64(total), true
}

// --------------------------------------------------------------------------
// Adaptive controller
// --------------------------------------------------------------------------

type adaptiveView struct {
	mu           sync.Mutex
	cpu          float64
	memory       float64
	headroom     float64
	target       int
	lastSampleAt time.Time
	lastChangeAt time.Time
	lastReason   string
}

type uploadAdaptive struct {
	uploader *Uploader
	probe    ResourceProbe
	interval time.Duration
	base     int
	min      int
	max      int
	logf     func(format string, args ...any)

	stopCh    chan struct{}
	doneCh    chan struct{}
	closeOnce sync.Once
	view      adaptiveView
}

func newUploadAdaptive(uploader *Uploader, cfg Config) *uploadAdaptive {
	return &uploadAdaptive{
		uploader: uploader,
		probe:    cfg.ResourceProbe,
		interval: cfg.AdaptiveInterval,
		base:     cfg.Concurrency,
		min:      cfg.MinConcurrency,
		max:      cfg.MaxConcurrency,
		logf:     cfg.Logf,
		stopCh:   make(chan struct{}),
		doneCh:   make(chan struct{}),
	}
}

func (a *uploadAdaptive) start() {
	go a.run()
}

func (a *uploadAdaptive) close() {
	a.closeOnce.Do(func() {
		close(a.stopCh)
		<-a.doneCh
	})
}

func (a *uploadAdaptive) run() {
	defer close(a.doneCh)
	ticker := time.NewTicker(a.interval)
	defer ticker.Stop()
	a.tick()
	for {
		select {
		case <-a.stopCh:
			return
		case <-ticker.C:
			a.tick()
		}
	}
}

func resourceHeadroom(value, low, high float64) float64 {
	if high <= low {
		if value >= high {
			return 0
		}
		return 1
	}
	if value <= low {
		return 1
	}
	if value >= high {
		return 0
	}
	return (high - value) / (high - low)
}

func (a *uploadAdaptive) tick() {
	sample := a.probe.Sample()
	if !sample.Valid {
		return
	}
	now := sample.At
	if now.IsZero() {
		now = time.Now()
	}
	cpuHead := resourceHeadroom(sample.CPUPercent, adaptiveCPULow, adaptiveCPUHigh)
	memHead := resourceHeadroom(sample.MemoryPercent, adaptiveMemLow, adaptiveMemHigh)
	headroom := math.Min(cpuHead, memHead)
	target := a.min + int(math.Round(float64(a.max-a.min)*headroom))
	snap := a.uploader.gate.snapshot()
	ewma, lastFailure := a.uploader.adaptiveFeedback()
	limit := snap.Limit
	next := limit
	reason := ""

	failureCooling := !lastFailure.IsZero() && now.Sub(lastFailure) < adaptiveFailureCooldown
	latencyHigh := ewma > 0 && ewma >= adaptiveLatencyGuardMs
	queueBacklog := snap.Waiting > 0

	switch {
	case target < limit:
		// Host pressure: shed extra slots immediately; in-flight uploads are
		// never interrupted.
		next = target
		reason = "resource_pressure"
	case target > limit && !failureCooling &&
		(queueBacklog || (!latencyHigh && snap.InUse >= limit)):
		// Real waiters plus an idle host outweigh the latency EWMA guard:
		// slow completions can themselves be queueing delay behind the gate
		// (1.9.84 field case: in_use=16, waiting=15, ewma=271s, cpu=7.3%,
		// mem=18.8%), and holding the gate at base only extends that queue.
		// Without waiters the EWMA guard still vetoes growth.  While it is
		// overridden, add one slot per tick rather than jumping towards the
		// resource target so an unhealthy upstream can still push latency
		// back down.
		step := (target - limit + 3) / 4
		if step < 1 {
			step = 1
		}
		if queueBacklog && latencyHigh {
			step = 1
			reason = "queue_backlog_growth"
		} else {
			reason = "idle_resources_demand"
		}
		next = limit + step
		if next > target {
			next = target
		}
	case failureCooling && limit > a.base && snap.InUse < limit:
		next = limit - 1
		if next < a.base {
			next = a.base
		}
		reason = "failure_backoff"
	case limit > a.base && snap.Waiting == 0 && snap.InUse < a.base:
		// Hysteresis: hold the extra slots while the baseline is still
		// saturated.  Decaying when inUse < limit (e.g. 16 < 20) produced a
		// 16→20→19→18→17→16 sawtooth every 2s while 16 upload workers stayed
		// busy, which hid the extra capacity exactly when the backlog needed
		// it.  Only start ratcheting down once usage falls below baseline.
		next = limit - 1
		reason = "demand_decay"
	case limit < a.base && target >= a.base && snap.Waiting == 0 && snap.InUse < limit:
		next = limit + 1
		reason = "restore_base"
	}
	if next < a.min {
		next = a.min
	}
	if next > a.max {
		next = a.max
	}
	if next < 1 {
		next = 1
	}
	if next != limit {
		a.uploader.gate.setLimit(next)
		if a.logf != nil {
			a.logf(
				"gateway: imagebed_adaptive limit=%d base=%d min=%d max=%d cpu=%.1f mem=%.1f wait=%d in_use=%d ewma_ms=%.0f reason=%s",
				next, a.base, a.min, a.max, sample.CPUPercent, sample.MemoryPercent,
				snap.Waiting, snap.InUse, ewma, reason,
			)
		}
	}
	a.view.mu.Lock()
	a.view.cpu = sample.CPUPercent
	a.view.memory = sample.MemoryPercent
	a.view.headroom = headroom
	a.view.target = target
	a.view.lastSampleAt = now
	if next != limit {
		a.view.lastChangeAt = now
		a.view.lastReason = reason
	}
	a.view.mu.Unlock()
}

// UploadAdaptiveStats is the additive diagnostics block on UploadStats.  It is
// emitted as imagebed.uploads.adaptive by /v1/ops/summary; non-adaptive
// uploaders omit it.
type UploadAdaptiveStats struct {
	Enabled        bool    `json:"enabled"`
	Limit          int     `json:"limit"`
	Base           int     `json:"base"`
	Min            int     `json:"min"`
	Max            int     `json:"max"`
	InUse          int     `json:"in_use"`
	Waiting        int     `json:"waiting"`
	CPUPercent     float64 `json:"cpu_percent"`
	MemoryPercent  float64 `json:"memory_percent"`
	Headroom       float64 `json:"headroom"`
	ResourceTarget int     `json:"resource_target"`
	LatencyEwmaMs  float64 `json:"latency_ewma_ms"`
	LastChangeAt   *string `json:"last_change_at"`
	LastReason     string  `json:"last_reason"`
}

func (a *uploadAdaptive) snapshot() *UploadAdaptiveStats {
	snap := a.uploader.gate.snapshot()
	ewma, _ := a.uploader.adaptiveFeedback()
	a.view.mu.Lock()
	cpu := a.view.cpu
	memory := a.view.memory
	headroom := a.view.headroom
	target := a.view.target
	lastChangeAt := a.view.lastChangeAt
	lastReason := a.view.lastReason
	a.view.mu.Unlock()
	out := &UploadAdaptiveStats{
		Enabled:        true,
		Limit:          snap.Limit,
		Base:           a.base,
		Min:            a.min,
		Max:            a.max,
		InUse:          snap.InUse,
		Waiting:        snap.Waiting,
		CPUPercent:     round1(cpu),
		MemoryPercent:  round1(memory),
		Headroom:       round3(headroom),
		ResourceTarget: target,
		LatencyEwmaMs:  math.Round(ewma),
		LastReason:     lastReason,
	}
	if !lastChangeAt.IsZero() {
		at := lastChangeAt.Format(time.RFC3339)
		out.LastChangeAt = &at
	}
	return out
}

func round1(value float64) float64 { return math.Round(value*10) / 10 }
func round3(value float64) float64 { return math.Round(value*1000) / 1000 }
