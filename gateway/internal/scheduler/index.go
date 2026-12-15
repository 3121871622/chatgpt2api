// Package scheduler is the Go port of the account selection index.
//
// It answers "who is ready" with bucketed FIFO queues, smooth weighted
// round-robin across buckets and per-account lease limits. Scoring and the
// least-recently-used ordering live in separate files.
//
// Lease TTL (1.9.58): every Acquire records a lease timestamp.  Leases older
// than the configured TTL (GATEWAY_LEASE_TTL_SECS, default 900s; <=0 disables)
// are released lazily on Acquire/Release/Stats and by the gateway's periodic
// sweeper.  Expiry restores a saturated account to its bucket so a Python
// process that dies without calling /v1/lease/release cannot permanently leak
// a concurrency slot.  The TTL must stay above the longest real request:
// 4K image generations can run 5-6 minutes, so 900s leaves ample margin while
// recovering leaked slots within 15 minutes.
package scheduler

import (
	"math"
	"sort"
	"sync"
	"time"
)

const (
	// DefaultLeaseTTL is used when GATEWAY_LEASE_TTL_SECS is unset.
	DefaultLeaseTTL = 900 * time.Second
	// MinLeaseTTL and MaxLeaseTTL bound the gateway's env-configured value.
	// NewIndexWithTTL itself accepts any positive duration (tests use small
	// TTLs); the env parser in the gateway clamps to this range.
	MinLeaseTTL = 60 * time.Second
	MaxLeaseTTL = 3600 * time.Second
	// maxStatsBuckets caps Stats.ByBucket so /v1/stats cannot grow unbounded.
	maxStatsBuckets = 20
)

// Bucket groups accounts by plan and source.
type Bucket struct {
	Plan   string
	Source string
}

type queueItem struct {
	token string
	epoch uint64
}

type entry struct {
	epoch  uint64
	bucket Bucket
	ready  bool
}

type bucketState struct {
	queue  []queueItem
	head   int
	size   int
	weight int
}

// lease is one outstanding Acquire.  limit is the concurrency limit in force
// when the lease was taken and is used by TTL expiry (which has no Release
// limit argument) to decide whether a saturated account may re-enter queues.
type lease struct {
	at    time.Time
	limit int
}

// ExpiredLease describes one lease released by TTL expiry.
type ExpiredLease struct {
	Token      string
	AcquiredAt time.Time
	Age        time.Duration
}

// ExpireHook receives all leases released by one expiry pass.  It is invoked
// after the Index lock is released, so callbacks may call Index methods.
// The gateway uses it to emit the lease_expired log event.
type ExpireHook func(expired []ExpiredLease)

// BucketStats is the per-bucket diagnostics row in Stats.ByBucket.
// Inflight counts distinct leased accounts; Leases counts outstanding leases.
type BucketStats struct {
	Plan     string `json:"plan"`
	Source   string `json:"source"`
	Ready    int    `json:"ready"`
	Inflight int    `json:"inflight"`
	Leases   int    `json:"leases"`
}

// Stats is a read-only snapshot for diagnostics.  New lease fields (1.9.58)
// are additive; existing keys keep their meaning and types.
type Stats struct {
	Tracked   int `json:"tracked"`
	Ready     int `json:"ready"`
	Buckets   int `json:"buckets"`
	Inflight  int `json:"inflight"`
	Saturated int `json:"saturated"`
	Acquires  int `json:"acquires"`
	Scanned   int `json:"scanned"`

	// Lease lifecycle (1.9.58).
	Leases          int           `json:"leases"`            // total outstanding leases
	Expired         int           `json:"expired"`           // cumulative TTL-expired leases
	OldestLeaseSecs float64       `json:"oldest_lease_secs"` // age of the oldest active lease, 0 if none
	LeaseTTLSecs    float64       `json:"lease_ttl_secs"`    // effective TTL; 0 means disabled
	ByBucket        []BucketStats `json:"by_bucket"`         // top buckets by activity (max 20)
}

