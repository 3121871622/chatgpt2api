package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/imagebed"
	"github.com/3121871622/chatgpt2api/gateway/internal/scheduler"
)

func TestHealthIntervalFromEnv(t *testing.T) {
	cases := []struct {
		raw     string
		want    time.Duration
		wantLog bool
	}{
		{raw: "", want: imagebed.DefaultHealthInterval},
		{raw: "60", want: 60 * time.Second},
		{raw: "5", want: 5 * time.Second},
		{raw: "1", want: 5 * time.Second}, // below MinHealthInterval -> clamped
		{raw: "3600", want: 3600 * time.Second},
		{raw: "9999", want: 3600 * time.Second}, // above MaxHealthInterval -> clamped
		{raw: "0", want: 0},
		{raw: "-3", want: 0},
		{raw: " 120 ", want: 120 * time.Second},
		{raw: "abc", want: imagebed.DefaultHealthInterval, wantLog: true},
	}
	for _, tc := range cases {
		t.Run(fmt.Sprintf("%q", tc.raw), func(t *testing.T) {
			t.Setenv("IMAGEBED_HEALTH_INTERVAL_SECS", tc.raw)
			var logs []string
			got := healthIntervalFromEnv(func(format string, args ...any) {
				logs = append(logs, fmt.Sprintf(format, args...))
			})
			if got != tc.want {
				t.Fatalf("IMAGEBED_HEALTH_INTERVAL_SECS=%q: got %s want %s", tc.raw, got, tc.want)
			}
			if tc.wantLog {
				if len(logs) == 0 || !strings.Contains(logs[0], "invalid IMAGEBED_HEALTH_INTERVAL_SECS") {
					t.Fatalf("invalid value should log a warning, got %v", logs)
				}
			} else if len(logs) != 0 {
				t.Fatalf("unexpected log for %q: %v", tc.raw, logs)
			}
		})
	}
}

