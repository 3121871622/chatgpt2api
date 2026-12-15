package scheduler

import (
	"fmt"
	"sync"
	"testing"
	"time"
)

func newLeaseTestIndex(ttl time.Duration, start time.Time) (*Index, func(time.Duration)) {
	ix := NewIndexWithTTL(32, ttl)
	now := start
	ix.clock = func() time.Time { return now }
	return ix, func(delta time.Duration) { now = now.Add(delta) }
}

func leaseTestStart() time.Time {
	return time.Date(2026, 12, 16, 0, 0, 0, 0, time.UTC)
}

func TestLeaseTTLDefaultsAndConstructor(t *testing.T) {
	ix := NewIndex(32)
	if got := ix.LeaseTTL(); got != DefaultLeaseTTL {
		t.Fatalf("default lease ttl: got %s", got)
	}
	st := ix.Stats()
	if st.Leases != 0 || st.Expired != 0 || st.OldestLeaseSecs != 0 {
		t.Fatalf("empty lease stats: %+v", st)
	}
	if st.LeaseTTLSecs != 900 {
		t.Fatalf("default lease ttl stats: %v", st.LeaseTTLSecs)
	}
	if st.ByBucket == nil || len(st.ByBucket) != 0 {
		t.Fatalf("by_bucket must be an empty slice, got %#v", st.ByBucket)
	}
	if got := NewIndexWithTTL(32, 0).LeaseTTL(); got != 0 {
		t.Fatalf("ttl 0 should disable expiry, got %s", got)
	}
	if got := NewIndexWithTTL(32, -time.Second).LeaseTTL(); got != 0 {
		t.Fatalf("negative ttl should disable expiry, got %s", got)
	}
	if got := NewIndexWithTTL(32, 50*time.Millisecond).LeaseTTL(); got != 50*time.Millisecond {
		t.Fatalf("custom ttl: got %s", got)
	}
}

func TestLeaseTTLExpiresSaturatedAccount(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)

	tok, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok || tok != "tok-a" {
		t.Fatalf("first acquire: got %q ok=%v", tok, ok)
	}
	if _, ok := ix.Acquire(nil, nil, nil, 1); ok {
		t.Fatal("saturated account must not be leased again before TTL")
	}

	advance(9 * time.Second)
	st := ix.Stats()
	if st.Leases != 1 || st.Inflight != 1 || st.Saturated != 1 || st.Expired != 0 {
		t.Fatalf("lease should still be active at 9s: %+v", st)
	}
	if st.OldestLeaseSecs != 9.0 {
		t.Fatalf("oldest lease age: got %v want 9", st.OldestLeaseSecs)
	}
	if len(st.ByBucket) != 1 || st.ByBucket[0] != (BucketStats{Plan: "free", Source: "web", Ready: 1, Inflight: 1, Leases: 1}) {
		t.Fatalf("by_bucket before expiry: %+v", st.ByBucket)
	}
	if _, ok := ix.Acquire(nil, nil, nil, 1); ok {
		t.Fatal("unexpired lease must still protect the account")
	}

	advance(2 * time.Second) // age 11s >= 10s TTL
	st = ix.Stats()
	if st.Leases != 0 || st.Inflight != 0 || st.Saturated != 0 || st.Expired != 1 {
		t.Fatalf("expired lease should restore capacity: %+v", st)
	}
	if st.OldestLeaseSecs != 0 {
		t.Fatalf("oldest lease age after expiry: %v", st.OldestLeaseSecs)
	}
	if len(st.ByBucket) != 1 || st.ByBucket[0] != (BucketStats{Plan: "free", Source: "web", Ready: 1}) {
		t.Fatalf("by_bucket after expiry: %+v", st.ByBucket)
	}

	tok, ok = ix.Acquire(nil, nil, nil, 1)
	if !ok || tok != "tok-a" {
		t.Fatalf("expired account should be leasable again, got %q ok=%v", tok, ok)
	}
	st = ix.Stats()
	if st.Leases != 1 || st.Inflight != 1 || st.Saturated != 1 || st.Expired != 1 {
		t.Fatalf("re-leased stats: %+v", st)
	}
}

