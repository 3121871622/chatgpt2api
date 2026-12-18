package imagebed

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	// DefaultConcurrency bounds simultaneous HTTP uploads inside the gateway.
	DefaultConcurrency = 16
	// MaxConcurrency is the largest accepted IMAGEBED_UPLOAD_CONCURRENCY value.
	MaxConcurrency = 64
	// DefaultMaxAttempts is one initial attempt plus three retries
	// (backoff 1s/3s/8s), matching the requested "最多 3 次" retry budget.
	DefaultMaxAttempts = 4
	// DefaultMaxFileBytes matches the PHP image bed's 32MB upload ceiling.
	DefaultMaxFileBytes int64 = 32 * 1024 * 1024
	// budgetSlack leaves room for scheduling jitter beyond attempts + backoff.
	budgetSlack = 5 * time.Second
)

// DefaultRetryDelays is the exponential-ish backoff between attempts.
var DefaultRetryDelays = []time.Duration{1 * time.Second, 3 * time.Second, 8 * time.Second}

// Config configures an Uploader.  The zero value is usable: NewUploader fills
// defaults and ConfigFromEnv reads the operator overrides.
type Config struct {
	Client       *Client
	Root         string
	Concurrency  int
	MaxAttempts  int
	RetryDelays  []time.Duration
	MaxFileBytes int64
	// DefaultTimeout applies when a request omits timeout_secs. MinTimeout and
	// MaxTimeout clamp caller-supplied values.
	DefaultTimeout time.Duration
	MinTimeout     time.Duration
	MaxTimeout     time.Duration
	// OpsTimeout bounds usage/delete calls; cleanup gets OpsTimeout+30s.
	// Operational calls are single-attempt (no retry storm).
	OpsTimeout time.Duration
	// Adaptive enables the idle-resource upload scheduler (1.9.82).  When
	// false, Concurrency is a fixed limit exactly as before.
	Adaptive bool
	// MinConcurrency/MaxConcurrency bound the adaptive gate.  They default to
	// Concurrency for non-adaptive callers and to half/double the baseline for
	// adaptive callers (clamped to MaxConcurrency).
	MinConcurrency   int
	MaxConcurrency   int
	AdaptiveInterval time.Duration
	ResourceProbe    ResourceProbe
	// Logf optionally receives adaptive limit-change log lines.
	Logf func(format string, args ...any)
}

