package imagebed

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"
	"time"
)

type fakeResourceProbe struct {
	mu     sync.Mutex
	cpu    float64
	memory float64
	valid  bool
}

func (f *fakeResourceProbe) Sample() ResourceSample {
	f.mu.Lock()
	defer f.mu.Unlock()
	return ResourceSample{
		CPUPercent:    f.cpu,
		MemoryPercent: f.memory,
		Valid:         f.valid,
		At:            time.Now(),
	}
}

func (f *fakeResourceProbe) set(cpu, memory float64) {
	f.mu.Lock()
	f.cpu = cpu
	f.memory = memory
	f.valid = true
	f.mu.Unlock()
}

func TestParseProcStatCPUAndMeminfo(t *testing.T) {
	total, idle, ok := parseProcStatCPU("cpu  100 0 50 850 20 0 0 0 0 0\ncpu0 1 2 3 4\n")
	if !ok || total != 1020 || idle != 870 {
		t.Fatalf("parseProcStatCPU = (%d, %d, %v), want (1020, 870, true)", total, idle, ok)
	}
	if _, _, ok := parseProcStatCPU("nope"); ok {
		t.Fatal("missing cpu line should be invalid")
	}

	percent, ok := parseMeminfoPercent("MemTotal: 1000 kB\nMemAvailable: 250 kB\n")
	if !ok || percent != 75 {
		t.Fatalf("parseMeminfoPercent = (%v, %v), want (75, true)", percent, ok)
	}
	percent, ok = parseMeminfoPercent("MemTotal: 1000 kB\nMemFree: 400 kB\n")
	if !ok || percent != 60 {
		t.Fatalf("MemFree fallback = (%v, %v), want (60, true)", percent, ok)
	}
}

func TestUploadGateContextCancellationRemovesWaiter(t *testing.T) {
	gate := newUploadGate(1)
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatalf("initial acquire: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- gate.acquire(ctx) }()
	deadline := time.Now().Add(time.Second)
	for gate.snapshot().Waiting == 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if gate.snapshot().Waiting != 1 {
		t.Fatalf("waiter not registered: %+v", gate.snapshot())
	}
	cancel()
	select {
	case err := <-done:
		if err == nil || !strings.Contains(err.Error(), "context canceled") {
			t.Fatalf("canceled acquire error = %v", err)
		}
	case <-time.After(time.Second):
		t.Fatal("canceled waiter did not return")
	}
	if snap := gate.snapshot(); snap.Waiting != 0 || snap.InUse != 1 {
		t.Fatalf("gate after cancellation = %+v", snap)
	}
	gate.release()
	if snap := gate.snapshot(); snap.InUse != 0 {
		t.Fatalf("gate after release = %+v", snap)
	}
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatalf("acquire after release: %v", err)
	}
	gate.release()
}