func TestLeaseTTLExpiresOnlyOverdueLeases(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	ix.Upsert("tok-b", free, true)

	first, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok {
		t.Fatal("first acquire failed")
	}
	advance(5 * time.Second)
	second, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok {
		t.Fatal("second acquire failed")
	}
	if first == second {
		t.Fatalf("expected two distinct accounts, got %q twice", first)
	}

	advance(6 * time.Second) // t=11s: first age 11s, second age 6s
	st := ix.Stats()
	if st.Leases != 1 || st.Inflight != 1 || st.Saturated != 1 || st.Expired != 1 {
		t.Fatalf("only the overdue lease should expire: %+v", st)
	}
	got, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok || got != first {
		t.Fatalf("only the expired account should be leasable, got %q ok=%v", got, ok)
	}
	if got == second {
		t.Fatal("the still-active account must not be leased")
	}

	advance(5 * time.Second) // t=16s: second age 11s; first's new lease is 5s old
	st = ix.Stats()
	if st.Expired != 2 || st.Leases != 1 || st.Inflight != 1 {
		t.Fatalf("second lease should expire on schedule: %+v", st)
	}
}

func TestLeaseTTLDisabled(t *testing.T) {
	ix, advance := newLeaseTestIndex(0, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	tok, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok {
		t.Fatal("acquire failed")
	}
	advance(24 * time.Hour)
	st := ix.Stats()
	if st.Leases != 1 || st.Inflight != 1 || st.Saturated != 1 || st.Expired != 0 {
		t.Fatalf("disabled TTL must not expire leases: %+v", st)
	}
	if st.OldestLeaseSecs != 86400.0 {
		t.Fatalf("oldest lease age with disabled TTL: %v", st.OldestLeaseSecs)
	}
	if st.LeaseTTLSecs != 0 {
		t.Fatalf("lease_ttl_secs should be 0 when disabled: %v", st.LeaseTTLSecs)
	}
	if _, ok := ix.Acquire(nil, nil, nil, 1); ok {
		t.Fatal("lease must remain protected when TTL is disabled")
	}
	if n := ix.ExpireLeases(); n != 0 {
		t.Fatalf("ExpireLeases with TTL disabled: got %d", n)
	}
	ix.Release(tok, 1)
	if got, ok := ix.Acquire(nil, nil, nil, 1); !ok || got != tok {
		t.Fatalf("release should still work with TTL disabled, got %q ok=%v", got, ok)
	}
}

func TestLeaseTTLBoundary(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 1); !ok {
		t.Fatal("acquire failed")
	}
	advance(10*time.Second - time.Millisecond)
	if st := ix.Stats(); st.Leases != 1 || st.Expired != 0 {
		t.Fatalf("lease must survive until the TTL boundary: %+v", st)
	}
	advance(time.Millisecond) // exactly at acquiredAt + TTL
	if st := ix.Stats(); st.Leases != 0 || st.Expired != 1 {
		t.Fatalf("lease at exactly TTL must expire: %+v", st)
	}
}

func TestReleaseAfterExpiryIsIdempotent(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	tok, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok {
		t.Fatal("acquire failed")
	}
	advance(15 * time.Second)

	ix.Release(tok, 1) // triggers lazy expiry, then finds no lease
	ix.Release(tok, 1) // duplicate release
	ix.Release("missing-token", 1)

	st := ix.Stats()
	if st.Expired != 1 || st.Leases != 0 || st.Inflight != 0 || st.Saturated != 0 {
		t.Fatalf("release after expiry must stay idempotent: %+v", st)
	}
	got, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok || got != tok {
		t.Fatalf("account should be available after expiry, got %q ok=%v", got, ok)
	}
}

