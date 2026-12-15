package imagebed

import (
	"math"
	"time"
)

// UploadStats is the live upload-activity snapshot exposed as
// /v1/ops/summary's "imagebed.uploads" block.  Counters are process-lifetime
// and deliberately cheap: one mutex around integer updates, no per-request
// history, so they stay useful at peak without adding retention overhead.
//
// Semantics:
//   - Started counts every Upload call (including coalesced waiters and
//     validation failures); Completed counts the same calls once they return.
//   - Inflight is Started-Completed at snapshot time.
//   - Retries counts retry attempts actually scheduled for leader uploads.
//   - Coalesced counts waiters that joined an in-flight upload of the same
//     asset/endpoint instead of starting a second transfer.
//   - AvgMs/LastMs are wall-clock durations of the logical Upload call.
type UploadStats struct {
	Started   int64   `json:"started"`
	Completed int64   `json:"completed"`
	Succeeded int64   `json:"succeeded"`
	Failed    int64   `json:"failed"`
	Retries   int64   `json:"retries"`
	Coalesced int64   `json:"coalesced"`
	Inflight  int64   `json:"inflight"`
	AvgMs     float64 `json:"avg_ms"`
	LastMs    int64   `json:"last_ms"`
	TotalMs   int64   `json:"total_ms"`
	LastAt    *string `json:"last_at"`
	LastError string  `json:"last_error"`
}

type uploadCounters struct {
	started   int64
	completed int64
	succeeded int64
	failed    int64
	retries   int64
	coalesced int64
	totalMs   int64
	lastMs    int64
	lastAt    time.Time
	lastError string
}

func (u *Uploader) statsBegin() {
	u.statsMu.Lock()
	u.stats.started++
	u.statsMu.Unlock()
}

func (u *Uploader) statsCoalesce() {
	u.statsMu.Lock()
	u.stats.coalesced++
	u.statsMu.Unlock()
}

// statsFinish records the outcome of one logical Upload call.  attempts is the
// number of upstream HTTP attempts made by the leader; waiters and validation
// failures pass 0.  secret (the request's image-bed token) is redacted from the
// stored error text so it never leaks into the ops summary.
func (u *Uploader) statsFinish(elapsed time.Duration, attempts int, err error, secret string) {
	elapsedMs := elapsed.Milliseconds()
	if elapsedMs < 0 {
		elapsedMs = 0
	}
	now := time.Now().UTC()
	u.statsMu.Lock()
	u.stats.completed++
	if err == nil {
		u.stats.succeeded++
	} else {
		u.stats.failed++
		u.stats.lastError = SanitizeError(err.Error(), secret)
	}
	if attempts > 1 {
		u.stats.retries += int64(attempts - 1)
	}
	u.stats.totalMs += elapsedMs
	u.stats.lastMs = elapsedMs
	u.stats.lastAt = now
	u.statsMu.Unlock()
}

// Stats returns a copy of the live upload counters.
func (u *Uploader) Stats() UploadStats {
	if u == nil {
		return UploadStats{}
	}
	u.statsMu.Lock()
	c := u.stats
	u.statsMu.Unlock()
	out := UploadStats{
		Started:   c.started,
		Completed: c.completed,
		Succeeded: c.succeeded,
		Failed:    c.failed,
		Retries:   c.retries,
		Coalesced: c.coalesced,
		Inflight:  c.started - c.completed,
		LastMs:    c.lastMs,
		TotalMs:   c.totalMs,
		LastError: c.lastError,
	}
	if out.Inflight < 0 {
		out.Inflight = 0
	}
	if c.completed > 0 {
		avg := float64(c.totalMs) / float64(c.completed)
		out.AvgMs = math.Round(avg*10) / 10
	}
	if !c.lastAt.IsZero() {
		at := c.lastAt.Format(time.RFC3339)
		out.LastAt = &at
	}
	return out
}