func TestAdaptiveGateGrowsWithIdleResourcesAndShrinksUnderPressure(t *testing.T) {
	probe := &fakeResourceProbe{}
	probe.set(10, 20)
	uploader := NewUploader(Config{
		Root:             t.TempDir(),
		Adaptive:         true,
		Concurrency:      2,
		MinConcurrency:   1,
		MaxConcurrency:   6,
		AdaptiveInterval: 10 * time.Millisecond,
		ResourceProbe:    probe,
	})
	defer uploader.Close()

	gate := uploader.gate
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- gate.acquire(context.Background()) }()

	deadline := time.Now().Add(2 * time.Second)
	for {
		snap := gate.snapshot()
		if snap.Limit > 2 && snap.Waiting == 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("gate did not grow under idle resources: %+v", snap)
		}
		time.Sleep(5 * time.Millisecond)
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("waiter acquire after growth: %v", err)
		}
	case <-time.After(time.Second):
		t.Fatal("waiter was not woken after gate growth")
	}
	if snap := gate.snapshot(); snap.InUse != 3 {
		t.Fatalf("in-use after growth = %+v", snap)
	}

	stats := uploader.Stats()
	if stats.Adaptive == nil || !stats.Adaptive.Enabled || stats.Adaptive.Limit <= 2 {
		t.Fatalf("adaptive stats after growth: %+v", stats.Adaptive)
	}
	raw, err := json.Marshal(stats)
	if err != nil || !strings.Contains(string(raw), `"adaptive"`) {
		t.Fatalf("adaptive stats not serialized: %v %s", err, raw)
	}

	probe.set(95, 95)
	deadline = time.Now().Add(2 * time.Second)
	for gate.snapshot().Limit != 1 {
		if time.Now().After(deadline) {
			t.Fatalf("gate did not shrink under pressure: %+v", gate.snapshot())
		}
		time.Sleep(5 * time.Millisecond)
	}
	gate.release()
	gate.release()
	gate.release()
	stats = uploader.Stats()
	if stats.Adaptive == nil || stats.Adaptive.Limit != 1 || stats.Adaptive.CPUPercent != 95 {
		t.Fatalf("adaptive stats after pressure: %+v", stats.Adaptive)
	}
	uploader.Close() // idempotent
}

func TestConfigFromEnvAdaptiveDefaultsAndOverrides(t *testing.T) {
	t.Setenv("IMAGEBED_UPLOAD_CONCURRENCY", "8")
	t.Setenv("IMAGEBED_UPLOAD_ADAPTIVE", "")
	t.Setenv("IMAGEBED_UPLOAD_MIN_CONCURRENCY", "")
	t.Setenv("IMAGEBED_UPLOAD_MAX_CONCURRENCY", "")
	t.Setenv("IMAGEBED_UPLOAD_ADAPTIVE_INTERVAL_MS", "")
	cfg := ConfigFromEnv()
	if !cfg.Adaptive || cfg.Concurrency != 8 || cfg.MinConcurrency != 4 || cfg.MaxConcurrency != 16 {
		t.Fatalf("adaptive defaults: %+v", cfg)
	}
	if cfg.AdaptiveInterval != 2*time.Second || cfg.ResourceProbe == nil {
		t.Fatalf("adaptive interval/probe: %+v", cfg)
	}
	t.Setenv("IMAGEBED_UPLOAD_ADAPTIVE", "0")
	t.Setenv("IMAGEBED_UPLOAD_MIN_CONCURRENCY", "6")
	t.Setenv("IMAGEBED_UPLOAD_MAX_CONCURRENCY", "12")
	t.Setenv("IMAGEBED_UPLOAD_ADAPTIVE_INTERVAL_MS", "500")
	cfg = ConfigFromEnv()
	if cfg.Adaptive || cfg.MinConcurrency != 6 || cfg.MaxConcurrency != 12 || cfg.AdaptiveInterval != 500*time.Millisecond {
		t.Fatalf("adaptive overrides: %+v", cfg)
	}
	fixed := NewUploader(Config{Root: t.TempDir(), Concurrency: 2})
	if fixed.adaptive != nil {
		t.Fatal("non-adaptive uploader must not start a scheduler")
	}
	fixed.Close()
}