func TestReleasePopsOldestLeaseFIFO(t *testing.T) {
	ix, advance := newLeaseTestIndex(time.Hour, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 2); !ok {
		t.Fatal("first acquire failed")
	}
	advance(10 * time.Second)
	if _, ok := ix.Acquire(nil, nil, nil, 2); !ok {
		t.Fatal("second acquire failed")
	}
	advance(10 * time.Second) // leases at t=0 and t=10s; now t=20s
	st := ix.Stats()
	if st.Leases != 2 || st.Inflight != 1 || st.Saturated != 1 || st.OldestLeaseSecs != 20.0 {
		t.Fatalf("two-lease stats: %+v", st)
	}

	ix.Release("tok-a", 2) // must release the t=0 lease, keeping the t=10s one
	st = ix.Stats()
	if st.Leases != 1 || st.Inflight != 1 || st.Saturated != 0 {
		t.Fatalf("after releasing oldest: %+v", st)
	}
	if st.OldestLeaseSecs != 10.0 {
		t.Fatalf("Release must drop the oldest lease (age 20s), leaving age 10s; got %v", st.OldestLeaseSecs)
	}
}

func TestRemoveClearsLeaseBookkeeping(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 1); !ok {
		t.Fatal("acquire failed")
	}
	if !ix.Remove("tok-a") {
		t.Fatal("remove should report a change")
	}
	st := ix.Stats()
	if st.Tracked != 0 || st.Ready != 0 || st.Buckets != 0 || st.Inflight != 0 ||
		st.Saturated != 0 || st.Leases != 0 || st.Expired != 0 || st.OldestLeaseSecs != 0 {
		t.Fatalf("remove must clear every lease counter: %+v", st)
	}
	advance(20 * time.Second)
	if n := ix.ExpireLeases(); n != 0 {
		t.Fatalf("removed account must not produce expiry events: %d", n)
	}
	if _, ok := ix.Acquire(nil, nil, nil, 1); ok {
		t.Fatal("removed account must not be leased")
	}
}

func TestAcquireLazilyExpiresLease(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	tok, _ := ix.Acquire(nil, nil, nil, 1)
	advance(11 * time.Second)

	got, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok || got != tok {
		t.Fatalf("Acquire must expire overdue leases before selecting, got %q ok=%v", got, ok)
	}
	st := ix.Stats()
	if st.Expired != 1 || st.Leases != 1 || st.Inflight != 1 || st.Saturated != 1 {
		t.Fatalf("stats after lazy expiry + reacquire: %+v", st)
	}
}

func TestExpireLeasesHookAndCounter(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	ix.Upsert("tok-b", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 1); !ok {
		t.Fatal("first acquire failed")
	}
	if _, ok := ix.Acquire(nil, nil, nil, 1); !ok {
		t.Fatal("second acquire failed")
	}

	var batches [][]ExpiredLease
	ix.SetExpireHook(func(expired []ExpiredLease) {
		batches = append(batches, expired)
	})
	advance(11 * time.Second)
	if n := ix.ExpireLeases(); n != 2 {
		t.Fatalf("ExpireLeases: want 2, got %d", n)
	}
	if len(batches) != 1 || len(batches[0]) != 2 {
		t.Fatalf("expire hook batches: %+v", batches)
	}
	seen := map[string]bool{}
	for _, event := range batches[0] {
		seen[event.Token] = true
		if event.Age != 11*time.Second {
			t.Fatalf("expired age: got %s want 11s", event.Age)
		}
		if event.AcquiredAt.IsZero() {
			t.Fatal("expired event missing acquiredAt")
		}
	}
	if !seen["tok-a"] || !seen["tok-b"] {
		t.Fatalf("expire hook tokens: %v", seen)
	}
	st := ix.Stats()
	if st.Expired != 2 || st.Leases != 0 || st.Inflight != 0 || st.Saturated != 0 {
		t.Fatalf("stats after batch expiry: %+v", st)
	}
	if n := ix.ExpireLeases(); n != 0 || len(batches) != 1 {
		t.Fatalf("second sweep must be a no-op: n=%d batches=%d", n, len(batches))
	}
}

func TestExpireHookRunsOutsideLock(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 1); !ok {
		t.Fatal("acquire failed")
	}
	hookDone := make(chan struct{})
	ix.SetExpireHook(func(events []ExpiredLease) {
		// Stats takes ix.mu; this would deadlock if the hook ran under lock.
		_ = ix.Stats()
		close(hookDone)
	})
	advance(11 * time.Second)
	if n := ix.ExpireLeases(); n != 1 {
		t.Fatalf("ExpireLeases: got %d want 1", n)
	}
	select {
	case <-hookDone:
	case <-time.After(time.Second):
		t.Fatal("expire hook did not run outside the index lock")
	}
}

