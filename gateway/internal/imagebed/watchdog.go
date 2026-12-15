package imagebed

import (
	"context"
	"math"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const (
	// DefaultHealthInterval is the watchdog probe interval when
	// IMAGEBED_HEALTH_INTERVAL_SECS is unset.  Zero disables the watchdog.
	DefaultHealthInterval = 60 * time.Second
	// MinHealthInterval / MaxHealthInterval bound the env-configured interval.
	MinHealthInterval = 5 * time.Second
	MaxHealthInterval = 3600 * time.Second
	// DefaultHealthProbeTimeout caps one health request; probes also never
	// outlive the configured interval.
	DefaultHealthProbeTimeout = 15 * time.Second
	// watchErrorLimit bounds last_error / cleanup error strings in ops output.
	watchErrorLimit = 300
)

// HealthChecker is implemented by *Client and *Uploader.  The watchdog only
// needs GET action=health (no token).
type HealthChecker interface {
	Health(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error)
}

// WatchTarget is the normalized image-bed endpoint learned from requests or
// the optional IMAGEBED_HEALTH_BASE_URL/IMAGEBED_HEALTH_API_PATH seed.
type WatchTarget struct {
	BaseURL string `json:"base_url"`
	APIPath string `json:"api_path"`
}

// WatchSnapshot is the "imagebed.watch" block of /v1/ops/summary.
//
// Before the first probe the timestamp/ok fields are null and the counters are
// zero; target is null until some /v1/imagebed/* request (or the optional env
// seed) supplies a valid endpoint.
type WatchSnapshot struct {
	Enabled             bool         `json:"enabled"`
	IntervalSecs        float64      `json:"interval_secs"`
	Target              *WatchTarget `json:"target"`
	LastProbeAt         *string      `json:"last_probe_at"`
	LastProbeOK         *bool        `json:"last_probe_ok"`
	LastOKAt            *string      `json:"last_ok_at"`
	ConsecutiveFailures int          `json:"consecutive_failures"`
	LastError           string       `json:"last_error"`
	ElapsedMs           int64        `json:"elapsed_ms"`
}

// CleanupSnapshot is the "imagebed.last_cleanup" block of /v1/ops/summary.
type CleanupSnapshot struct {
	At        string  `json:"at"`
	Removed   int64   `json:"removed"`
	FreedMB   float64 `json:"freed_mb"`
	OK        bool    `json:"ok"`
	Error     string  `json:"error"`
	ElapsedMs int64   `json:"elapsed_ms"`
}

// ImagebedSnapshot is the "imagebed" block of /v1/ops/summary.
// last_cleanup and last_usage_at are null until a cleanup/usage request has
// been observed; watch is always present with its stable schema.
type ImagebedSnapshot struct {
	Watch       WatchSnapshot    `json:"watch"`
	LastCleanup *CleanupSnapshot `json:"last_cleanup"`
	LastUsageAt *string          `json:"last_usage_at"`
}

// Watchdog probes the most recently seen image-bed target and records cleanup
// / usage observations for the gateway ops summary.  All methods are safe for
// concurrent use, including calls from HTTP handlers and the probe goroutine.
type Watchdog struct {
	mu           sync.Mutex
	checker      HealthChecker
	interval     time.Duration
	probeTimeout time.Duration
	logf         func(string, ...any)
	target       *WatchTarget

	lastProbeAt         time.Time
	lastProbeOK         *bool
	lastOKAt            time.Time
	consecutiveFailures int
	lastError           string
	elapsedMs           int64

	lastCleanup *CleanupSnapshot
	lastUsageAt time.Time
}

// NewWatchdog builds a watchdog.  interval <= 0 disables probing while still
// recording targets and cleanup/usage observations.  initialBaseURL and
// initialAPIPath are optional (IMAGEBED_HEALTH_BASE_URL / ..._API_PATH); an
// invalid seed is logged and ignored.  logf receives imagebed_health_ok /
// imagebed_health_degraded transition lines (nil disables logging).
func NewWatchdog(
	checker HealthChecker,
	interval time.Duration,
	initialBaseURL string,
	initialAPIPath string,
	logf func(string, ...any),
) *Watchdog {
	if interval < 0 {
		interval = 0
	}
	w := &Watchdog{
		checker:      checker,
		interval:     interval,
		probeTimeout: DefaultHealthProbeTimeout,
		logf:         logf,
	}
	if strings.TrimSpace(initialBaseURL) != "" {
		base, api, err := NormalizeEndpoint(initialBaseURL, initialAPIPath)
		if err != nil {
			if logf != nil {
				logf("gateway: imagebed health watchdog ignoring invalid initial target: %v", err)
			}
		} else {
			w.target = &WatchTarget{BaseURL: base, APIPath: api}
		}
	}
	return w
}

// Target returns a copy of the current target, or nil when none is known.
func (w *Watchdog) Target() *WatchTarget {
	if w == nil {
		return nil
	}
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.target == nil {
		return nil
	}
	copy := *w.target
	return &copy
}

// RememberTarget records the normalized base_url/api_path from any
// /v1/imagebed/* request.  Invalid targets are ignored.  Switching target
// resets the probe state so the first probe for the new endpoint is logged as
// a fresh transition (old last_ok_at/failure counts would be misleading).
func (w *Watchdog) RememberTarget(baseURL, apiPath string) {
	if w == nil {
		return
	}
	base, api, err := NormalizeEndpoint(baseURL, apiPath)
	if err != nil {
		return
	}
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.target != nil && w.target.BaseURL == base && w.target.APIPath == api {
		return
	}
	w.target = &WatchTarget{BaseURL: base, APIPath: api}
	w.lastProbeAt = time.Time{}
	w.lastProbeOK = nil
	w.lastOKAt = time.Time{}
	w.consecutiveFailures = 0
	w.lastError = ""
	w.elapsedMs = 0
}

// Run probes immediately (when a target is already known), then every interval
// until ctx is done.  A zero/negative interval makes Run return immediately.
func (w *Watchdog) Run(ctx context.Context) {
	if w == nil || w.interval <= 0 {
		return
	}
	w.Probe(ctx)
	ticker := time.NewTicker(w.interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if ctx.Err() != nil {
				return
			}
			w.Probe(ctx)
		}
	}
}