func TestAdaptiveSchedulerRespectsRecentFailureCooldown(t *testing.T) {
	probe := &fakeResourceProbe{}
	probe.set(10, 20)
	uploader := NewUploader(Config{
		Root:             t.TempDir(),
		Adaptive:         true,
		Concurrency:      2,
		MinConcurrency:   1,
		MaxConcurrency:   6,
		AdaptiveInterval: 10 * time.Millisecond,
		ResourceProbe:    probe,
	})
	defer uploader.Close()

	uploader.statsMu.Lock()
	uploader.stats.lastAttemptFailureAt = time.Now()
	uploader.statsMu.Unlock()
	gate := uploader.gate
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { done <- gate.acquire(ctx) }()
	deadline := time.Now().Add(time.Second)
	for gate.snapshot().Waiting == 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	time.Sleep(60 * time.Millisecond)
	if limit := gate.snapshot().Limit; limit != 2 {
		t.Fatalf("gate grew during failure cooldown: limit=%d", limit)
	}
	uploader.statsMu.Lock()
	uploader.stats.lastAttemptFailureAt = time.Time{}
	uploader.statsMu.Unlock()
	for gate.snapshot().Limit == 2 && time.Now().Before(deadline.Add(time.Second)) {
		time.Sleep(5 * time.Millisecond)
	}
	if gate.snapshot().Limit <= 2 {
		t.Fatalf("gate did not grow after failure cooldown: %+v", gate.snapshot())
	}
	cancel()
	var waiterErr error
	select {
	case waiterErr = <-done:
	case <-time.After(time.Second):
		t.Fatal("waiter did not return after cancel")
	}
	gate.release()
	gate.release()
	if waiterErr == nil {
		gate.release()
	}
}

func TestAdaptiveGateHoldsGrowthWhileBaselineSaturated(t *testing.T) {
	probe := &fakeResourceProbe{}
	probe.set(10, 20)
	uploader := NewUploader(Config{
		Root:             t.TempDir(),
		Adaptive:         true,
		Concurrency:      2,
		MinConcurrency:   1,
		MaxConcurrency:   6,
		AdaptiveInterval: 10 * time.Millisecond,
		ResourceProbe:    probe,
	})
	defer uploader.Close()

	gate := uploader.gate
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := gate.acquire(context.Background()); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- gate.acquire(context.Background()) }()
	deadline := time.Now().Add(2 * time.Second)
	for gate.snapshot().Limit <= 2 {
		if time.Now().After(deadline) {
			t.Fatalf("gate did not grow: %+v", gate.snapshot())
		}
		time.Sleep(5 * time.Millisecond)
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("waiter not granted after growth")
	}

	// Drop usage to the baseline while keeping the raised limit.  The old
	// demand_decay branch dropped the limit back to base within a tick even
	// though the baseline was still fully busy.
	gate.release()
	time.Sleep(70 * time.Millisecond)
	if limit := gate.snapshot().Limit; limit <= 2 {
		t.Fatalf("raised limit ratcheted down while baseline was saturated: limit=%d", limit)
	}

	gate.release()
	gate.release()
	deadline = time.Now().Add(time.Second)
	for gate.snapshot().Limit != 2 {
		if time.Now().After(deadline) {
			t.Fatalf("gate did not decay after demand fell below baseline: %+v", gate.snapshot())
		}
		time.Sleep(5 * time.Millisecond)
	}
}

// newTickableAdaptive builds an uploader whose scheduler is not running, so a
// test can call tick() directly and assert one scheduling decision per call
// without racing the background ticker.
func newTickableAdaptive(t *testing.T, probe ResourceProbe, concurrency, min, max int) (*Uploader, *uploadAdaptive) {
	t.Helper()
	uploader := NewUploader(Config{
		Root:             t.TempDir(),
		Concurrency:      concurrency,
		MinConcurrency:   min,
		MaxConcurrency:   max,
		AdaptiveInterval: time.Hour,
		ResourceProbe:    probe,
	})
	return uploader, newUploadAdaptive(uploader, uploader.cfg)
}

func setAdaptiveFeedback(uploader *Uploader, ewmaMs float64, lastFailure time.Time) {
	uploader.statsMu.Lock()
	uploader.stats.latencyEwmaMs = ewmaMs
	uploader.stats.lastAttemptFailureAt = lastFailure
	uploader.statsMu.Unlock()
}

func acquireGateSlots(t *testing.T, gate *uploadGate, count int) {
	t.Helper()
	for i := 0; i < count; i++ {
		if err := gate.acquire(context.Background()); err != nil {
			t.Fatalf("acquire slot %d/%d: %v", i+1, count, err)
		}
	}
}