// Index is a fair, lease-based selection index. It is safe for concurrent use.
type Index struct {
	mu         sync.Mutex
	meta       map[string]*entry
	buckets    map[Bucket]*bucketState
	inflight   map[string]int
	saturated  map[string]struct{}
	leases     map[string][]lease
	epoch      uint64
	scanBudget int
	acquires   int
	scanned    int
	expired    int
	ttl        time.Duration
	clock      func() time.Time
	expireHook ExpireHook
}

// NewIndex creates an index with the default lease TTL (900s).
func NewIndex(scanBudget int) *Index {
	return NewIndexWithTTL(scanBudget, DefaultLeaseTTL)
}

// NewIndexWithTTL creates an index; scanBudget bounds queue entries examined
// per take.  A leaseTTL <= 0 disables expiry (leases are still tracked for
// diagnostics and FIFO Release); a positive value may be any duration — the
// gateway clamps GATEWAY_LEASE_TTL_SECS to [MinLeaseTTL, MaxLeaseTTL] before
// calling this constructor, while tests use short TTLs.
func NewIndexWithTTL(scanBudget int, leaseTTL time.Duration) *Index {
	if scanBudget < 1 {
		scanBudget = 32
	}
	if leaseTTL < 0 {
		leaseTTL = 0
	}
	return &Index{
		meta:       map[string]*entry{},
		buckets:    map[Bucket]*bucketState{},
		inflight:   map[string]int{},
		saturated:  map[string]struct{}{},
		leases:     map[string][]lease{},
		scanBudget: scanBudget,
		ttl:        leaseTTL,
		clock:      time.Now,
	}
}

// LeaseTTL returns the effective lease TTL (0 means expiry disabled).
func (ix *Index) LeaseTTL() time.Duration {
	return ix.ttl
}

// SetExpireHook installs a callback invoked after each expiry pass that
// released at least one lease.  Pass nil to clear it.  The hook runs outside
// the Index lock and must be safe to call concurrently.
func (ix *Index) SetExpireHook(hook ExpireHook) {
	ix.mu.Lock()
	ix.expireHook = hook
	ix.mu.Unlock()
}

func (ix *Index) currentTime() time.Time {
	if ix.clock != nil {
		return ix.clock()
	}
	return time.Now()
}

func (ix *Index) notifyExpired(expired []ExpiredLease) {
	if len(expired) == 0 {
		return
	}
	ix.mu.Lock()
	hook := ix.expireHook
	ix.mu.Unlock()
	if hook != nil {
		hook(expired)
	}
}

func (ix *Index) state(b Bucket) *bucketState {
	s, ok := ix.buckets[b]
	if !ok {
		s = &bucketState{}
		ix.buckets[b] = s
	}
	return s
}

// unsaturateLocked clears the saturated marker and puts a ready account back
// at the tail of its bucket queue.  Caller must hold ix.mu.
func (ix *Index) unsaturateLocked(token string) {
	delete(ix.saturated, token)
	if m := ix.meta[token]; m != nil && m.ready {
		s := ix.state(m.bucket)
		s.queue = append(s.queue, queueItem{token, m.epoch})
	}
}