// Probe performs one GET ?action=health check.  It is a no-op returning false
// when the watchdog is disabled or no target has been seen yet.  A probe is
// healthy only when the PHP response says ok=true AND storage_writable=true
// (matching image_storage_service.test_imagebed).  Consecutive failures are
// counted; a state transition emits imagebed_health_ok or
// imagebed_health_degraded through the configured logger.
func (w *Watchdog) Probe(ctx context.Context) bool {
	if w == nil {
		return false
	}
	w.mu.Lock()
	interval := w.interval
	if interval <= 0 {
		w.mu.Unlock()
		return false
	}
	target := w.target
	if target == nil {
		w.mu.Unlock()
		return false
	}
	targetCopy := *target
	checker := w.checker
	timeout := w.probeTimeout
	if timeout <= 0 {
		timeout = DefaultHealthProbeTimeout
	}
	if timeout > interval {
		timeout = interval
	}
	logf := w.logf
	w.mu.Unlock()

	started := time.Now()
	healthy := false
	errText := ""
	if checker == nil {
		errText = "imagebed health checker is not configured"
	} else {
		probeCtx, cancel := context.WithTimeout(ctx, timeout)
		health, err := checker.Health(probeCtx, targetCopy.BaseURL, targetCopy.APIPath, "")
		cancel()
		switch {
		case err != nil:
			errText = SanitizeError(err.Error())
		case health == nil:
			errText = "imagebed health returned no data"
		case !health.OK:
			errText = "imagebed health reported ok=false"
		case !health.StorageWritable:
			errText = "imagebed storage is not writable"
		default:
			healthy = true
		}
	}
	if ctx.Err() != nil {
		// Caller is shutting down/cancelled: do not record a bogus failure.
		return false
	}
	elapsedMs := time.Since(started).Milliseconds()
	if elapsedMs < 0 {
		elapsedMs = 0
	}
	now := time.Now().UTC()

	w.mu.Lock()
	if w.target == nil || w.target.BaseURL != targetCopy.BaseURL || w.target.APIPath != targetCopy.APIPath {
		// Target changed while the probe was in flight; discard the stale result.
		w.mu.Unlock()
		return false
	}
	hadProbe := !w.lastProbeAt.IsZero()
	hadPrev := w.lastProbeOK != nil
	prevOK := false
	if hadPrev {
		prevOK = *w.lastProbeOK
	}
	w.lastProbeAt = now
	w.elapsedMs = elapsedMs
	if healthy {
		ok := true
		w.lastProbeOK = &ok
		w.lastOKAt = now
		w.consecutiveFailures = 0
		w.lastError = ""
	} else {
		ok := false
		w.lastProbeOK = &ok
		w.consecutiveFailures++
		w.lastError = errText
	}
	failures := w.consecutiveFailures
	w.mu.Unlock()

	if logf != nil && (!hadProbe || !hadPrev || prevOK != healthy) {
		if healthy {
			logf(
				"gateway: imagebed_health_ok base_url=%s api_path=%s elapsed_ms=%d",
				targetCopy.BaseURL,
				targetCopy.APIPath,
				elapsedMs,
			)
		} else {
			logf(
				"gateway: imagebed_health_degraded base_url=%s api_path=%s consecutive_failures=%d elapsed_ms=%d error=%s",
				targetCopy.BaseURL,
				targetCopy.APIPath,
				failures,
				elapsedMs,
				errText,
			)
		}
	}
	return healthy
}