type gateWaiterGroup struct {
	cancel  context.CancelFunc
	errs    chan error
	started int
}

func startGateWaiters(t *testing.T, gate *uploadGate, count int) *gateWaiterGroup {
	t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	group := &gateWaiterGroup{cancel: cancel, errs: make(chan error, count), started: count}
	for i := 0; i < count; i++ {
		go func() { group.errs <- gate.acquire(ctx) }()
	}
	deadline := time.Now().Add(2 * time.Second)
	for gate.snapshot().Waiting < count {
		if time.Now().After(deadline) {
			cancel()
			t.Fatalf("waiters not registered: %+v", gate.snapshot())
		}
		time.Sleep(time.Millisecond)
	}
	return group
}

// stop cancels every waiter still blocked in acquire and waits for all of
// them to return, so a subsequent releaseGateSlots cannot accidentally wake
// a leftover waiter.
func (g *gateWaiterGroup) stop(t *testing.T) {
	t.Helper()
	g.cancel()
	timeout := time.After(2 * time.Second)
	for i := 0; i < g.started; i++ {
		select {
		case <-g.errs:
		case <-timeout:
			t.Fatalf("waiters did not return: %d/%d", i, g.started)
		}
	}
}

func releaseGateSlots(gate *uploadGate) {
	for i := gate.snapshot().InUse; i > 0; i-- {
		gate.release()
	}
}

func TestAdaptiveQueueBacklogGrowthOverridesHighLatencyGuard(t *testing.T) {
	const base, min, max = 16, 8, 32
	probe := &fakeResourceProbe{}
	probe.set(7.3, 18.8) // 1.9.84 field snapshot: idle host, deep upload queue.
	uploader, adaptive := newTickableAdaptive(t, probe, base, min, max)
	setAdaptiveFeedback(uploader, 271_000, time.Time{})
	gate := uploader.gate
	acquireGateSlots(t, gate, base)
	waiters := startGateWaiters(t, gate, 20)
	defer func() {
		waiters.stop(t)
		releaseGateSlots(gate)
	}()

	adaptive.tick()
	snap := gate.snapshot()
	if snap.Limit != base+1 {
		t.Fatalf("first queue-aware step = %+v, want limit %d (one slot per tick while the EWMA guard is active)", snap, base+1)
	}
	if snap.Waiting != 19 {
		t.Fatalf("waiting after first step = %d, want 19", snap.Waiting)
	}
	if got := adaptive.view.lastReason; got != "queue_backlog_growth" {
		t.Fatalf("last reason = %q, want queue_backlog_growth", got)
	}

	for i := 0; i < max-base-1; i++ {
		adaptive.tick()
	}
	if snap := gate.snapshot(); snap.Limit != max || snap.InUse != max {
		t.Fatalf("limit after queue-aware growth = %+v, want limit=%d in_use=%d", snap, max, max)
	}
	for i := 0; i < 3; i++ {
		adaptive.tick()
	}
	if snap := gate.snapshot(); snap.Limit != max {
		t.Fatalf("queue-aware growth exceeded max: %+v", snap)
	}

	// Real host pressure still shrinks the gate even with waiters and the
	// EWMA guard active; a queue must not pin capacity above the resource target.
	probe.set(95, 95)
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != min {
		t.Fatalf("pressure with waiters = %+v, want limit %d", snap, min)
	}
}