func TestExpiryRequeuesOnlyReadyAccounts(t *testing.T) {
	ix, advance := newLeaseTestIndex(10*time.Second, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 1); !ok {
		t.Fatal("acquire failed")
	}
	// Account becomes temporarily not-ready while its lease is outstanding.
	ix.Upsert("tok-a", free, false)
	advance(11 * time.Second)
	st := ix.Stats()
	if st.Expired != 1 || st.Leases != 0 || st.Inflight != 0 || st.Saturated != 0 || st.Ready != 0 {
		t.Fatalf("expired not-ready account stats: %+v", st)
	}
	if _, ok := ix.Acquire(nil, nil, nil, 1); ok {
		t.Fatal("not-ready account must not be requeued by expiry")
	}
	ix.Upsert("tok-a", free, true)
	if got, ok := ix.Acquire(nil, nil, nil, 1); !ok || got != "tok-a" {
		t.Fatalf("account should be leasable after becoming ready again, got %q ok=%v", got, ok)
	}
}

func TestStatsLeaseFieldsAndByBucket(t *testing.T) {
	ix, advance := newLeaseTestIndex(900*time.Second, leaseTestStart())
	plus := Bucket{Plan: "plus", Source: "web"}
	ix.Upsert("tok-free", free, true)
	ix.Upsert("tok-plus", plus, true)

	if tok, ok := ix.Acquire(map[string]struct{}{"free": {}}, nil, nil, 2); !ok || tok != "tok-free" {
		t.Fatalf("free acquire: got %q ok=%v", tok, ok)
	}
	advance(5 * time.Second)
	// Same account again with limit 2: it was not saturated after the first
	// lease, so it stayed in its bucket queue and is picked again.
	if tok, ok := ix.Acquire(map[string]struct{}{"free": {}}, nil, nil, 2); !ok || tok != "tok-free" {
		t.Fatalf("second free acquire: got %q ok=%v", tok, ok)
	}

	st := ix.Stats()
	if st.Tracked != 2 || st.Ready != 2 || st.Buckets != 2 {
		t.Fatalf("existing stats fields: %+v", st)
	}
	if st.Inflight != 1 || st.Saturated != 1 || st.Leases != 2 || st.Expired != 0 {
		t.Fatalf("lease stats fields: %+v", st)
	}
	if st.OldestLeaseSecs != 5.0 || st.LeaseTTLSecs != 900.0 {
		t.Fatalf("lease age/ttl: %+v", st)
	}
	if st.Acquires != 2 {
		t.Fatalf("acquires: got %d", st.Acquires)
	}
	wantFree := BucketStats{Plan: "free", Source: "web", Ready: 1, Inflight: 1, Leases: 2}
	wantPlus := BucketStats{Plan: "plus", Source: "web", Ready: 1}
	if len(st.ByBucket) != 2 || st.ByBucket[0] != wantFree || st.ByBucket[1] != wantPlus {
		t.Fatalf("by_bucket: got %+v want [%+v %+v]", st.ByBucket, wantFree, wantPlus)
	}

	// Leasing the plus account updates its bucket row and the top-level totals.
	if tok, ok := ix.Acquire(map[string]struct{}{"plus": {}}, nil, nil, 1); !ok || tok != "tok-plus" {
		t.Fatalf("plus acquire: got %q ok=%v", tok, ok)
	}
	st = ix.Stats()
	if st.Inflight != 2 || st.Saturated != 2 || st.Leases != 3 || st.OldestLeaseSecs != 5.0 {
		t.Fatalf("stats after plus lease: %+v", st)
	}
	wantPlus = BucketStats{Plan: "plus", Source: "web", Ready: 1, Inflight: 1, Leases: 1}
	if len(st.ByBucket) != 2 || st.ByBucket[0] != wantFree || st.ByBucket[1] != wantPlus {
		t.Fatalf("by_bucket after plus lease: %+v", st.ByBucket)
	}
}