// RecordCleanup records the last cleanup result for /v1/ops/summary.  A nil
// error marks the cleanup successful; otherwise removed/freed_mb are zeroed
// and the sanitized/truncated error is stored.  secret (the image-bed token)
// is redacted from the error text.
func (w *Watchdog) RecordCleanup(result *CleanupResult, err error, elapsed time.Duration, secret string) {
	if w == nil {
		return
	}
	now := time.Now().UTC()
	record := &CleanupSnapshot{
		At:        formatWatchTime(now),
		OK:        err == nil,
		ElapsedMs: durationMillis(elapsed),
	}
	if err != nil {
		record.Error = SanitizeError(err.Error(), secret)
	} else if result != nil {
		record.Removed = maxInt64(0, result.Removed)
		record.FreedMB = math.Max(0, result.FreedMB)
	}
	w.mu.Lock()
	w.lastCleanup = record
	w.mu.Unlock()
}

// RecordUsage notes the time of the last successful usage (stats) request.
func (w *Watchdog) RecordUsage() {
	if w == nil {
		return
	}
	now := time.Now().UTC()
	w.mu.Lock()
	w.lastUsageAt = now
	w.mu.Unlock()
}

// Snapshot returns the current imagebed ops block.  A nil watchdog returns a
// stable all-empty snapshot (disabled, no target, no history).
func (w *Watchdog) Snapshot() ImagebedSnapshot {
	snap := ImagebedSnapshot{
		Watch: WatchSnapshot{
			Enabled:      false,
			IntervalSecs: 0,
			LastError:    "",
		},
	}
	if w == nil {
		return snap
	}
	w.mu.Lock()
	defer w.mu.Unlock()
	watch := WatchSnapshot{
		Enabled:             w.interval > 0,
		IntervalSecs:        roundSeconds(w.interval),
		ConsecutiveFailures: w.consecutiveFailures,
		LastError:           w.lastError,
		ElapsedMs:           w.elapsedMs,
	}
	if w.target != nil {
		watch.Target = &WatchTarget{BaseURL: w.target.BaseURL, APIPath: w.target.APIPath}
	}
	if !w.lastProbeAt.IsZero() {
		value := formatWatchTime(w.lastProbeAt)
		watch.LastProbeAt = &value
	}
	if w.lastProbeOK != nil {
		value := *w.lastProbeOK
		watch.LastProbeOK = &value
	}
	if !w.lastOKAt.IsZero() {
		value := formatWatchTime(w.lastOKAt)
		watch.LastOKAt = &value
	}
	snap.Watch = watch
	if w.lastCleanup != nil {
		value := *w.lastCleanup
		snap.LastCleanup = &value
	}
	if !w.lastUsageAt.IsZero() {
		value := formatWatchTime(w.lastUsageAt)
		snap.LastUsageAt = &value
	}
	return snap
}

// SanitizeError redacts any provided secrets, strips control characters,
// collapses whitespace and truncates to ~300 characters for ops output.
func SanitizeError(message string, secrets ...string) string {
	value := message
	for _, secret := range secrets {
		if trimmed := strings.TrimSpace(secret); trimmed != "" {
			value = strings.ReplaceAll(value, trimmed, "***")
		}
	}
	var builder strings.Builder
	builder.Grow(len(value))
	lastSpace := false
	for _, r := range value {
		switch r {
		case '\n', '\r', '\t':
			r = ' '
		}
		if r < 0x20 || r == 0x7f {
			continue
		}
		if r == ' ' {
			if lastSpace {
				continue
			}
			lastSpace = true
		} else {
			lastSpace = false
		}
		builder.WriteRune(r)
	}
	value = strings.TrimSpace(builder.String())
	if utf8.RuneCountInString(value) > watchErrorLimit {
		runes := []rune(value)
		value = string(runes[:watchErrorLimit]) + "…"
	}
	return value
}

func formatWatchTime(value time.Time) string {
	return value.UTC().Format(time.RFC3339)
}

func roundSeconds(value time.Duration) float64 {
	if value <= 0 {
		return 0
	}
	return math.Round(value.Seconds()*1000) / 1000
}

func durationMillis(value time.Duration) int64 {
	if value < 0 {
		return 0
	}
	return value.Milliseconds()
}

func maxInt64(a, b int64) int64 {
	if a > b {
		return a
	}
	return b
}