func TestAdaptiveHighLatencyStillBlocksGrowthWithoutWaiting(t *testing.T) {
	probe := &fakeResourceProbe{}
	probe.set(10, 20)
	uploader, adaptive := newTickableAdaptive(t, probe, 2, 1, 6)
	setAdaptiveFeedback(uploader, 271_000, time.Time{})
	gate := uploader.gate
	acquireGateSlots(t, gate, 2)
	defer releaseGateSlots(gate)

	for i := 0; i < 5; i++ {
		adaptive.tick()
	}
	if snap := gate.snapshot(); snap.Limit != 2 {
		t.Fatalf("high EWMA grew the gate without waiters: %+v", snap)
	}
	if got := adaptive.view.lastReason; got != "" {
		t.Fatalf("unexpected change reason without growth: %q", got)
	}

	setAdaptiveFeedback(uploader, 500, time.Time{})
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit <= 2 {
		t.Fatalf("gate did not resume normal growth after EWMA cleared: %+v", snap)
	}
}

func TestAdaptiveQueueBacklogGrowthRequiresNoFailureCooldown(t *testing.T) {
	probe := &fakeResourceProbe{}
	probe.set(10, 20)
	uploader, adaptive := newTickableAdaptive(t, probe, 2, 1, 6)
	setAdaptiveFeedback(uploader, 271_000, time.Now())
	gate := uploader.gate
	acquireGateSlots(t, gate, 2)
	waiters := startGateWaiters(t, gate, 3)
	defer func() {
		waiters.stop(t)
		releaseGateSlots(gate)
	}()

	for i := 0; i < 3; i++ {
		adaptive.tick()
	}
	if snap := gate.snapshot(); snap.Limit != 2 {
		t.Fatalf("growth during failure cooldown: %+v", snap)
	}

	setAdaptiveFeedback(uploader, 271_000, time.Time{})
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != 3 {
		t.Fatalf("queue-aware growth after cooldown: %+v, want limit 3", snap)
	}
}

func TestAdaptiveQueueBacklogGrowthStillDecaysAndBacksOff(t *testing.T) {
	probe := &fakeResourceProbe{}
	probe.set(10, 20)
	uploader, adaptive := newTickableAdaptive(t, probe, 2, 1, 6)
	setAdaptiveFeedback(uploader, 271_000, time.Time{})
	gate := uploader.gate
	acquireGateSlots(t, gate, 2)
	waiters := startGateWaiters(t, gate, 1)
	adaptive.tick()
	waiters.stop(t)
	if snap := gate.snapshot(); snap.Limit != 3 || snap.InUse != 3 || snap.Waiting != 0 {
		t.Fatalf("queue-aware growth = %+v, want limit=3 in_use=3 waiting=0", snap)
	}

	// Hysteresis: with the baseline still saturated, dropping just below the
	// raised limit must not decay the extra slot.
	gate.release()
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != 3 {
		t.Fatalf("raised limit decayed while baseline was saturated: %+v", snap)
	}

	gate.release()
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != 2 || adaptive.view.lastReason != "demand_decay" {
		t.Fatalf("decay after demand fell below baseline: %+v reason=%q", snap, adaptive.view.lastReason)
	}
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != 2 {
		t.Fatalf("decay went below the baseline: %+v", snap)
	}

	// Grow once more, then release one slot under failure cooldown: the
	// pre-existing failure_backoff branch must still step the limit down.
	acquireGateSlots(t, gate, 1) // in_use 1 -> 2 (limit is base 2)
	waiters = startGateWaiters(t, gate, 1)
	adaptive.tick()
	waiters.stop(t)
	if snap := gate.snapshot(); snap.Limit != 3 || snap.InUse != 3 {
		t.Fatalf("second queue-aware growth = %+v, want limit=3 in_use=3", snap)
	}
	setAdaptiveFeedback(uploader, 271_000, time.Now())
	gate.release() // in_use 3 -> 2, below the raised limit 3
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != 2 || adaptive.view.lastReason != "failure_backoff" {
		t.Fatalf("failure backoff = %+v reason=%q", snap, adaptive.view.lastReason)
	}
	adaptive.tick()
	if snap := gate.snapshot(); snap.Limit != 2 {
		t.Fatalf("failure backoff went below the baseline: %+v", snap)
	}
	releaseGateSlots(gate)
}