// expireLocked releases every lease older than the TTL.  Caller must hold
// ix.mu.  Returns the expired leases so the caller can fire the hook after
// unlocking (and so Stats can report the cumulative count).
func (ix *Index) expireLocked(now time.Time) []ExpiredLease {
	if ix.ttl <= 0 || len(ix.leases) == 0 {
		return nil
	}
	cutoff := now.Add(-ix.ttl)
	var expired []ExpiredLease
	for token, list := range ix.leases {
		if len(list) == 0 {
			delete(ix.leases, token)
			continue
		}
		// Leases are appended in Acquire order, so the expired set is a prefix.
		count := 0
		for count < len(list) && !list[count].at.After(cutoff) {
			count++
		}
		if count == 0 {
			continue
		}
		maxLimit := 0
		for _, l := range list {
			if l.limit > maxLimit {
				maxLimit = l.limit
			}
		}
		if maxLimit < 1 {
			maxLimit = 1
		}
		for i := 0; i < count; i++ {
			age := now.Sub(list[i].at)
			if age < 0 {
				age = 0
			}
			expired = append(expired, ExpiredLease{
				Token:      token,
				AcquiredAt: list[i].at,
				Age:        age,
			})
		}
		remainingList := list[count:]
		remaining := len(remainingList)
		if remaining == 0 {
			delete(ix.leases, token)
			delete(ix.inflight, token)
		} else {
			ix.leases[token] = remainingList
			ix.inflight[token] = remaining
		}
		ix.expired += count
		if _, saturated := ix.saturated[token]; saturated && remaining < maxLimit {
			// Expiry freed at least one slot: the account may be leased again.
			ix.unsaturateLocked(token)
		}
	}
	return expired
}

// ExpireLeases releases all leases past the TTL and returns how many were
// released.  It is called by the gateway's periodic sweeper; Acquire, Release
// and Stats also expire lazily so callers never need to wait for the ticker.
func (ix *Index) ExpireLeases() int {
	ix.mu.Lock()
	expired := ix.expireLocked(ix.currentTime())
	ix.mu.Unlock()
	ix.notifyExpired(expired)
	return len(expired)
}

// Upsert inserts or re-classifies one account and reports whether state changed.
// ready=false keeps the account tracked but out of every queue.
func (ix *Index) Upsert(token string, bucket Bucket, ready bool) bool {
	if token == "" {
		return false
	}
	ix.mu.Lock()
	defer ix.mu.Unlock()
	prev := ix.meta[token]
	if prev != nil {
		if prev.bucket == bucket && prev.ready == ready {
			return false
		}
		if prev.ready {
			ix.state(prev.bucket).size--
		}
	}
	ix.epoch++
	ix.meta[token] = &entry{epoch: ix.epoch, bucket: bucket, ready: ready}
	if ready {
		s := ix.state(bucket)
		s.size++
		if _, held := ix.saturated[token]; !held {
			s.queue = append(s.queue, queueItem{token, ix.epoch})
		}
	}
	return true
}

// Remove drops an account and its lease bookkeeping.  Removing an account is
// not a TTL expiry, so it does not increment the Expired counter.
func (ix *Index) Remove(token string) bool {
	ix.mu.Lock()
	defer ix.mu.Unlock()
	prev := ix.meta[token]
	if prev == nil {
		// Defensive cleanup for partially tracked state; report no change.
		delete(ix.inflight, token)
		delete(ix.saturated, token)
		delete(ix.leases, token)
		return false
	}
	if prev.ready {
		ix.state(prev.bucket).size--
	}
	delete(ix.meta, token)
	delete(ix.inflight, token)
	delete(ix.saturated, token)
	delete(ix.leases, token)
	return true
}

// HasReady reports whether any ready account exists in the allowed buckets.
func (ix *Index) HasReady(plans, sources map[string]struct{}) bool {
	ix.mu.Lock()
	defer ix.mu.Unlock()
	return len(ix.eligible(plans, sources)) > 0
}

func allowed(set map[string]struct{}, v string) bool {
	if len(set) == 0 {
		return true
	}
	_, ok := set[v]
	return ok
}

func (ix *Index) eligible(plans, sources map[string]struct{}) []Bucket {
	out := make([]Bucket, 0, len(ix.buckets))
	for b, s := range ix.buckets {
		if s.size > 0 && allowed(plans, b.Plan) && allowed(sources, b.Source) {
			out = append(out, b)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Plan != out[j].Plan {
			return out[i].Plan < out[j].Plan
		}
		return out[i].Source < out[j].Source
	})
	return out
}