// ConfigFromEnv builds the production configuration.  Every variable is
// optional; defaults match the Python deployment so no compose/.env change is
// required:
//
//	IMAGEBED_LOCAL_ROOT             default {QINGMENG_DATA_DIR|DATA_DIR|data}/images
//	IMAGEBED_UPLOAD_CONCURRENCY     default 16, range 1..64
//	IMAGEBED_UPLOAD_ADAPTIVE        default 1 (0 disables the adaptive gate)
//	IMAGEBED_UPLOAD_MIN_CONCURRENCY default max(1, concurrency/2), range 1..64
//	IMAGEBED_UPLOAD_MAX_CONCURRENCY default min(64, concurrency*2), range 1..64
//	IMAGEBED_UPLOAD_ADAPTIVE_INTERVAL_MS default 2000, range 100..60000
//	IMAGEBED_UPLOAD_MAX_ATTEMPTS    default 4 (1 initial + 3 retries)
//	IMAGEBED_UPLOAD_RETRY_DELAYS_MS default "1000,3000,8000"
//	IMAGEBED_MAX_BYTES              default 33554432 (32MiB)
//	IMAGEBED_UPLOAD_TIMEOUT_SECS    default 300, range 1..600
//	IMAGEBED_OPS_TIMEOUT_SECS       default 60, range 1..300
func ConfigFromEnv() Config {
	concurrency := envInt("IMAGEBED_UPLOAD_CONCURRENCY", DefaultConcurrency, 1, MaxConcurrency)
	defaultMin := concurrency / 2
	if defaultMin < 1 {
		defaultMin = 1
	}
	defaultMax := concurrency * 2
	if defaultMax > MaxConcurrency {
		defaultMax = MaxConcurrency
	}
	if defaultMax < concurrency {
		defaultMax = concurrency
	}
	return Config{
		Client:         NewClient(),
		Root:           DefaultLocalRoot(),
		Concurrency:    concurrency,
		Adaptive:       envInt("IMAGEBED_UPLOAD_ADAPTIVE", 1, 0, 1) != 0,
		MinConcurrency: envInt("IMAGEBED_UPLOAD_MIN_CONCURRENCY", defaultMin, 1, MaxConcurrency),
		MaxConcurrency: envInt("IMAGEBED_UPLOAD_MAX_CONCURRENCY", defaultMax, 1, MaxConcurrency),
		AdaptiveInterval: time.Duration(envInt(
			"IMAGEBED_UPLOAD_ADAPTIVE_INTERVAL_MS", int(DefaultAdaptiveInterval/time.Millisecond), 100, 60000,
		)) * time.Millisecond,
		ResourceProbe:  NewProcResourceProbe(),
		MaxAttempts:    envInt("IMAGEBED_UPLOAD_MAX_ATTEMPTS", DefaultMaxAttempts, 1, 10),
		RetryDelays:    envRetryDelays("IMAGEBED_UPLOAD_RETRY_DELAYS_MS", DefaultRetryDelays),
		MaxFileBytes:   envInt64("IMAGEBED_MAX_BYTES", DefaultMaxFileBytes, 1, 1<<30),
		DefaultTimeout: time.Duration(envInt("IMAGEBED_UPLOAD_TIMEOUT_SECS", 300, 1, 600)) * time.Second,
		MinTimeout:     MinAttemptTimeout,
		MaxTimeout:     MaxAttemptTimeout,
		OpsTimeout:     time.Duration(envInt("IMAGEBED_OPS_TIMEOUT_SECS", 60, 1, 300)) * time.Second,
	}
}

// Request is one logical file upload.  Timeout is the per-attempt HTTP
// timeout; retries share the overall budget returned by TotalBudget.
type Request struct {
	Rel         string
	BaseURL     string
	APIPath     string
	Token       string
	PublicBase  string
	Timeout     time.Duration
	Data        []byte // optional in-memory delivery copy; nil = read Rel from disk
	Filename    string // optional multipart filename override
	ContentType string // optional multipart Content-Type override
}

// Result is the outcome of Upload.  Attempts and ElapsedMs are populated on
// both success and failure.
type Result struct {
	Rel       string
	URL       string
	ID        string
	Path      string
	ThumbURL  string
	MIME      string
	Size      int64
	Width     int
	Height    int
	Attempts  int
	ElapsedMs int64
}

type inflightCall struct {
	done   chan struct{}
	result Result
	err    error
}

// Uploader adds bounded concurrency, retries, per-attempt timeouts and
// same-rel request coalescing on top of Client.
type Uploader struct {
	cfg    Config
	client *Client
	gate   *uploadGate

	mu       sync.Mutex
	inflight map[string]*inflightCall

	adaptive *uploadAdaptive

	// Live upload counters for /v1/ops/summary (see stats.go).
	statsMu sync.Mutex
	stats   uploadCounters
}

