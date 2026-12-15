package imagebed

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
	"unicode/utf8"
)

type checkerFunc func(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error)

func (f checkerFunc) Health(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
	return f(ctx, baseURL, apiPath, token)
}

func okHealth() *HealthResult {
	return &HealthResult{OK: true, StorageWritable: true, PHP: "8.2.20", Formats: []string{"png", "webp"}}
}

func TestWatchdogNoTargetSkipsProbe(t *testing.T) {
	var calls atomic.Int32
	checker := checkerFunc(func(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
		calls.Add(1)
		return okHealth(), nil
	})
	var logs []string
	w := NewWatchdog(checker, 60*time.Second, "", "", func(format string, args ...any) {
		logs = append(logs, fmt.Sprintf(format, args...))
	})

	if w.Probe(context.Background()) {
		t.Fatal("Probe without a target must be false")
	}
	if calls.Load() != 0 {
		t.Fatalf("checker must not be called without target, calls=%d", calls.Load())
	}
	if len(logs) != 0 {
		t.Fatalf("no target must not log, got %v", logs)
	}
	snap := w.Snapshot()
	if !snap.Watch.Enabled || snap.Watch.IntervalSecs != 60 || snap.Watch.Target != nil {
		t.Fatalf("watch before target: %+v", snap.Watch)
	}
	if snap.Watch.LastProbeAt != nil || snap.Watch.LastProbeOK != nil || snap.Watch.LastOKAt != nil {
		t.Fatalf("probe fields must be null before first probe: %+v", snap.Watch)
	}
	if snap.LastCleanup != nil || snap.LastUsageAt != nil {
		t.Fatalf("cleanup/usage must be null before any record: %+v", snap)
	}
}

func TestWatchdogRunWithoutTargetDoesNotProbe(t *testing.T) {
	var calls atomic.Int32
	w := NewWatchdog(
		checkerFunc(func(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
			calls.Add(1)
			return okHealth(), nil
		}),
		10*time.Millisecond,
		"",
		"",
		nil,
	)
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		w.Run(ctx)
		close(done)
	}()
	time.Sleep(50 * time.Millisecond)
	cancel()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("watchdog Run did not exit")
	}
	if calls.Load() != 0 {
		t.Fatalf("watchdog must skip probes without target, calls=%d", calls.Load())
	}
}

func TestWatchdogDisabledSkipsProbeAndRun(t *testing.T) {
	var calls atomic.Int32
	w := NewWatchdog(
		checkerFunc(func(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
			calls.Add(1)
			return okHealth(), nil
		}),
		0,
		"",
		"",
		nil,
	)
	w.RememberTarget("https://imagebed.example/", "GPT/api.php")
	if w.Probe(context.Background()) {
		t.Fatal("disabled watchdog must not report a healthy probe")
	}
	if calls.Load() != 0 {
		t.Fatalf("disabled watchdog must not call checker, calls=%d", calls.Load())
	}
	snap := w.Snapshot()
	if snap.Watch.Enabled || snap.Watch.IntervalSecs != 0 {
		t.Fatalf("disabled watch must report enabled=false/interval=0: %+v", snap.Watch)
	}
	if snap.Watch.Target == nil || snap.Watch.Target.BaseURL != "https://imagebed.example" ||
		snap.Watch.Target.APIPath != "/GPT/api.php" {
		t.Fatalf("disabled watchdog should still remember target: %+v", snap.Watch.Target)
	}

	done := make(chan struct{})
	go func() {
		w.Run(context.Background())
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("disabled watchdog Run should return immediately")
	}
}

func TestWatchdogInitialTargetSeed(t *testing.T) {
	w := NewWatchdog(nil, 60*time.Second, "https://imagebed.example/", "", nil)
	target := w.Target()
	if target == nil || target.BaseURL != "https://imagebed.example" || target.APIPath != "/GPT/api.php" {
		t.Fatalf("initial target: %+v", target)
	}
	snap := w.Snapshot()
	if snap.Watch.Target == nil || *snap.Watch.Target != *target {
		t.Fatalf("snapshot target: %+v", snap.Watch.Target)
	}
	if !snap.Watch.Enabled || snap.Watch.IntervalSecs != 60 {
		t.Fatalf("initial watch: %+v", snap.Watch)
	}

	var logs []string
	bad := NewWatchdog(nil, 60*time.Second, "ftp://imagebed.example", "", func(format string, args ...any) {
		logs = append(logs, fmt.Sprintf(format, args...))
	})
	if bad.Target() != nil {
		t.Fatalf("invalid initial target must be ignored: %+v", bad.Target())
	}
	if len(logs) != 1 || !strings.Contains(logs[0], "invalid initial target") {
		t.Fatalf("invalid initial target log: %v", logs)
	}
}