// pick runs one step of smooth weighted round-robin weighted by ready count.
func (ix *Index) pick(cands []Bucket) int {
	total, best := 0, 0
	for i, b := range cands {
		s := ix.buckets[b]
		s.weight += s.size
		total += s.size
		if s.weight > ix.buckets[cands[best]].weight {
			best = i
		}
	}
	ix.buckets[cands[best]].weight -= total
	return best
}

// Acquire leases the next ready account that is not excluded and still has
// spare capacity (limit concurrent leases per account).  Expired leases are
// released first, so a saturated account whose lease TTL elapsed becomes
// immediately leasable again.
func (ix *Index) Acquire(plans, sources map[string]struct{}, excluded map[string]struct{}, limit int) (string, bool) {
	if limit < 1 {
		limit = 1
	}
	ix.mu.Lock()
	now := ix.currentTime()
	expired := ix.expireLocked(now)
	token, ok := "", false
	cands := ix.eligible(plans, sources)
	for len(cands) > 0 {
		i := ix.pick(cands)
		if got, found := ix.take(cands[i], excluded, limit, now); found {
			ix.acquires++
			token, ok = got, true
			break
		}
		cands = append(cands[:i], cands[i+1:]...)
	}
	ix.mu.Unlock()
	ix.notifyExpired(expired)
	return token, ok
}

func (ix *Index) take(b Bucket, excluded map[string]struct{}, limit int, now time.Time) (string, bool) {
	s := ix.buckets[b]
	for n := 0; n < ix.scanBudget && s.head < len(s.queue); n++ {
		item := s.queue[s.head]
		s.head++
		ix.scanned++
		m := ix.meta[item.token]
		if m == nil || m.epoch != item.epoch || !m.ready || m.bucket != b {
			continue // stale entry: removed, re-bucketed or re-queued
		}
		if _, skip := excluded[item.token]; skip {
			s.queue = append(s.queue, item)
			continue
		}
		ix.inflight[item.token]++
		ix.leases[item.token] = append(ix.leases[item.token], lease{at: now, limit: limit})
		if ix.inflight[item.token] >= limit {
			ix.saturated[item.token] = struct{}{}
		} else {
			s.queue = append(s.queue, item)
		}
		ix.compact(s)
		return item.token, true
	}
	ix.compact(s)
	return "", false
}

// compact reclaims the consumed prefix once it dominates the slice.
func (ix *Index) compact(s *bucketState) {
	if s.head > 1024 && s.head*2 > len(s.queue) {
		s.queue = append([]queueItem(nil), s.queue[s.head:]...)
		s.head = 0
	}
}

// releaseLocked releases the oldest lease for token.  Caller must hold ix.mu.
// It keeps the historical Release(token, limit) saturation rule: a saturated
// account re-enters its queue only when the remaining lease count is below
// the limit supplied by the caller.
func (ix *Index) releaseLocked(token string, limit int) {
	if list := ix.leases[token]; len(list) > 0 {
		// FIFO: drop the oldest lease timestamp.
		remainingList := list[1:]
		remaining := len(remainingList)
		if remaining == 0 {
			delete(ix.leases, token)
			delete(ix.inflight, token)
		} else {
			ix.leases[token] = remainingList
			ix.inflight[token] = remaining
		}
		if _, held := ix.saturated[token]; held && remaining < limit {
			ix.unsaturateLocked(token)
		}
		return
	}
	// No lease record: already released, expired by TTL, or never leased.
	// Keep Release idempotent.  The inflight fallback protects against a
	// manually seeded/legacy counter that predates lease bookkeeping.
	if n := ix.inflight[token]; n > 0 {
		remaining := n - 1
		if remaining > 0 {
			ix.inflight[token] = remaining
		} else {
			delete(ix.inflight, token)
		}
		if _, held := ix.saturated[token]; held && remaining < limit {
			ix.unsaturateLocked(token)
		}
		return
	}
	if _, held := ix.saturated[token]; held {
		// Stale saturated marker without any lease: clear it so the account
		// can be leased again (matches the old Release cleanup behaviour).
		ix.unsaturateLocked(token)
	}
}

