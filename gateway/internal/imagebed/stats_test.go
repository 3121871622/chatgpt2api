package imagebed

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestUploadStatsSuccess(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nstats"))
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{})
	if got := uploader.Stats(); got.Started != 0 || got.Completed != 0 || got.Inflight != 0 || got.LastAt != nil {
		t.Fatalf("initial stats not zero: %+v", got)
	}
	if _, err := uploader.Upload(context.Background(), requestFor(server.URL, "2026/12/16/x.png")); err != nil {
		t.Fatalf("upload: %v", err)
	}
	st := uploader.Stats()
	if st.Started != 1 || st.Completed != 1 || st.Succeeded != 1 || st.Failed != 0 {
		t.Fatalf("counters: %+v", st)
	}
	if st.Retries != 0 || st.Coalesced != 0 || st.Inflight != 0 {
		t.Fatalf("retry/coalesce/inflight: %+v", st)
	}
	if st.LastAt == nil {
		t.Fatalf("last_at missing: %+v", st)
	}
	if _, err := time.Parse(time.RFC3339, *st.LastAt); err != nil {
		t.Fatalf("last_at format: %v", err)
	}
	if st.LastMs < 0 || st.AvgMs < 0 || st.LastError != "" {
		t.Fatalf("duration/error: %+v", st)
	}
}

func TestUploadStatsRetriesAndFailures(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/retry.png", []byte("\x89PNG\r\n\x1a\nretry"))
	var attempts atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if attempts.Add(1) == 1 {
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte("boom"))
			return
		}
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{})
	if _, err := uploader.Upload(context.Background(), requestFor(server.URL, "2026/12/16/retry.png")); err != nil {
		t.Fatalf("retry upload: %v", err)
	}
	st := uploader.Stats()
	if st.Started != 1 || st.Succeeded != 1 || st.Failed != 0 || st.Retries != 1 {
		t.Fatalf("retry stats: %+v", st)
	}

	// A permanently failing endpoint records the failure and its attempts.
	writeTempImage(t, root, "2026/12/16/fail.png", []byte("\x89PNG\r\n\x1a\nfail"))
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte("rejected"))
	}))
	defer bad.Close()
	uploader2 := testUploader(t, root, Config{})
	if _, err := uploader2.Upload(context.Background(), requestFor(bad.URL, "2026/12/16/fail.png")); err == nil {
		t.Fatal("expected upload failure")
	}
	st2 := uploader2.Stats()
	if st2.Started != 1 || st2.Completed != 1 || st2.Succeeded != 0 || st2.Failed != 1 {
		t.Fatalf("failure stats: %+v", st2)
	}
	if st2.LastError == "" {
		t.Fatalf("failure last_error missing: %+v", st2)
	}
}

func TestUploadStatsValidationFailureCounts(t *testing.T) {
	root := t.TempDir()
	uploader := testUploader(t, root, Config{})
	if _, err := uploader.Upload(context.Background(), requestFor("http://127.0.0.1:1", "2026/12/16/missing.png")); err == nil {
		t.Fatal("expected missing-file failure")
	}
	st := uploader.Stats()
	if st.Started != 1 || st.Completed != 1 || st.Failed != 1 || st.Succeeded != 0 || st.Retries != 0 {
		t.Fatalf("validation failure stats: %+v", st)
	}
	if st.LastError == "" {
		t.Fatalf("validation failure last_error missing: %+v", st)
	}
}

func TestUploadStatsRedactsTokenFromError(t *testing.T) {
	uploader := testUploader(t, t.TempDir(), Config{})
	secret := "imagebed-super-secret-token"
	uploader.statsFinish(time.Second, 1, errors.New("dial failed for token "+secret), secret)
	st := uploader.Stats()
	if st.Failed != 1 || st.LastError == "" {
		t.Fatalf("stats: %+v", st)
	}
	if strings.Contains(st.LastError, secret) {
		t.Fatalf("token leaked into last_error: %q", st.LastError)
	}
	if !strings.Contains(st.LastError, "***") {
		t.Fatalf("expected redaction marker in %q", st.LastError)
	}
}

func TestUploadStatsCoalesceAndInflight(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/slow.png", []byte("\x89PNG\r\n\x1a\nslow"))
	started := make(chan struct{}, 1)
	release := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case started <- struct{}{}:
		default:
		}
		<-release
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{})
	var wg sync.WaitGroup
	errs := make(chan error, 2)
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, err := uploader.Upload(context.Background(), requestFor(server.URL, "2026/12/16/slow.png"))
		errs <- err
	}()
	<-started
	// The leader has registered itself as inflight; a second caller must join
	// it instead of opening a second transfer.
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, err := uploader.Upload(context.Background(), requestFor(server.URL, "2026/12/16/slow.png"))
		errs <- err
	}()
	deadline := time.Now().Add(2 * time.Second)
	for {
		st := uploader.Stats()
		if st.Coalesced == 1 && st.Inflight == 2 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("waiter did not coalesce: %+v", st)
		}
		time.Sleep(2 * time.Millisecond)
	}
	close(release)
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatalf("upload: %v", err)
		}
	}
	st := uploader.Stats()
	if st.Started != 2 || st.Completed != 2 || st.Succeeded != 2 || st.Failed != 0 {
		t.Fatalf("coalesce counters: %+v", st)
	}
	if st.Coalesced != 1 || st.Retries != 0 || st.Inflight != 0 {
		t.Fatalf("coalesce detail: %+v", st)
	}
}

func TestUploadStatsNilUploaderIsSafe(t *testing.T) {
	var uploader *Uploader
	if got := uploader.Stats(); got.Started != 0 || got.Inflight != 0 {
		t.Fatalf("nil stats: %+v", got)
	}
}

func TestUploadStatsLatencyPercentilesAndSlowCounts(t *testing.T) {
	uploader := testUploader(t, t.TempDir(), Config{})
	for seconds := 1; seconds <= 100; seconds++ {
		uploader.statsFinish(time.Duration(seconds)*time.Second, 1, nil, "")
	}
	st := uploader.Stats()
	if st.Samples != 100 || st.P50Ms != 50_000 || st.P95Ms != 95_000 || st.MaxMs != 100_000 {
		t.Fatalf("latency window: %+v", st)
	}
	if st.Slow60s != 41 || st.Slow120s != 0 {
		t.Fatalf("slow counters before 120s: %+v", st)
	}

	uploader.statsFinish(120*time.Second, 1, nil, "")
	st = uploader.Stats()
	if st.Samples != 101 || st.MaxMs != 120_000 || st.Slow60s != 42 || st.Slow120s != 1 {
		t.Fatalf("slow counters after 120s: %+v", st)
	}
}

func TestUploadStatsLatencyRingKeepsRecentWindow(t *testing.T) {
	uploader := testUploader(t, t.TempDir(), Config{})
	for millis := 1; millis <= 600; millis++ {
		uploader.statsFinish(time.Duration(millis)*time.Millisecond, 1, nil, "")
	}
	st := uploader.Stats()
	// Window holds 89..600ms; nearest-rank p50 is the 256th value (344ms),
	// p95 the 487th (575ms), max the newest 600ms.
	if st.Samples != 512 || st.P50Ms != 344 || st.P95Ms != 575 || st.MaxMs != 600 {
		t.Fatalf("ring window: %+v", st)
	}
	if st.LastMs != 600 || st.AvgMs != 300.5 {
		t.Fatalf("legacy aggregates must span the full lifetime: %+v", st)
	}
}