func TestWatchdogProbeTransitionsAndLogs(t *testing.T) {
	var mode atomic.Int32 // 0 ok, 1 HTTP 500, 2 ok=false, 3 storage writable=false
	healthServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("action") != "health" {
			t.Errorf("health probe action: %q", r.URL.RawQuery)
		}
		if got := r.Header.Get("X-Api-Token"); got != "" {
			t.Errorf("health probe must not send X-Api-Token, got %q", got)
		}
		switch mode.Load() {
		case 1:
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte("upstream boom"))
		case 2:
			_, _ = w.Write([]byte(`{"code":0,"data":{"ok":false,"storage_writable":true}}`))
		case 3:
			_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":false}}`))
		default:
			_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true,"php":"8.2.20","formats":"png,webp"}}`))
		}
	}))
	defer healthServer.Close()

	var logsMu sync.Mutex
	var logs []string
	logf := func(format string, args ...any) {
		logsMu.Lock()
		logs = append(logs, fmt.Sprintf(format, args...))
		logsMu.Unlock()
	}
	logCount := func() int {
		logsMu.Lock()
		defer logsMu.Unlock()
		return len(logs)
	}
	logAt := func(index int) string {
		logsMu.Lock()
		defer logsMu.Unlock()
		return logs[index]
	}

	w := NewWatchdog(NewClient(), 60*time.Second, "", "", logf)
	w.RememberTarget(healthServer.URL, "/GPT/api.php")
	ctx := context.Background()

	// 1. first success -> imagebed_health_ok
	if !w.Probe(ctx) {
		t.Fatal("probe should be healthy")
	}
	snap := w.Snapshot()
	if snap.Watch.LastProbeOK == nil || !*snap.Watch.LastProbeOK {
		t.Fatalf("last_probe_ok: %+v", snap.Watch)
	}
	if snap.Watch.LastProbeAt == nil || snap.Watch.LastOKAt == nil {
		t.Fatalf("probe timestamps missing: %+v", snap.Watch)
	}
	if _, err := time.Parse(time.RFC3339, *snap.Watch.LastProbeAt); err != nil {
		t.Fatalf("last_probe_at format: %v", err)
	}
	if snap.Watch.ConsecutiveFailures != 0 || snap.Watch.LastError != "" || snap.Watch.ElapsedMs < 0 {
		t.Fatalf("success state: %+v", snap.Watch)
	}
	if snap.Watch.Target == nil || snap.Watch.Target.BaseURL != healthServer.URL {
		t.Fatalf("probe target: %+v", snap.Watch.Target)
	}
	if logCount() != 1 || !strings.Contains(logAt(0), "imagebed_health_ok") {
		t.Fatalf("first-success logs: %v", logs)
	}
	lastOK := *snap.Watch.LastOKAt

	// 2. same state -> no additional log
	if !w.Probe(ctx) {
		t.Fatal("second probe should be healthy")
	}
	if logCount() != 1 {
		t.Fatalf("repeated success must not log again: %v", logs)
	}

	// 3. HTTP 500 -> one degraded log, last_ok_at preserved
	mode.Store(1)
	if w.Probe(ctx) {
		t.Fatal("HTTP 500 probe should fail")
	}
	snap = w.Snapshot()
	if snap.Watch.LastProbeOK == nil || *snap.Watch.LastProbeOK {
		t.Fatalf("last_probe_ok after failure: %+v", snap.Watch)
	}
	if snap.Watch.ConsecutiveFailures != 1 {
		t.Fatalf("consecutive failures: %d", snap.Watch.ConsecutiveFailures)
	}
	if snap.Watch.LastError == "" || !strings.Contains(snap.Watch.LastError, "500") {
		t.Fatalf("last_error: %q", snap.Watch.LastError)
	}
	if snap.Watch.LastOKAt == nil || *snap.Watch.LastOKAt != lastOK {
		t.Fatalf("last_ok_at must be preserved during failures: %v vs %v", snap.Watch.LastOKAt, lastOK)
	}
	if logCount() != 2 || !strings.Contains(logAt(1), "imagebed_health_degraded") ||
		!strings.Contains(logAt(1), "consecutive_failures=1") {
		t.Fatalf("degraded log: %v", logs)
	}

	// 4. repeated failure -> count increases, no extra log
	if w.Probe(ctx) {
		t.Fatal("second HTTP 500 probe should fail")
	}
	snap = w.Snapshot()
	if snap.Watch.ConsecutiveFailures != 2 {
		t.Fatalf("consecutive failures after second failure: %d", snap.Watch.ConsecutiveFailures)
	}
	if logCount() != 2 {
		t.Fatalf("repeated failure must not log again: %v", logs)
	}

	// 5. recovery -> imagebed_health_ok, failures reset
	mode.Store(0)
	if !w.Probe(ctx) {
		t.Fatal("recovered probe should be healthy")
	}
	snap = w.Snapshot()
	if snap.Watch.ConsecutiveFailures != 0 || snap.Watch.LastError != "" {
		t.Fatalf("recovery state: %+v", snap.Watch)
	}
	if logCount() != 3 || !strings.Contains(logAt(2), "imagebed_health_ok") {
		t.Fatalf("recovery log: %v", logs)
	}

	// 6. storage not writable -> degraded even when ok=true
	mode.Store(3)
	if w.Probe(ctx) {
		t.Fatal("unwritable storage must be degraded")
	}
	snap = w.Snapshot()
	if snap.Watch.ConsecutiveFailures != 1 || !strings.Contains(snap.Watch.LastError, "storage") {
		t.Fatalf("unwritable storage state: %+v", snap.Watch)
	}
	if logCount() != 4 || !strings.Contains(logAt(3), "imagebed_health_degraded") {
		t.Fatalf("unwritable storage log: %v", logs)
	}

	// 7. ok=false while already degraded -> failures increment, no extra log
	mode.Store(2)
	if w.Probe(ctx) {
		t.Fatal("ok=false must be degraded")
	}
	snap = w.Snapshot()
	if snap.Watch.ConsecutiveFailures != 2 || !strings.Contains(snap.Watch.LastError, "ok=false") {
		t.Fatalf("ok=false state: %+v", snap.Watch)
	}
	if logCount() != 4 {
		t.Fatalf("still-degraded failure must not log again: %v", logs)
	}
}

func TestWatchdogTargetChangeResetsProbeState(t *testing.T) {
	serverA := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true}}`))
	}))
	defer serverA.Close()
	serverB := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true}}`))
	}))
	defer serverB.Close()

	var logsMu sync.Mutex
	var logs []string
	w := NewWatchdog(NewClient(), 60*time.Second, "", "", func(format string, args ...any) {
		logsMu.Lock()
		logs = append(logs, fmt.Sprintf(format, args...))
		logsMu.Unlock()
	})
	w.RememberTarget(serverA.URL, "/GPT/api.php")
	if !w.Probe(context.Background()) {
		t.Fatal("probe A should succeed")
	}
	before := w.Snapshot()
	if before.Watch.LastProbeAt == nil || before.Watch.LastOKAt == nil || before.Watch.LastProbeOK == nil {
		t.Fatalf("probe A state: %+v", before.Watch)
	}

	w.RememberTarget(serverB.URL, "/GPT/api.php")
	reset := w.Snapshot()
	if reset.Watch.Target == nil || reset.Watch.Target.BaseURL != serverB.URL {
		t.Fatalf("target after switch: %+v", reset.Watch.Target)
	}
	if reset.Watch.LastProbeAt != nil || reset.Watch.LastProbeOK != nil ||
		reset.Watch.LastOKAt != nil || reset.Watch.ConsecutiveFailures != 0 ||
		reset.Watch.LastError != "" || reset.Watch.ElapsedMs != 0 {
		t.Fatalf("target switch must reset probe state: %+v", reset.Watch)
	}

	if !w.Probe(context.Background()) {
		t.Fatal("probe B should succeed")
	}
	if len(logs) != 2 || !strings.Contains(logs[0], "imagebed_health_ok") ||
		!strings.Contains(logs[1], "imagebed_health_ok") {
		t.Fatalf("target switch should log a fresh transition: %v", logs)
	}
}

func TestWatchdogRunProbesOnInterval(t *testing.T) {
	var probes atomic.Int32
	checker := checkerFunc(func(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
		probes.Add(1)
		return okHealth(), nil
	})
	var logsMu sync.Mutex
	var logs []string
	w := NewWatchdog(checker, 10*time.Millisecond, "https://imagebed.example", "/GPT/api.php", func(format string, args ...any) {
		logsMu.Lock()
		logs = append(logs, fmt.Sprintf(format, args...))
		logsMu.Unlock()
	})
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		w.Run(ctx)
		close(done)
	}()
	deadline := time.Now().Add(2 * time.Second)
	for probes.Load() < 3 && time.Now().Before(deadline) {
		time.Sleep(5 * time.Millisecond)
	}
	cancel()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("watchdog Run did not exit after cancel")
	}
	if got := probes.Load(); got < 3 {
		t.Fatalf("watchdog should probe repeatedly, got %d", got)
	}
	snap := w.Snapshot()
	if snap.Watch.LastProbeAt == nil || snap.Watch.LastProbeOK == nil || !*snap.Watch.LastProbeOK {
		t.Fatalf("watch after run: %+v", snap.Watch)
	}
	logsMu.Lock()
	defer logsMu.Unlock()
	if len(logs) != 1 || !strings.Contains(logs[0], "imagebed_health_ok") {
		t.Fatalf("steady healthy probes should log only once: %v", logs)
	}
}

func TestWatchdogProbeTimeout(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
		}
	}))
	defer server.Close()

	w := NewWatchdog(NewClient(), 60*time.Second, "", "", nil)
	w.probeTimeout = 50 * time.Millisecond
	w.RememberTarget(server.URL, "/GPT/api.php")
	started := time.Now()
	if w.Probe(context.Background()) {
		t.Fatal("probe should time out")
	}
	if elapsed := time.Since(started); elapsed > time.Second {
		t.Fatalf("probe timeout took too long: %s", elapsed)
	}
	snap := w.Snapshot()
	if snap.Watch.ConsecutiveFailures != 1 || snap.Watch.LastError == "" {
		t.Fatalf("timeout state: %+v", snap.Watch)
	}
	if !strings.Contains(snap.Watch.LastError, "timed out") {
		t.Fatalf("timeout error: %q", snap.Watch.LastError)
	}
	if snap.Watch.LastProbeOK == nil || *snap.Watch.LastProbeOK {
		t.Fatalf("timeout last_probe_ok: %+v", snap.Watch.LastProbeOK)
	}
}

func TestWatchdogRecordCleanupAndUsage(t *testing.T) {
	w := NewWatchdog(nil, 60*time.Second, "", "", nil)
	before := time.Now().UTC().Add(-time.Second)

	w.RecordCleanup(&CleanupResult{Removed: 26, FreedMB: 31.1}, nil, 123*time.Millisecond, "secret-token")
	snap := w.Snapshot()
	cleanup := snap.LastCleanup
	if cleanup == nil {
		t.Fatal("last_cleanup should be recorded")
	}
	if !cleanup.OK || cleanup.Removed != 26 || cleanup.FreedMB != 31.1 || cleanup.Error != "" || cleanup.ElapsedMs != 123 {
		t.Fatalf("cleanup record: %+v", cleanup)
	}
	at, err := time.Parse(time.RFC3339, cleanup.At)
	if err != nil || at.Before(before) {
		t.Fatalf("cleanup at %q: %v", cleanup.At, err)
	}
	if snap.LastUsageAt != nil {
		t.Fatalf("last_usage_at should be null before usage: %v", snap.LastUsageAt)
	}

	w.RecordUsage()
	snap = w.Snapshot()
	if snap.LastUsageAt == nil {
		t.Fatal("last_usage_at should be set after RecordUsage")
	}
	if _, err := time.Parse(time.RFC3339, *snap.LastUsageAt); err != nil {
		t.Fatalf("last_usage_at format: %v", err)
	}

	// Failure: removed/freed zeroed, error sanitized/truncated, token redacted.
	w.RecordCleanup(
		nil,
		fmt.Errorf("imagebed HTTP 500: token secret-token rejected\nline2"),
		50*time.Millisecond,
		"secret-token",
	)
	snap = w.Snapshot()
	cleanup = snap.LastCleanup
	if cleanup == nil {
		t.Fatal("failed cleanup should still be recorded")
	}
	if cleanup.OK || cleanup.Removed != 0 || cleanup.FreedMB != 0 || cleanup.ElapsedMs != 50 {
		t.Fatalf("failed cleanup record: %+v", cleanup)
	}
	if strings.Contains(cleanup.Error, "secret-token") || !strings.Contains(cleanup.Error, "***") {
		t.Fatalf("cleanup error not redacted: %q", cleanup.Error)
	}
	if strings.ContainsAny(cleanup.Error, "\r\n\t") || !strings.Contains(cleanup.Error, "HTTP 500") {
		t.Fatalf("cleanup error not sanitized: %q", cleanup.Error)
	}

	// Negative values and elapsed are clamped.
	w.RecordCleanup(&CleanupResult{Removed: -2, FreedMB: -1}, nil, -5*time.Millisecond, "")
	snap = w.Snapshot()
	cleanup = snap.LastCleanup
	if cleanup.Removed != 0 || cleanup.FreedMB != 0 || cleanup.ElapsedMs != 0 {
		t.Fatalf("negative cleanup record not clamped: %+v", cleanup)
	}
}

func TestSanitizeError(t *testing.T) {
	if got := SanitizeError("token abc123\nline\t2", "abc123"); got != "token *** line 2" {
		t.Fatalf("sanitize: got %q", got)
	}
	if got := SanitizeError("  a\x00b  "); got != "ab" {
		t.Fatalf("control/space strip: got %q", got)
	}
	long := strings.Repeat("x", watchErrorLimit+10)
	got := SanitizeError(long)
	if utf8.RuneCountInString(got) != watchErrorLimit+1 || !strings.HasSuffix(got, "…") {
		t.Fatalf("truncate: runes=%d suffix=%q", utf8.RuneCountInString(got), got[len(got)-1:])
	}
	if got := SanitizeError(""); got != "" {
		t.Fatalf("empty: %q", got)
	}
}

func TestWatchdogConcurrentAccess(t *testing.T) {
	var probes atomic.Int32
	checker := checkerFunc(func(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
		probes.Add(1)
		return okHealth(), nil
	})
	w := NewWatchdog(checker, time.Hour, "", "", nil)
	var wg sync.WaitGroup
	for worker := 0; worker < 8; worker++ {
		wg.Add(1)
		go func(worker int) {
			defer wg.Done()
			for i := 0; i < 100; i++ {
				if i%3 == 0 {
					w.RememberTarget(
						fmt.Sprintf("https://imagebed-%d.example", (worker+i)%3),
						"/GPT/api.php",
					)
				}
				switch i % 4 {
				case 0:
					w.Probe(context.Background())
				case 1:
					_ = w.Snapshot()
				case 2:
					w.RecordUsage()
				case 3:
					w.RecordCleanup(&CleanupResult{Removed: int64(i), FreedMB: float64(i)}, nil, time.Millisecond, "")
				}
			}
		}(worker)
	}
	wg.Wait()
	snap := w.Snapshot()
	if snap.Watch.Target == nil {
		t.Fatal("concurrent accesses should leave a target")
	}
	if snap.LastCleanup == nil || snap.LastUsageAt == nil {
		t.Fatalf("concurrent accesses should record cleanup/usage: %+v", snap)
	}
	if snap.Watch.ConsecutiveFailures < 0 || snap.Watch.ElapsedMs < 0 {
		t.Fatalf("invalid watch counters: %+v", snap.Watch)
	}
}