// NewUploader normalizes cfg and constructs an uploader.
func NewUploader(cfg Config) *Uploader {
	if cfg.Client == nil {
		cfg.Client = NewClient()
	}
	if cfg.Root == "" {
		cfg.Root = DefaultLocalRoot()
	}
	if cfg.Concurrency <= 0 {
		cfg.Concurrency = DefaultConcurrency
	}
	if cfg.Concurrency > MaxConcurrency {
		cfg.Concurrency = MaxConcurrency
	}
	if cfg.MaxAttempts <= 0 {
		cfg.MaxAttempts = DefaultMaxAttempts
	}
	if len(cfg.RetryDelays) == 0 {
		cfg.RetryDelays = append([]time.Duration(nil), DefaultRetryDelays...)
	} else {
		cfg.RetryDelays = append([]time.Duration(nil), cfg.RetryDelays...)
	}
	if cfg.MaxFileBytes <= 0 {
		cfg.MaxFileBytes = DefaultMaxFileBytes
	}
	if cfg.DefaultTimeout <= 0 {
		cfg.DefaultTimeout = DefaultAttemptTimeout
	}
	if cfg.MinTimeout <= 0 {
		cfg.MinTimeout = MinAttemptTimeout
	}
	if cfg.MaxTimeout <= 0 {
		cfg.MaxTimeout = MaxAttemptTimeout
	}
	if cfg.MaxTimeout < cfg.MinTimeout {
		cfg.MaxTimeout = cfg.MinTimeout
	}
	if cfg.DefaultTimeout < cfg.MinTimeout {
		cfg.DefaultTimeout = cfg.MinTimeout
	}
	if cfg.DefaultTimeout > cfg.MaxTimeout {
		cfg.DefaultTimeout = cfg.MaxTimeout
	}
	if cfg.OpsTimeout <= 0 {
		cfg.OpsTimeout = DefaultOpsTimeout
	}
	if cfg.MinConcurrency <= 0 || cfg.MinConcurrency > cfg.Concurrency {
		cfg.MinConcurrency = cfg.Concurrency / 2
		if cfg.MinConcurrency < 1 {
			cfg.MinConcurrency = 1
		}
	}
	if cfg.MaxConcurrency <= 0 || cfg.MaxConcurrency < cfg.Concurrency {
		cfg.MaxConcurrency = cfg.Concurrency * 2
		if cfg.MaxConcurrency > MaxConcurrency {
			cfg.MaxConcurrency = MaxConcurrency
		}
		if cfg.MaxConcurrency < cfg.Concurrency {
			cfg.MaxConcurrency = cfg.Concurrency
		}
	}
	if cfg.MaxConcurrency > MaxConcurrency {
		cfg.MaxConcurrency = MaxConcurrency
	}
	if cfg.MinConcurrency > cfg.MaxConcurrency {
		cfg.MinConcurrency = cfg.MaxConcurrency
	}
	if cfg.AdaptiveInterval <= 0 {
		cfg.AdaptiveInterval = DefaultAdaptiveInterval
	}
	if cfg.Adaptive && cfg.ResourceProbe == nil {
		cfg.ResourceProbe = NewProcResourceProbe()
	}
	uploader := &Uploader{
		cfg:      cfg,
		client:   cfg.Client,
		gate:     newUploadGate(cfg.Concurrency),
		inflight: make(map[string]*inflightCall),
	}
	if cfg.Adaptive {
		uploader.adaptive = newUploadAdaptive(uploader, cfg)
		uploader.adaptive.start()
	}
	return uploader
}

// Config returns a normalized copy of the uploader configuration.
func (u *Uploader) Config() Config {
	cfg := u.cfg
	cfg.RetryDelays = append([]time.Duration(nil), u.cfg.RetryDelays...)
	return cfg
}

// Close stops the adaptive scheduler when one is running.  Safe to call more
// than once; uploaders without an adaptive scheduler are a no-op.
func (u *Uploader) Close() {
	if u != nil && u.adaptive != nil {
		u.adaptive.close()
	}
}

func (u *Uploader) adaptiveFeedback() (float64, time.Time) {
	u.statsMu.Lock()
	defer u.statsMu.Unlock()
	return u.stats.latencyEwmaMs, u.stats.lastAttemptFailureAt
}

func (u *Uploader) adaptiveStats() *UploadAdaptiveStats {
	if u == nil || u.adaptive == nil {
		return nil
	}
	return u.adaptive.snapshot()
}

// ResolveTimeout applies defaults and clamps a request timeout.
func (u *Uploader) ResolveTimeout(timeout time.Duration) time.Duration {
	if timeout <= 0 {
		timeout = u.cfg.DefaultTimeout
	}
	if timeout < u.cfg.MinTimeout {
		timeout = u.cfg.MinTimeout
	}
	if timeout > u.cfg.MaxTimeout {
		timeout = u.cfg.MaxTimeout
	}
	return timeout
}

