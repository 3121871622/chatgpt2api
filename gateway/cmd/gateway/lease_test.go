package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/scheduler"
)

func TestLeaseTTLFromEnv(t *testing.T) {
	cases := []struct {
		raw     string
		want    time.Duration
		wantLog bool
	}{
		{raw: "", want: scheduler.DefaultLeaseTTL},
		{raw: "900", want: 900 * time.Second},
		{raw: "60", want: 60 * time.Second},
		{raw: "30", want: 60 * time.Second}, // below MinLeaseTTL -> clamped
		{raw: "3600", want: 3600 * time.Second},
		{raw: "9999", want: 3600 * time.Second}, // above MaxLeaseTTL -> clamped
		{raw: "0", want: 0},
		{raw: "-5", want: 0},
		{raw: " 120 ", want: 120 * time.Second},
		{raw: "abc", want: scheduler.DefaultLeaseTTL, wantLog: true},
	}
	for _, tc := range cases {
		t.Run(fmt.Sprintf("%q", tc.raw), func(t *testing.T) {
			t.Setenv("GATEWAY_LEASE_TTL_SECS", tc.raw)
			var logs []string
			got := leaseTTLFromEnv(func(format string, args ...any) {
				logs = append(logs, fmt.Sprintf(format, args...))
			})
			if got != tc.want {
				t.Fatalf("GATEWAY_LEASE_TTL_SECS=%q: got %s want %s", tc.raw, got, tc.want)
			}
			if tc.wantLog {
				if len(logs) == 0 || !strings.Contains(logs[0], "invalid GATEWAY_LEASE_TTL_SECS") {
					t.Fatalf("invalid value should log a warning, got %v", logs)
				}
			} else if len(logs) != 0 {
				t.Fatalf("unexpected log for %q: %v", tc.raw, logs)
			}
		})
	}
}

func TestLogLeaseExpiredMasksTokens(t *testing.T) {
	if got := leaseTokenPrefix("short"); got != "short" {
		t.Fatalf("short token prefix: %q", got)
	}
	if got := leaseTokenPrefix("abcdefghijk12345"); got != "abcdefgh…" {
		t.Fatalf("long token prefix: %q", got)
	}

	start := time.Date(2026, 12, 16, 0, 0, 0, 0, time.UTC)
	var lines []string
	logLeaseExpired([]scheduler.ExpiredLease{
		{Token: "abcdefghijk12345", AcquiredAt: start, Age: 5 * time.Second},
		{Token: "tok-2", AcquiredAt: start, Age: 900 * time.Second},
	}, func(format string, args ...any) {
		lines = append(lines, fmt.Sprintf(format, args...))
	})
	if len(lines) != 1 {
		t.Fatalf("want one lease_expired line, got %v", lines)
	}
	line := lines[0]
	for _, want := range []string{"lease_expired", "count=2", "abcdefgh…", "tok-2", "oldest_age=900.0s"} {
		if !strings.Contains(line, want) {
			t.Fatalf("log line %q missing %q", line, want)
		}
	}
	if strings.Contains(line, "abcdefghijk12345") {
		t.Fatalf("log line leaks the full access token: %q", line)
	}
}

func TestRunLeaseSweeperExpiresLeases(t *testing.T) {
	ix := scheduler.NewIndexWithTTL(32, 20*time.Millisecond)
	expiredCh := make(chan int, 8)
	ix.SetExpireHook(func(expired []scheduler.ExpiredLease) {
		expiredCh <- len(expired)
	})
	if !ix.Upsert("sweep-token-1234567890", scheduler.Bucket{Plan: "free", Source: "web"}, true) {
		t.Fatal("upsert failed")
	}
	tok, ok := ix.Acquire(nil, nil, nil, 1)
	if !ok || tok != "sweep-token-1234567890" {
		t.Fatalf("acquire: got %q ok=%v", tok, ok)
	}

	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		runLeaseSweeper(ctx, ix, 10*time.Millisecond)
		close(done)
	}()
	defer cancel()

	select {
	case count := <-expiredCh:
		if count != 1 {
			t.Fatalf("sweeper expiry count: got %d want 1", count)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("sweeper did not expire the overdue lease")
	}
	cancel()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("lease sweeper did not exit after context cancellation")
	}
	if got, ok := ix.Acquire(nil, nil, nil, 1); !ok || got != tok {
		t.Fatalf("lease should be reacquirable after sweeper expiry, got %q ok=%v", got, ok)
	}
}