func TestOpsSummaryEmptyAndAuth(t *testing.T) {
	s := &server{ix: scheduler.NewIndex(32), token: testToken}
	h := newMux(s)

	if rec := call(h, "GET", "/v1/ops/summary", "", ""); rec.Code != http.StatusUnauthorized {
		t.Fatalf("missing token: want 401, got %d", rec.Code)
	}
	if rec := call(h, "GET", "/v1/ops/summary", "wrong-token-value-xx", ""); rec.Code != http.StatusUnauthorized {
		t.Fatalf("wrong token: want 401, got %d", rec.Code)
	}
	rec := call(h, "GET", "/v1/ops/summary", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("summary: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}

	var raw map[string]json.RawMessage
	if err := json.Unmarshal(rec.Body.Bytes(), &raw); err != nil {
		t.Fatalf("decode raw summary: %v body=%s", err, rec.Body.String())
	}
	for _, key := range []string{"ok", "uptime_secs", "db", "index", "imagebed"} {
		if _, ok := raw[key]; !ok {
			t.Fatalf("summary missing key %q: %s", key, rec.Body.String())
		}
	}
	if string(raw["db"]) != "null" {
		t.Fatalf("db without DATABASE_URL should be null, got %s", raw["db"])
	}

	var summary struct {
		OK         bool                      `json:"ok"`
		UptimeSecs float64                   `json:"uptime_secs"`
		DB         map[string]int            `json:"db"`
		Index      scheduler.Stats           `json:"index"`
		Imagebed   imagebed.ImagebedSnapshot `json:"imagebed"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &summary); err != nil {
		t.Fatalf("decode summary: %v body=%s", err, rec.Body.String())
	}
	if !summary.OK || summary.UptimeSecs != 0 || summary.DB != nil {
		t.Fatalf("empty summary envelope: %+v", summary)
	}
	if summary.Index.Tracked != 0 || summary.Index.Leases != 0 || summary.Index.LeaseTTLSecs != 900 {
		t.Fatalf("empty index stats: %+v", summary.Index)
	}
	if summary.Index.ByBucket == nil || len(summary.Index.ByBucket) != 0 {
		t.Fatalf("by_bucket must be [] when empty: %#v", summary.Index.ByBucket)
	}
	watch := summary.Imagebed.Watch
	if watch.Enabled || watch.IntervalSecs != 0 || watch.Target != nil {
		t.Fatalf("empty watch: %+v", watch)
	}
	if watch.LastProbeAt != nil || watch.LastProbeOK != nil || watch.LastOKAt != nil ||
		watch.ConsecutiveFailures != 0 || watch.LastError != "" || watch.ElapsedMs != 0 {
		t.Fatalf("empty watch probe fields: %+v", watch)
	}
	if summary.Imagebed.LastCleanup != nil || summary.Imagebed.LastUsageAt != nil {
		t.Fatalf("empty imagebed history: %+v", summary.Imagebed)
	}
}

func TestOpsSummaryAggregatesWatchdogCleanupAndUsage(t *testing.T) {
	var healthMode atomic.Int32 // 0 ok, 1 HTTP 500
	var healthCalls, cleanupCalls, usageCalls atomic.Int32
	phpServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		action := r.URL.Query().Get("action")
		_, _ = io.Copy(io.Discard, r.Body)
		switch action {
		case "health":
			healthCalls.Add(1)
			if token := r.Header.Get("X-Api-Token"); token != "" {
				t.Errorf("health probe must not send X-Api-Token, got %q", token)
			}
			if healthMode.Load() == 1 {
				w.WriteHeader(http.StatusInternalServerError)
				_, _ = w.Write([]byte("health boom"))
				return
			}
			_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true,"php":"8.2.20","formats":"png,webp"}}`))
		case "cleanup":
			cleanupCalls.Add(1)
			if token := r.Header.Get("X-Api-Token"); token != "imagebed-secret" {
				t.Errorf("cleanup token header: got %q", token)
			}
			_, _ = w.Write([]byte(`{"code":0,"data":{"removed":6,"freed_mb":12.5,` +
				`"after":{"images":"3","total_bytes":"1024","by_day":[]}}}`))
		case "stats":
			usageCalls.Add(1)
			if token := r.Header.Get("X-Api-Token"); token != "imagebed-secret" {
				t.Errorf("usage token header: got %q", token)
			}
			_, _ = w.Write([]byte(`{"code":0,"data":{"images":3,"thumbs":3,"total_files":6,"total_bytes":1024,"total_mb":0.0,"by_day":[]}}`))
		default:
			http.NotFound(w, r)
		}
	}))
	defer phpServer.Close()

	uploader := imagebed.NewUploader(imagebed.Config{
		Root:   t.TempDir(),
		Client: imagebed.NewClient(),
	})
	var logsMu sync.Mutex
	var logs []string
	watch := imagebed.NewWatchdog(uploader, 60*time.Second, "", "", func(format string, args ...any) {
		logsMu.Lock()
		logs = append(logs, fmt.Sprintf(format, args...))
		logsMu.Unlock()
	})
	ix := scheduler.NewIndex(32)
	s := &server{
		ix:        ix,
		token:     testToken,
		imagebed:  uploader,
		watch:     watch,
		startedAt: time.Now().Add(-1500 * time.Millisecond),
	}
	h := newMux(s)

	for _, body := range []string{
		`{"token":"acct-1","plan":"Free","source":"Web","ready":true}`,
		`{"token":"acct-2","plan":"Plus","source":"Web","ready":true}`,
	} {
		if rec := call(h, "POST", "/v1/accounts/upsert", testToken, body); rec.Code != http.StatusOK {
			t.Fatalf("upsert: got %d body=%s", rec.Code, rec.Body.String())
		}
	}

	cleanupBody, _ := json.Marshal(map[string]any{
		"base_url": phpServer.URL, "api_path": "/GPT/api.php",
		"token": "imagebed-secret", "max_mb": 100, "retention_hours": 24,
	})
	if rec := postImagebedPath(h, "/v1/imagebed/cleanup", string(cleanupBody), testToken); rec.Code != http.StatusOK {
		t.Fatalf("cleanup: got %d body=%s", rec.Code, rec.Body.String())
	}
	usageBody, _ := json.Marshal(map[string]any{
		"base_url": phpServer.URL, "api_path": "/GPT/api.php", "token": "imagebed-secret",
	})
	if rec := postImagebedPath(h, "/v1/imagebed/usage", string(usageBody), testToken); rec.Code != http.StatusOK {
		t.Fatalf("usage: got %d body=%s", rec.Code, rec.Body.String())
	}
	// The handlers above taught the watchdog the target.
	if !watch.Probe(context.Background()) {
		t.Fatal("watchdog probe against the mock health endpoint should succeed")
	}

	rec := call(h, "GET", "/v1/ops/summary", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("summary: got %d body=%s", rec.Code, rec.Body.String())
	}
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(rec.Body.Bytes(), &raw); err != nil {
		t.Fatalf("decode raw: %v body=%s", err, rec.Body.String())
	}
	for _, key := range []string{"ok", "uptime_secs", "db", "index", "imagebed"} {
		if _, ok := raw[key]; !ok {
			t.Fatalf("summary missing key %q: %s", key, rec.Body.String())
		}
	}
	if string(raw["db"]) != "null" {
		t.Fatalf("db without store should be null, got %s", raw["db"])
	}
	var summary struct {
		OK         bool                      `json:"ok"`
		UptimeSecs float64                   `json:"uptime_secs"`
		DB         map[string]int            `json:"db"`
		Index      scheduler.Stats           `json:"index"`
		Imagebed   imagebed.ImagebedSnapshot `json:"imagebed"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &summary); err != nil {
		t.Fatalf("decode summary: %v body=%s", err, rec.Body.String())
	}
	if !summary.OK || summary.UptimeSecs < 1.4 {
		t.Fatalf("summary envelope: %+v", summary)
	}
	if summary.Index.Tracked != 2 || summary.Index.Ready != 2 || summary.Index.Buckets != 2 ||
		summary.Index.Leases != 0 || summary.Index.LeaseTTLSecs != 900 {
		t.Fatalf("summary index: %+v", summary.Index)
	}

	// "index" must be the exact same object /v1/stats serializes.
	statsRec := call(h, "GET", "/v1/stats", testToken, "")
	var statsPayload struct {
		Index scheduler.Stats `json:"index"`
	}
	if err := json.Unmarshal(statsRec.Body.Bytes(), &statsPayload); err != nil {
		t.Fatalf("decode /v1/stats: %v body=%s", err, statsRec.Body.String())
	}
	if !reflect.DeepEqual(statsPayload.Index, summary.Index) {
		t.Fatalf("summary index differs from /v1/stats index:\nsummary=%+v\nstats=%+v", summary.Index, statsPayload.Index)
	}

	watchSnap := summary.Imagebed.Watch
	if !watchSnap.Enabled || watchSnap.IntervalSecs != 60 {
		t.Fatalf("watch config: %+v", watchSnap)
	}
	if watchSnap.Target == nil || watchSnap.Target.BaseURL != phpServer.URL || watchSnap.Target.APIPath != "/GPT/api.php" {
		t.Fatalf("watch target: %+v", watchSnap.Target)
	}
	if watchSnap.LastProbeOK == nil || !*watchSnap.LastProbeOK {
		t.Fatalf("watch last_probe_ok: %+v", watchSnap)
	}
	if watchSnap.LastProbeAt == nil || watchSnap.LastOKAt == nil {
		t.Fatalf("watch timestamps missing: %+v", watchSnap)
	}
	if _, err := time.Parse(time.RFC3339, *watchSnap.LastProbeAt); err != nil {
		t.Fatalf("last_probe_at format: %v", err)
	}
	if watchSnap.ConsecutiveFailures != 0 || watchSnap.LastError != "" || watchSnap.ElapsedMs < 0 {
		t.Fatalf("watch probe state: %+v", watchSnap)
	}

	cleanup := summary.Imagebed.LastCleanup
	if cleanup == nil {
		t.Fatal("last_cleanup missing")
	}
	if !cleanup.OK || cleanup.Removed != 6 || cleanup.FreedMB != 12.5 || cleanup.Error != "" {
		t.Fatalf("last_cleanup: %+v", cleanup)
	}
	if _, err := time.Parse(time.RFC3339, cleanup.At); err != nil {
		t.Fatalf("last_cleanup.at format: %v", err)
	}
	if cleanup.ElapsedMs < 0 {
		t.Fatalf("last_cleanup.elapsed_ms: %d", cleanup.ElapsedMs)
	}
	if summary.Imagebed.LastUsageAt == nil {
		t.Fatal("last_usage_at missing after usage call")
	}
	if _, err := time.Parse(time.RFC3339, *summary.Imagebed.LastUsageAt); err != nil {
		t.Fatalf("last_usage_at format: %v", err)
	}
	if healthCalls.Load() != 1 || cleanupCalls.Load() != 1 || usageCalls.Load() != 1 {
		t.Fatalf("PHP calls: health=%d cleanup=%d usage=%d", healthCalls.Load(), cleanupCalls.Load(), usageCalls.Load())
	}

	// A failing probe must be reflected in the summary while other fields stay
	// healthy (ops view itself stays 200/ok=true).
	healthMode.Store(1)
	if watch.Probe(context.Background()) {
		t.Fatal("probe should fail after switching health mock to 500")
	}
	rec = call(h, "GET", "/v1/ops/summary", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("summary after failed probe: got %d body=%s", rec.Code, rec.Body.String())
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &summary); err != nil {
		t.Fatalf("decode failed-probe summary: %v", err)
	}
	if !summary.OK {
		t.Fatal("ops summary should remain ok=true when only imagebed health fails")
	}
	watchSnap = summary.Imagebed.Watch
	if watchSnap.LastProbeOK == nil || *watchSnap.LastProbeOK {
		t.Fatalf("last_probe_ok after failure: %+v", watchSnap)
	}
	if watchSnap.ConsecutiveFailures != 1 || watchSnap.LastError == "" {
		t.Fatalf("failure state: %+v", watchSnap)
	}

	// Recovery.
	healthMode.Store(0)
	if !watch.Probe(context.Background()) {
		t.Fatal("probe should recover")
	}
	rec = call(h, "GET", "/v1/ops/summary", testToken, "")
	if err := json.Unmarshal(rec.Body.Bytes(), &summary); err != nil {
		t.Fatalf("decode recovered summary: %v", err)
	}
	if summary.Imagebed.Watch.LastProbeOK == nil || !*summary.Imagebed.Watch.LastProbeOK ||
		summary.Imagebed.Watch.ConsecutiveFailures != 0 || summary.Imagebed.Watch.LastError != "" {
		t.Fatalf("recovered watch state: %+v", summary.Imagebed.Watch)
	}

	logsMu.Lock()
	joined := strings.Join(logs, "\n")
	logsMu.Unlock()
	if !strings.Contains(joined, "imagebed_health_ok") || !strings.Contains(joined, "imagebed_health_degraded") {
		t.Fatalf("expected health transition logs, got %q", joined)
	}
}

func TestOpsSummaryCleanupFailureRedactsToken(t *testing.T) {
	phpServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		if r.URL.Query().Get("action") != "cleanup" {
			http.NotFound(w, r)
			return
		}
		w.WriteHeader(http.StatusInternalServerError)
		_, _ = w.Write([]byte("token imagebed-secret rejected"))
	}))
	defer phpServer.Close()

	uploader := imagebed.NewUploader(imagebed.Config{Root: t.TempDir(), Client: imagebed.NewClient()})
	watch := imagebed.NewWatchdog(uploader, 60*time.Second, "", "", nil)
	s := &server{ix: scheduler.NewIndex(32), token: testToken, imagebed: uploader, watch: watch}
	h := newMux(s)

	body, _ := json.Marshal(map[string]any{
		"base_url": phpServer.URL, "api_path": "/GPT/api.php",
		"token": "imagebed-secret", "max_mb": 100, "retention_hours": 24,
	})
	if rec := postImagebedPath(h, "/v1/imagebed/cleanup", string(body), testToken); rec.Code != http.StatusBadGateway {
		t.Fatalf("cleanup failure: want 502, got %d body=%s", rec.Code, rec.Body.String())
	}

	rec := call(h, "GET", "/v1/ops/summary", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("summary: got %d body=%s", rec.Code, rec.Body.String())
	}
	var summary struct {
		Imagebed imagebed.ImagebedSnapshot `json:"imagebed"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &summary); err != nil {
		t.Fatalf("decode summary: %v body=%s", err, rec.Body.String())
	}
	cleanup := summary.Imagebed.LastCleanup
	if cleanup == nil {
		t.Fatal("failed cleanup should still be recorded")
	}
	if cleanup.OK || cleanup.Removed != 0 || cleanup.FreedMB != 0 || cleanup.ElapsedMs < 0 {
		t.Fatalf("failed cleanup record: %+v", cleanup)
	}
	if !strings.Contains(cleanup.Error, "HTTP 500") || !strings.Contains(cleanup.Error, "***") {
		t.Fatalf("cleanup error should include status and masked token: %q", cleanup.Error)
	}
	if strings.Contains(cleanup.Error, "imagebed-secret") {
		t.Fatalf("cleanup error leaked the imagebed token: %q", cleanup.Error)
	}
	if summary.Imagebed.Watch.Target == nil || summary.Imagebed.Watch.Target.BaseURL != phpServer.URL {
		t.Fatalf("cleanup request should teach the target: %+v", summary.Imagebed.Watch.Target)
	}
	if summary.Imagebed.Watch.LastProbeAt != nil {
		t.Fatalf("no health probe happened, last_probe_at should be null: %+v", summary.Imagebed.Watch)
	}
}