// Release returns one lease; a saturated account re-enters its queue once
// it has spare capacity again.  Releasing an unknown or already-expired lease
// is a safe no-op.
func (ix *Index) Release(token string, limit int) {
	if limit < 1 {
		limit = 1
	}
	ix.mu.Lock()
	expired := ix.expireLocked(ix.currentTime())
	ix.releaseLocked(token, limit)
	ix.mu.Unlock()
	ix.notifyExpired(expired)
}

// Stats returns a diagnostics snapshot.  It expires overdue leases first (so
// the snapshot reflects effective capacity) and reports lease lifecycle
// counters for /v1/stats.
func (ix *Index) Stats() Stats {
	ix.mu.Lock()
	now := ix.currentTime()
	expired := ix.expireLocked(now)
	st := Stats{
		Tracked:   len(ix.meta),
		Inflight:  len(ix.inflight),
		Saturated: len(ix.saturated),
		Acquires:  ix.acquires,
		Scanned:   ix.scanned,
		Expired:   ix.expired,
		ByBucket:  make([]BucketStats, 0),
	}
	if ix.ttl > 0 {
		st.LeaseTTLSecs = ix.ttl.Seconds()
	}
	for _, s := range ix.buckets {
		if s.size > 0 {
			st.Ready += s.size
			st.Buckets++
		}
	}

	type bucketLeaseCount struct {
		inflight int
		leases   int
	}
	counts := map[Bucket]*bucketLeaseCount{}
	var oldest time.Time
	for token, list := range ix.leases {
		if len(list) == 0 {
			continue
		}
		st.Leases += len(list)
		for _, l := range list {
			if oldest.IsZero() || l.at.Before(oldest) {
				oldest = l.at
			}
		}
		m := ix.meta[token]
		if m == nil {
			continue
		}
		c := counts[m.bucket]
		if c == nil {
			c = &bucketLeaseCount{}
			counts[m.bucket] = c
		}
		c.inflight++
		c.leases += len(list)
	}
	if !oldest.IsZero() {
		age := now.Sub(oldest).Seconds()
		if age < 0 {
			age = 0
		}
		// Milliseconds are enough for dashboards and keep JSON concise.
		st.OldestLeaseSecs = math.Round(age*1000) / 1000
	}

	seen := map[Bucket]struct{}{}
	buckets := make([]Bucket, 0, len(ix.buckets)+len(counts))
	for b, s := range ix.buckets {
		if s.size > 0 || counts[b] != nil {
			buckets = append(buckets, b)
			seen[b] = struct{}{}
		}
	}
	for b := range counts {
		if _, ok := seen[b]; !ok {
			buckets = append(buckets, b)
		}
	}
	for _, b := range buckets {
		row := BucketStats{Plan: b.Plan, Source: b.Source}
		if s := ix.buckets[b]; s != nil {
			row.Ready = s.size
		}
		if c := counts[b]; c != nil {
			row.Inflight = c.inflight
			row.Leases = c.leases
		}
		st.ByBucket = append(st.ByBucket, row)
	}
	sort.Slice(st.ByBucket, func(i, j int) bool {
		a, b := st.ByBucket[i], st.ByBucket[j]
		if a.Leases != b.Leases {
			return a.Leases > b.Leases
		}
		if a.Inflight != b.Inflight {
			return a.Inflight > b.Inflight
		}
		if a.Ready != b.Ready {
			return a.Ready > b.Ready
		}
		if a.Plan != b.Plan {
			return a.Plan < b.Plan
		}
		return a.Source < b.Source
	})
	if len(st.ByBucket) > maxStatsBuckets {
		st.ByBucket = st.ByBucket[:maxStatsBuckets]
	}
	ix.mu.Unlock()
	ix.notifyExpired(expired)
	return st
}