// TotalBudget is the worst-case wall time for one upload:
// MaxAttempts*timeout + retry backoff + slack.  The HTTP handler extends its
// write deadline to this value so slow retries are not cut off by the 315s
// server default that exists for SSE streams.
func (u *Uploader) TotalBudget(timeout time.Duration) time.Duration {
	attemptTimeout := u.ResolveTimeout(timeout)
	return time.Duration(u.cfg.MaxAttempts)*attemptTimeout + retryBudget(u.cfg.RetryDelays, u.cfg.MaxAttempts) + budgetSlack
}

// Health performs a single action=health request with a short deadline.
func (u *Uploader) Health(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	return u.client.Health(ctx, baseURL, apiPath, token)
}

// Usage performs a single action=stats request (no retry; Python falls back to
// the direct PHP client on failure).
func (u *Uploader) Usage(ctx context.Context, baseURL, apiPath, token string) (*UsageResult, error) {
	ctx, cancel := context.WithTimeout(ctx, u.cfg.OpsTimeout)
	defer cancel()
	return u.client.Stats(ctx, baseURL, apiPath, token)
}

// Cleanup performs a single action=cleanup request.  Cleanup may remove many
// files server-side, so it gets the same extra 30s budget Python uses.
func (u *Uploader) Cleanup(ctx context.Context, baseURL, apiPath, token string, maxMB, retentionHours int64) (*CleanupResult, error) {
	ctx, cancel := context.WithTimeout(ctx, u.cfg.OpsTimeout+CleanupExtraBudget)
	defer cancel()
	return u.client.Cleanup(ctx, baseURL, apiPath, token, maxMB, retentionHours)
}

// Delete performs a single action=delete request.
func (u *Uploader) Delete(ctx context.Context, baseURL, apiPath, token, id, path string) (*DeleteResult, error) {
	ctx, cancel := context.WithTimeout(ctx, u.cfg.OpsTimeout)
	defer cancel()
	return u.client.Delete(ctx, baseURL, apiPath, token, id, path)
}

