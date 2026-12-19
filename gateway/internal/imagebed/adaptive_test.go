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