func TestStatsByBucketCap(t *testing.T) {
	ix := NewIndex(32)
	total := maxStatsBuckets + 5
	for i := 0; i < total; i++ {
		ix.Upsert(
			fmt.Sprintf("tok-%02d", i),
			Bucket{Plan: fmt.Sprintf("plan-%02d", i), Source: "web"},
			true,
		)
	}
	st := ix.Stats()
	if st.Buckets != total {
		t.Fatalf("buckets: got %d want %d", st.Buckets, total)
	}
	if len(st.ByBucket) != maxStatsBuckets {
		t.Fatalf("by_bucket cap: got %d want %d", len(st.ByBucket), maxStatsBuckets)
	}
	if st.ByBucket[0].Plan != "plan-00" || st.ByBucket[len(st.ByBucket)-1].Plan != "plan-19" {
		t.Fatalf("by_bucket ordering/cap: first=%+v last=%+v", st.ByBucket[0], st.ByBucket[len(st.ByBucket)-1])
	}
}

func TestMaxConcurrencySemanticsWithTTL(t *testing.T) {
	ix, _ := newLeaseTestIndex(time.Hour, leaseTestStart())
	ix.Upsert("tok-a", free, true)
	if _, ok := ix.Acquire(nil, nil, nil, 2); !ok {
		t.Fatal("first lease failed")
	}
	if _, ok := ix.Acquire(nil, nil, nil, 2); !ok {
		t.Fatal("second lease (limit 2) failed")
	}
	if _, ok := ix.Acquire(nil, nil, nil, 2); ok {
		t.Fatal("third lease must fail at limit 2")
	}
	ix.Release("tok-a", 2)
	if tok, ok := ix.Acquire(nil, nil, nil, 2); !ok || tok != "tok-a" {
		t.Fatalf("released capacity should be leasable, got %q ok=%v", tok, ok)
	}
	if _, ok := ix.Acquire(nil, nil, nil, 2); ok {
		t.Fatal("capacity must saturate again at limit 2")
	}
	st := ix.Stats()
	if st.Leases != 2 || st.Inflight != 1 || st.Saturated != 1 {
		t.Fatalf("limit-2 stats: %+v", st)
	}
}

// TestConcurrentLeaseLifecycle exercises Acquire/Release/Stats/ExpireLeases/
// Upsert concurrently with a short real TTL; pair it with `go test -race`.
// The final invariants must hold: Inflight counts distinct leased accounts,
// Leases counts every outstanding lease, and Saturated accounts are a subset.
func TestConcurrentLeaseLifecycle(t *testing.T) {
	ix := NewIndexWithTTL(32, 5*time.Millisecond)
	for i := 0; i < 4; i++ {
		ix.Upsert(fmt.Sprintf("tok-%d", i), free, true)
	}
	var wg sync.WaitGroup
	for worker := 0; worker < 8; worker++ {
		wg.Add(1)
		go func(worker int) {
			defer wg.Done()
			for i := 0; i < 100; i++ {
				if tok, ok := ix.Acquire(nil, nil, nil, 2); ok {
					if (i+worker)%3 == 0 {
						ix.Release(tok, 2)
					}
				}
				if i%5 == 0 {
					_ = ix.Stats()
				}
				if i%7 == 0 {
					ix.ExpireLeases()
				}
				if i%11 == 0 {
					ix.Upsert(fmt.Sprintf("tok-%d", (i+worker)%4), free, true)
				}
			}
		}(worker)
	}
	wg.Wait()
	st := ix.Stats()
	if st.Inflight < 0 || st.Leases < 0 || st.Saturated < 0 {
		t.Fatalf("negative counters: %+v", st)
	}
	if st.Inflight > st.Leases {
		t.Fatalf("inflight accounts (%d) cannot exceed outstanding leases (%d)", st.Inflight, st.Leases)
	}
	if st.Saturated > st.Inflight {
		t.Fatalf("saturated accounts (%d) cannot exceed inflight accounts (%d)", st.Saturated, st.Inflight)
	}
	if st.OldestLeaseSecs < 0 {
		t.Fatalf("negative oldest lease age: %v", st.OldestLeaseSecs)
	}
}