// Upload uploads one local asset (or delivery copy) and returns the normalized
// image-bed metadata.  Concurrent calls for the same rel + endpoint are
// coalesced: waiters receive the leader's result instead of uploading twice.
func (u *Uploader) Upload(ctx context.Context, req Request) (res Result, err error) {
	started := time.Now()
	attempts := 0
	u.statsBegin()
	defer func() {
		u.statsFinish(time.Since(started), attempts, err, req.Token)
	}()
	res.Rel = strings.TrimSpace(req.Rel)
	fail := func(cause error, attempts int) (Result, error) {
		res.Attempts = attempts
		res.ElapsedMs = time.Since(started).Milliseconds()
		return res, cause
	}

	target, err := NormalizeTarget(req.BaseURL, req.APIPath, req.Token, req.PublicBase)
	if err != nil {
		return fail(err, 0)
	}
	prepared, err := u.prepare(req)
	if err != nil {
		return fail(err, 0)
	}
	res.Rel = prepared.rel

	// Coalesce concurrent uploads of one asset to one image bed endpoint.  The
	// target is part of the key so a settings change (new base_url) does not
	// hand back an old host's URL.
	key := prepared.rel + "\x00" + target.BaseURL + "\x00" + target.APIPath
	u.mu.Lock()
	if call, ok := u.inflight[key]; ok {
		u.mu.Unlock()
		u.statsCoalesce()
		select {
		case <-call.done:
			waiterResult := call.result
			waiterResult.ElapsedMs = time.Since(started).Milliseconds()
			return waiterResult, call.err
		case <-ctx.Done():
			return fail(contextError("waiting for in-flight imagebed upload", ctx.Err()), 0)
		}
	}
	call := &inflightCall{done: make(chan struct{})}
	u.inflight[key] = call
	u.mu.Unlock()

	// The leader publishes its named results to all waiters through the closed
	// channel; writes happen before close, so waiters see them without the lock.
	defer func() {
		u.mu.Lock()
		call.result = res
		call.err = err
		delete(u.inflight, key)
		close(call.done)
		u.mu.Unlock()
	}()

	attemptTimeout := u.ResolveTimeout(req.Timeout)
	runCtx, cancel := context.WithTimeout(ctx, u.TotalBudget(attemptTimeout))
	defer cancel()

	if err := u.gate.acquire(runCtx); err != nil {
		return fail(contextError("waiting for an imagebed upload slot", err), 0)
	}
	defer u.gate.release()

	input := UploadInput{
		BaseURL:    target.BaseURL,
		APIPath:    target.APIPath,
		PublicBase: target.PublicBase,
		Token:      target.Token,
		Filename:   prepared.filename,
		MIME:       prepared.mime,
		FilePath:   prepared.filePath,
		Data:       prepared.data,
	}

	// Retry only transient failures.  A full per-attempt timeout consumes the
	// attempt's slice; the overall budget still allows retrying if time remains
	// (for example a dial/TLS timeout that returned early).
	var lastErr error
	// attempts was declared before the stats defer so retries are reported
	// even when an early error returns before the loop.
	for attempts < u.cfg.MaxAttempts {
		if runCtx.Err() != nil {
			if lastErr == nil {
				lastErr = contextError("imagebed upload", runCtx.Err())
			}
			break
		}
		attempts++
		attemptCtx, attemptCancel := context.WithTimeout(runCtx, attemptTimeout)
		uploaded, uploadErr := u.client.Upload(attemptCtx, input)
		attemptCancel()
		if uploadErr == nil {
			res = Result{
				Rel:       prepared.rel,
				URL:       uploaded.URL,
				ID:        uploaded.ID,
				Path:      uploaded.Path,
				ThumbURL:  uploaded.ThumbURL,
				MIME:      uploaded.MIME,
				Size:      uploaded.Size,
				Width:     uploaded.Width,
				Height:    uploaded.Height,
				Attempts:  attempts,
				ElapsedMs: time.Since(started).Milliseconds(),
			}
			return res, nil
		}
		lastErr = uploadErr
		if attempts >= u.cfg.MaxAttempts || !isRetryable(uploadErr) {
			break
		}
		if sleepErr := sleepContext(runCtx, u.retryDelay(attempts)); sleepErr != nil {
			lastErr = contextError("imagebed upload timed out while waiting to retry", sleepErr)
			break
		}
	}
	if lastErr == nil {
		lastErr = &Error{Kind: KindTimeout, Message: "imagebed upload timed out"}
	}
	return fail(lastErr, attempts)
}

// MaxBodyBytes is the JSON request body ceiling for the upload endpoint:
// base64-encoded MaxFileBytes plus a small envelope allowance.
func (u *Uploader) MaxBodyBytes() int64 {
	return u.cfg.MaxFileBytes*4/3 + 128*1024
}

type preparedUpload struct {
	rel      string
	filename string
	mime     string
	filePath string
	data     []byte
}

// prepare validates the local path, binds the upload to an existing asset and
// resolves filename/MIME.  Even an inline delivery copy must map to a real,
// validated local image: it keeps the endpoint from becoming an arbitrary file
// uploader and fails cleanly if retention removed the asset mid-flight.
func (u *Uploader) prepare(req Request) (*preparedUpload, error) {
	rel, err := ValidateRel(req.Rel)
	if err != nil {
		return nil, err
	}
	filePath, info, err := ResolveLocalFile(u.cfg.Root, rel)
	if err != nil {
		return nil, err
	}
	prepared := &preparedUpload{rel: rel, filePath: filePath}

	filename := strings.TrimSpace(req.Filename)
	if filename != "" {
		cleaned, cleanErr := CleanFilename(filename)
		if cleanErr != nil {
			return nil, cleanErr
		}
		prepared.filename = cleaned
	} else {
		prepared.filename = path.Base(rel)
	}

	if req.Data != nil {
		if len(req.Data) == 0 {
			return nil, fmt.Errorf("%w: inline upload data is empty", ErrInvalidRequest)
		}
		if int64(len(req.Data)) > u.cfg.MaxFileBytes {
			return nil, fmt.Errorf("%w: inline data is %d bytes (limit %d)", ErrTooLarge, len(req.Data), u.cfg.MaxFileBytes)
		}
		prepared.data = req.Data
		prepared.filePath = "" // stream the delivery copy, not the local original
	} else {
		if info.Size() > u.cfg.MaxFileBytes {
			return nil, fmt.Errorf("%w: %s is %d bytes (limit %d)", ErrTooLarge, rel, info.Size(), u.cfg.MaxFileBytes)
		}
		if info.Size() == 0 {
			return nil, fmt.Errorf("%w: local image file is empty", ErrInvalidRequest)
		}
	}

	if contentType := strings.TrimSpace(req.ContentType); contentType != "" {
		if err := validateContentType(contentType); err != nil {
			return nil, err
		}
		prepared.mime = contentType
	} else {
		var sniff []byte
		if prepared.data != nil {
			sniff = prepared.data
		}
		prepared.mime = MIMEType(prepared.filename, sniff)
	}
	if err := validateContentType(prepared.mime); err != nil {
		return nil, fmt.Errorf("%w: cannot determine an image content type for %s", ErrInvalidRequest, rel)
	}
	return prepared, nil
}