func TestStatsExposesLeaseFieldsOverHTTP(t *testing.T) {
	ix := newLeaseIndex(5*time.Second, nil)
	h := newMux(&server{ix: ix, token: testToken})

	if rec := call(h, "POST", "/v1/accounts/upsert", testToken,
		`{"token":"acct-1","plan":"Free","source":"Web","ready":true}`); rec.Code != http.StatusOK {
		t.Fatalf("upsert: got %d body=%s", rec.Code, rec.Body.String())
	}
	rec := call(h, "POST", "/v1/lease/acquire", testToken, `{"limit":1}`)
	var leased struct {
		OK    bool   `json:"ok"`
		Token string `json:"token"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &leased); err != nil || !leased.OK || leased.Token != "acct-1" {
		t.Fatalf("acquire: got %+v err=%v body=%s", leased, err, rec.Body.String())
	}

	var payload struct {
		Index scheduler.Stats `json:"index"`
		DB    map[string]any  `json:"db"`
	}
	rec = call(h, "GET", "/v1/stats", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("stats: got %d body=%s", rec.Code, rec.Body.String())
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &payload); err != nil {
		t.Fatalf("decode stats: %v body=%s", err, rec.Body.String())
	}
	st := payload.Index
	if st.Tracked != 1 || st.Ready != 1 || st.Buckets != 1 {
		t.Fatalf("existing stats fields: %+v", st)
	}
	if st.Inflight != 1 || st.Saturated != 1 || st.Leases != 1 || st.Expired != 0 {
		t.Fatalf("lease stats fields: %+v", st)
	}
	if st.LeaseTTLSecs != 5.0 {
		t.Fatalf("lease_ttl_secs: got %v want 5", st.LeaseTTLSecs)
	}
	if st.OldestLeaseSecs < 0 || st.OldestLeaseSecs > 5 {
		t.Fatalf("oldest_lease_secs out of range: %v", st.OldestLeaseSecs)
	}
	wantBucket := scheduler.BucketStats{Plan: "free", Source: "web", Ready: 1, Inflight: 1, Leases: 1}
	if len(st.ByBucket) != 1 || st.ByBucket[0] != wantBucket {
		t.Fatalf("by_bucket: got %+v want [%+v]", st.ByBucket, wantBucket)
	}
	if payload.DB != nil {
		t.Fatalf("db must stay absent without DATABASE_URL, got %v", payload.DB)
	}

	// /v1/lease/stats is an alias with the same payload and Bearer auth.
	alias := call(h, "GET", "/v1/lease/stats", testToken, "")
	if alias.Code != http.StatusOK {
		t.Fatalf("lease stats alias: got %d body=%s", alias.Code, alias.Body.String())
	}
	var aliasPayload struct {
		Index scheduler.Stats `json:"index"`
	}
	if err := json.Unmarshal(alias.Body.Bytes(), &aliasPayload); err != nil {
		t.Fatalf("decode alias: %v", err)
	}
	if aliasPayload.Index.Leases != 1 || aliasPayload.Index.LeaseTTLSecs != 5.0 {
		t.Fatalf("alias payload: %+v", aliasPayload.Index)
	}
	if rec := call(h, "GET", "/v1/lease/stats", "", ""); rec.Code != http.StatusUnauthorized {
		t.Fatalf("lease stats alias without token: want 401, got %d", rec.Code)
	}
}

func TestLeaseTTLExpiresOverHTTP(t *testing.T) {
	token := "acct-lease-1234567890"
	var logs []string
	ix := newLeaseIndex(250*time.Millisecond, func(format string, args ...any) {
		logs = append(logs, fmt.Sprintf(format, args...))
	})
	h := newMux(&server{ix: ix, token: testToken})

	if rec := call(h, "POST", "/v1/accounts/upsert", testToken,
		fmt.Sprintf(`{"token":%q,"plan":"Free","source":"Web","ready":true}`, token)); rec.Code != http.StatusOK {
		t.Fatalf("upsert: got %d body=%s", rec.Code, rec.Body.String())
	}
	rec := call(h, "POST", "/v1/lease/acquire", testToken, `{"limit":1}`)
	var leased struct {
		OK    bool   `json:"ok"`
		Token string `json:"token"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &leased); err != nil || !leased.OK || leased.Token != token {
		t.Fatalf("acquire: got %+v err=%v body=%s", leased, err, rec.Body.String())
	}
	rec = call(h, "POST", "/v1/lease/acquire", testToken, `{"limit":1}`)
	var second struct {
		OK bool `json:"ok"`
	}
	_ = json.Unmarshal(rec.Body.Bytes(), &second)
	if second.OK {
		t.Fatal("second acquire must fail while the only account is leased")
	}

	time.Sleep(400 * time.Millisecond) // well past the 250ms TTL
	rec = call(h, "GET", "/v1/stats", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("stats: got %d body=%s", rec.Code, rec.Body.String())
	}
	var payload struct {
		Index scheduler.Stats `json:"index"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &payload); err != nil {
		t.Fatalf("decode stats: %v body=%s", err, rec.Body.String())
	}
	st := payload.Index
	if st.Expired < 1 {
		t.Fatalf("expired counter should increase, got %+v", st)
	}
	if st.Leases != 0 || st.Inflight != 0 || st.Saturated != 0 {
		t.Fatalf("expiry should restore capacity: %+v", st)
	}
	if st.Ready != 1 {
		t.Fatalf("account should still be ready: %+v", st)
	}
	if len(st.ByBucket) != 1 || st.ByBucket[0] != (scheduler.BucketStats{Plan: "free", Source: "web", Ready: 1}) {
		t.Fatalf("by_bucket after expiry: %+v", st.ByBucket)
	}
	joined := strings.Join(logs, "\n")
	if !strings.Contains(joined, "lease_expired") || !strings.Contains(joined, "acct-lea…") {
		t.Fatalf("expected masked lease_expired log, got %q", joined)
	}
	if strings.Contains(joined, token) {
		t.Fatalf("lease_expired log leaked the full token: %q", joined)
	}

	rec = call(h, "POST", "/v1/lease/acquire", testToken, `{"limit":1}`)
	leased.OK, leased.Token = false, ""
	if err := json.Unmarshal(rec.Body.Bytes(), &leased); err != nil || !leased.OK || leased.Token != token {
		t.Fatalf("expired account should be leasable again: %+v err=%v body=%s", leased, err, rec.Body.String())
	}
}
