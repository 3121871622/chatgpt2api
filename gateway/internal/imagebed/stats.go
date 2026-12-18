package imagebed

import (
	"math"
	"sort"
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
//   - P50Ms/P95Ms/MaxMs summarise the last uploadDurationSampleCapacity
//     completed uploads (nearest-rank percentiles); Samples is that window's
//     size.  Unlike AvgMs they expose the slow tail that a 17s average hides.
//   - Slow60s/Slow120s are process-lifetime counts of completed uploads at or
//     above 60s / 120s.
type UploadStats struct {
	Started   int64                `json:"started"`
	Completed int64                `json:"completed"`
	Succeeded int64                `json:"succeeded"`
	Failed    int64                `json:"failed"`
	Retries   int64                `json:"retries"`
	Coalesced int64                `json:"coalesced"`
	Inflight  int64                `json:"inflight"`
	AvgMs     float64              `json:"avg_ms"`
	LastMs    int64                `json:"last_ms"`
	TotalMs   int64                `json:"total_ms"`
	P50Ms     float64              `json:"p50_ms"`
	P95Ms     float64              `json:"p95_ms"`
	MaxMs     int64                `json:"max_ms"`
	Samples   int64                `json:"samples"`
	Slow60s   int64                `json:"slow_60s"`
	Slow120s  int64                `json:"slow_120s"`
	LastAt    *string              `json:"last_at"`
	LastError string               `json:"last_error"`
	Adaptive  *UploadAdaptiveStats `json:"adaptive,omitempty"`
}

const uploadDurationSampleCapacity = 512

type uploadCounters struct {
	started     int64
	completed   int64
	succeeded   int64
	failed      int64
	retries     int64
	coalesced   int64
	totalMs     int64
	lastMs      int64
	samples     [uploadDurationSampleCapacity]int64
	sampleNext  int
	sampleCount int
	slow60s     int64
	slow120s    int64
	lastAt      time.Time
	lastError   string
	// adaptiveFeedback fields: EWMA of completed logical upload latency and
	// the last failed attempt.  Kept under statsMu like all live counters.
	latencyEwmaMs        float64
	lastAttemptFailureAt time.Time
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
	u.stats.samples[u.stats.sampleNext] = elapsedMs
	u.stats.sampleNext = (u.stats.sampleNext + 1) % uploadDurationSampleCapacity
	if u.stats.sampleCount < uploadDurationSampleCapacity {
		u.stats.sampleCount++
	}
	if elapsedMs >= 60_000 {
		u.stats.slow60s++
	}
	if elapsedMs >= 120_000 {
		u.stats.slow120s++
	}
	if attempts > 0 {
		if u.stats.latencyEwmaMs <= 0 {
			u.stats.latencyEwmaMs = float64(elapsedMs)
		} else {
			u.stats.latencyEwmaMs = u.stats.latencyEwmaMs*0.8 + float64(elapsedMs)*0.2
		}
		if err != nil {
			u.stats.lastAttemptFailureAt = now
		}
	}
	u.stats.lastAt = now
	u.statsMu.Unlock()
}

// percentileMs returns the nearest-rank percentile of the buffered durations.
// sorted must be ascending and non-empty; p is in (0, 1].
func percentileMs(sorted []int64, p float64) float64 {
	if len(sorted) == 0 {
		return 0
	}
	rank := int(math.Ceil(p * float64(len(sorted))))
	if rank < 1 {
		rank = 1
	}
	if rank > len(sorted) {
		rank = len(sorted)
	}
	return float64(sorted[rank-1])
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
		Samples:   int64(c.sampleCount),
		Slow60s:   c.slow60s,
		Slow120s:  c.slow120s,
		LastError: c.lastError,
	}
	if c.sampleCount > 0 {
		window := make([]int64, c.sampleCount)
		if c.sampleCount < uploadDurationSampleCapacity {
			copy(window, c.samples[:c.sampleCount])
		} else {
			copy(window, c.samples[:])
		}
		sort.Slice(window, func(i, j int) bool { return window[i] < window[j] })
		out.P50Ms = percentileMs(window, 0.50)
		out.P95Ms = percentileMs(window, 0.95)
		out.MaxMs = window[len(window)-1]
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
	out.Adaptive = u.adaptiveStats()
	return out
}