func TestOpsSummaryTargetLearnedFromAnyImagebedRequest(t *testing.T) {
	healthServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true,"php":"8.2.20","formats":"png"}}`))
	}))
	defer healthServer.Close()

	uploader := imagebed.NewUploader(imagebed.Config{Root: t.TempDir(), Client: imagebed.NewClient()})
	watch := imagebed.NewWatchdog(uploader, 60*time.Second, "", "", nil)
	s := &server{ix: scheduler.NewIndex(32), token: testToken, imagebed: uploader, watch: watch}
	h := newMux(s)

	query := "base_url=" + healthServer.URL + "&api_path=/custom/api.php"
	if rec := getImagebedHealth(h, query, testToken); rec.Code != http.StatusOK {
		t.Fatalf("health: got %d body=%s", rec.Code, rec.Body.String())
	}
	target := watch.Target()
	if target == nil || target.BaseURL != healthServer.URL || target.APIPath != "/custom/api.php" {
		t.Fatalf("health request should teach the target: %+v", target)
	}

	// Even a rejected upload/delete body teaches the target before validation.
	body, _ := json.Marshal(map[string]any{
		"base_url": "https://other-imagebed.example/", "api_path": "/GPT/api.php", "token": "t",
	})
	if rec := postImagebedPath(h, "/v1/imagebed/delete", string(body), testToken); rec.Code != http.StatusBadRequest {
		t.Fatalf("delete without target: want 400, got %d body=%s", rec.Code, rec.Body.String())
	}
	target = watch.Target()
	if target == nil || target.BaseURL != "https://other-imagebed.example" || target.APIPath != "/GPT/api.php" {
		t.Fatalf("failed imagebed request should update the remembered target: %+v", target)
	}
}