func (u *Uploader) retryDelay(failedAttempts int) time.Duration {
	if len(u.cfg.RetryDelays) == 0 {
		return 0
	}
	index := failedAttempts - 1
	if index < 0 {
		index = 0
	}
	if index >= len(u.cfg.RetryDelays) {
		index = len(u.cfg.RetryDelays) - 1
	}
	return u.cfg.RetryDelays[index]
}

func retryBudget(delays []time.Duration, maxAttempts int) time.Duration {
	if len(delays) == 0 || maxAttempts <= 1 {
		return 0
	}
	var total time.Duration
	for i := 0; i < maxAttempts-1; i++ {
		index := i
		if index >= len(delays) {
			index = len(delays) - 1
		}
		total += delays[index]
	}
	return total
}

func isRetryable(err error) bool {
	var typed *Error
	if errors.As(err, &typed) {
		return typed.Retryable()
	}
	return false
}

func contextError(operation string, err error) *Error {
	if errors.Is(err, context.Canceled) {
		return &Error{Kind: KindCanceled, Message: operation + ": canceled", Err: err}
	}
	if err == nil {
		err = context.DeadlineExceeded
	}
	return &Error{Kind: KindTimeout, Message: operation + ": timed out", Err: err}
}

func sleepContext(ctx context.Context, delay time.Duration) error {
	if delay <= 0 {
		select {
		case <-ctx.Done():
			return ctx.Err()
		default:
			return nil
		}
	}
	timer := time.NewTimer(delay)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

func envInt(name string, fallback, minimum, maximum int) int {
	raw := strings.TrimSpace(os.Getenv(name))
	if raw == "" {
		return fallback
	}
	parsed, err := strconv.Atoi(raw)
	if err != nil {
		return fallback
	}
	if parsed < minimum {
		return minimum
	}
	if parsed > maximum {
		return maximum
	}
	return parsed
}

func envInt64(name string, fallback, minimum, maximum int64) int64 {
	raw := strings.TrimSpace(os.Getenv(name))
	if raw == "" {
		return fallback
	}
	parsed, err := strconv.ParseInt(raw, 10, 64)
	if err != nil {
		return fallback
	}
	if parsed < minimum {
		return minimum
	}
	if parsed > maximum {
		return maximum
	}
	return parsed
}

func envRetryDelays(name string, fallback []time.Duration) []time.Duration {
	raw := strings.TrimSpace(os.Getenv(name))
	if raw == "" {
		return append([]time.Duration(nil), fallback...)
	}
	parts := strings.Split(raw, ",")
	delays := make([]time.Duration, 0, len(parts))
	for _, part := range parts {
		millis, err := strconv.Atoi(strings.TrimSpace(part))
		if err != nil || millis < 0 {
			return append([]time.Duration(nil), fallback...)
		}
		delays = append(delays, time.Duration(millis)*time.Millisecond)
	}
	if len(delays) == 0 {
		return append([]time.Duration(nil), fallback...)
	}
	return delays
}
