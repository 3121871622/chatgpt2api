package imagebed

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

func TestStatsSendsTokenAndNormalizes(t *testing.T) {
	captured := make(chan capturedHTTP, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		_, _ = w.Write([]byte(`{"code":0,"data":{` +
			`"images":"12","thumbs":"12","total_files":"24","total_bytes":"1048576",` +
			`"oldest_at":"","newest_at":"2026-12-11 12:00:00",` +
			`"by_day":[{"date":"2026-12-11","count":"2","bytes":"4096"},{"count":1},"junk"]}}`))
	}))
	defer server.Close()

	usage, err := NewClient().Stats(context.Background(), server.URL, "", "stats-token")
	if err != nil {
		t.Fatalf("stats: %v", err)
	}
	if usage.Images != 12 || usage.Thumbs != 12 || usage.TotalFiles != 24 || usage.TotalBytes != 1048576 {
		t.Fatalf("integer normalization: %+v", usage)
	}
	// total_mb is absent -> derived from total_bytes / 1MiB, rounded to 2.
	if usage.TotalMB != 1.0 {
		t.Fatalf("total_mb fallback: %v", usage.TotalMB)
	}
	if usage.OldestAt != nil {
		t.Fatalf("empty oldest_at must be null: %q", *usage.OldestAt)
	}
	if usage.NewestAt == nil || *usage.NewestAt != "2026-12-11 12:00:00" {
		t.Fatalf("newest_at: %v", usage.NewestAt)
	}
	if len(usage.ByDay) != 2 {
		t.Fatalf("by_day: %+v", usage.ByDay)
	}
	if usage.ByDay[0] != (UsageDay{Date: "2026-12-11", Count: 2, Bytes: 4096}) {
		t.Fatalf("by_day[0]: %+v", usage.ByDay[0])
	}
	if usage.ByDay[1] != (UsageDay{Date: "", Count: 1, Bytes: 0}) {
		t.Fatalf("by_day[1]: %+v", usage.ByDay[1])
	}

	got := <-captured
	if got.method != http.MethodGet || got.path != "/GPT/api.php" || got.rawQuery != "action=stats" {
		t.Fatalf("stats request: %s %s?%s", got.method, got.path, got.rawQuery)
	}
	if got.header.Get("X-Api-Token") != "stats-token" {
		t.Fatalf("stats token header: %q", got.header.Get("X-Api-Token"))
	}
	if got.header.Get("User-Agent") != UserAgent || got.header.Get("Accept") != "application/json" {
		t.Fatalf("stats headers: %v", got.header)
	}
}

func TestStatsKeepsExplicitTotalMB(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"code":0,"data":{"images":1,"total_bytes":"0","total_mb":"3.75"}}`))
	}))
	defer server.Close()
	usage, err := NewClient().Stats(context.Background(), server.URL, "/GPT/api.php", "token")
	if err != nil {
		t.Fatalf("stats: %v", err)
	}
	if usage.TotalMB != 3.75 {
		t.Fatalf("explicit total_mb: %v", usage.TotalMB)
	}
	if usage.ByDay == nil {
		t.Fatal("by_day must be an empty slice, not null")
	}
}

func TestCleanupPostsFormAndNormalizes(t *testing.T) {
	captured := make(chan capturedHTTP, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		_, _ = w.Write([]byte(`{"code":0,"data":{"removed":"4","freed_mb":"12.5",` +
			`"after":{"images":"10","total_bytes":"1024","by_day":[]}}}`))
	}))
	defer server.Close()

	result, err := NewClient().Cleanup(context.Background(), server.URL, "/GPT/api.php", "cleanup-token", 500, 24)
	if err != nil {
		t.Fatalf("cleanup: %v", err)
	}
	if result.Removed != 4 || result.FreedMB != 12.5 {
		t.Fatalf("cleanup summary: %+v", result)
	}
	if result.After == nil || result.After.Images != 10 || result.After.TotalBytes != 1024 {
		t.Fatalf("cleanup after: %+v", result.After)
	}
	if result.After.TotalMB != 0.0 || result.After.ByDay == nil {
		t.Fatalf("cleanup after normalization: %+v", result.After)
	}

	got := <-captured
	if got.method != http.MethodPost || got.path != "/GPT/api.php" || got.rawQuery != "action=cleanup" {
		t.Fatalf("cleanup request: %s %s?%s", got.method, got.path, got.rawQuery)
	}
	if got.header.Get("X-Api-Token") != "cleanup-token" {
		t.Fatalf("cleanup token header: %q", got.header.Get("X-Api-Token"))
	}
	if ct := got.header.Get("Content-Type"); !strings.HasPrefix(ct, "application/x-www-form-urlencoded") {
		t.Fatalf("cleanup content type: %q", ct)
	}
	form, err := url.ParseQuery(string(got.body))
	if err != nil {
		t.Fatalf("parse cleanup form %q: %v", got.body, err)
	}
	if form.Get("max_mb") != "500" || form.Get("retention_hours") != "24" {
		t.Fatalf("cleanup form: %v", form)
	}
}

func TestCleanupClampsNegativeValues(t *testing.T) {
	captured := make(chan capturedHTTP, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		_, _ = w.Write([]byte(`{"code":0,"data":{"removed":0,"freed_mb":0}}`))
	}))
	defer server.Close()

	result, err := NewClient().Cleanup(context.Background(), server.URL, "/GPT/api.php", "tok", -5, -1)
	if err != nil {
		t.Fatalf("cleanup: %v", err)
	}
	if result.After != nil {
		t.Fatalf("missing after must stay null: %+v", result.After)
	}
	form, _ := url.ParseQuery(string((<-captured).body))
	if form.Get("max_mb") != "0" || form.Get("retention_hours") != "0" {
		t.Fatalf("negative cleanup form: %v", form)
	}
}

func TestDeleteRequiresIDOrPath(t *testing.T) {
	var calls int
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		_, _ = w.Write([]byte(`{"code":0,"data":{"deleted":true}}`))
	}))
	defer server.Close()

	if _, err := NewClient().Delete(context.Background(), server.URL, "/GPT/api.php", "tok", "  ", ""); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("want ErrInvalidRequest, got %v", err)
	}
	if calls != 0 {
		t.Fatalf("empty delete must not hit PHP, calls=%d", calls)
	}
}

func TestDeletePostsProvidedFields(t *testing.T) {
	cases := []struct {
		name     string
		id       string
		path     string
		wantForm map[string]string
	}{
		{name: "id only", id: "img-1", wantForm: map[string]string{"id": "img-1"}},
		{name: "path only", path: "2026/12/11/x.png", wantForm: map[string]string{"path": "2026/12/11/x.png"}},
		{name: "both", id: "img-1", path: "2026/12/11/x.png", wantForm: map[string]string{"id": "img-1", "path": "2026/12/11/x.png"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			captured := make(chan capturedHTTP, 1)
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				captured <- captureHTTP(r)
				_, _ = w.Write([]byte(`{"code":0,"data":{"deleted":true,"id":"img-1","path":"2026/12/11/x.png"}}`))
			}))
			defer server.Close()

			result, err := NewClient().Delete(context.Background(), server.URL, "/GPT/api.php", "delete-token", tc.id, tc.path)
			if err != nil {
				t.Fatalf("delete: %v", err)
			}
			if !result.Deleted || result.ID != "img-1" || result.Path != "2026/12/11/x.png" {
				t.Fatalf("delete result: %+v", result)
			}
			got := <-captured
			if got.method != http.MethodPost || got.rawQuery != "action=delete" {
				t.Fatalf("delete request: %s %s?%s", got.method, got.path, got.rawQuery)
			}
			if got.header.Get("X-Api-Token") != "delete-token" {
				t.Fatalf("delete token header: %q", got.header.Get("X-Api-Token"))
			}
			form, _ := url.ParseQuery(string(got.body))
			if len(form) != len(tc.wantForm) {
				t.Fatalf("delete form keys: got %v want %v", form, tc.wantForm)
			}
			for key, want := range tc.wantForm {
				if form.Get(key) != want {
					t.Fatalf("delete form %s: got %q want %q", key, form.Get(key), want)
				}
			}
		})
	}
}

func TestOpsErrorClassification(t *testing.T) {
	cases := []struct {
		name       string
		status     int
		body       string
		wantKind   ErrorKind
		wantStatus int
		wantText   string
		retryable  bool
	}{
		{name: "5xx", status: http.StatusInternalServerError, body: "upstream down", wantKind: KindHTTPStatus, wantStatus: 500, wantText: "HTTP 500", retryable: true},
		{name: "4xx", status: http.StatusForbidden, body: "bad token", wantKind: KindHTTPStatus, wantStatus: 403, wantText: "HTTP 403", retryable: false},
		{name: "business", status: http.StatusOK, body: `{"code":1,"message":"令牌错误"}`, wantKind: KindBusiness, wantText: "令牌错误", retryable: false},
		{name: "non-json", status: http.StatusOK, body: "<html>bad gateway</html>", wantKind: KindProtocol, wantText: "non-JSON", retryable: false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(tc.status)
				_, _ = w.Write([]byte(tc.body))
			}))
			defer server.Close()
			_, err := NewClient().Stats(context.Background(), server.URL, "/GPT/api.php", "tok")
			if err == nil {
				t.Fatal("expected an error")
			}
			var typed *Error
			if !errors.As(err, &typed) {
				t.Fatalf("want *Error, got %T: %v", err, err)
			}
			if typed.Kind != tc.wantKind {
				t.Fatalf("kind: got %v want %v (%v)", typed.Kind, tc.wantKind, err)
			}
			if tc.wantStatus != 0 && typed.StatusCode != tc.wantStatus {
				t.Fatalf("status: got %d want %d", typed.StatusCode, tc.wantStatus)
			}
			if typed.Retryable() != tc.retryable {
				t.Fatalf("retryable: got %v want %v", typed.Retryable(), tc.retryable)
			}
			if !strings.Contains(typed.Error(), tc.wantText) {
				t.Fatalf("message %q missing %q", typed.Error(), tc.wantText)
			}
		})
	}
}

func TestOpsRejectMissingConfiguration(t *testing.T) {
	if _, err := NewClient().Stats(context.Background(), "https://image.317ak.com", "/GPT/api.php", ""); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("stats missing token: want ErrInvalidRequest, got %v", err)
	}
	if _, err := NewClient().Cleanup(context.Background(), "ftp://image.317ak.com", "/GPT/api.php", "tok", 0, 0); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("cleanup invalid base: want ErrInvalidRequest, got %v", err)
	}
	if _, err := NewClient().Delete(context.Background(), "https://image.317ak.com", "/GPT/api.php", "", "", "x"); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("delete missing token: want ErrInvalidRequest, got %v", err)
	}
}

func TestUploaderOpsTimeout(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
		}
	}))
	defer server.Close()

	uploader := NewUploader(Config{Root: t.TempDir(), OpsTimeout: 40 * time.Millisecond})
	started := time.Now()
	_, err := uploader.Usage(context.Background(), server.URL, "/GPT/api.php", "tok")
	if err == nil {
		t.Fatal("expected timeout")
	}
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindTimeout {
		t.Fatalf("want timeout error, got %v", err)
	}
	if elapsed := time.Since(started); elapsed > 2*time.Second {
		t.Fatalf("usage timeout took too long: %s", elapsed)
	}
}

func TestUploaderCleanupGetsExtraBudget(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		time.Sleep(80 * time.Millisecond)
		_, _ = w.Write([]byte(`{"code":0,"data":{"removed":1,"freed_mb":2.5}}`))
	}))
	defer server.Close()

	// A 20ms ops budget would time out immediately, but cleanup gets +30s, so
	// the 80ms PHP call must complete.
	uploader := NewUploader(Config{Root: t.TempDir(), OpsTimeout: 20 * time.Millisecond})
	started := time.Now()
	result, err := uploader.Cleanup(context.Background(), server.URL, "/GPT/api.php", "tok", 0, 0)
	if err != nil {
		t.Fatalf("cleanup with extra budget: %v", err)
	}
	if result.Removed != 1 || result.FreedMB != 2.5 {
		t.Fatalf("cleanup result: %+v", result)
	}
	if elapsed := time.Since(started); elapsed < 60*time.Millisecond {
		t.Fatalf("cleanup did not actually wait for PHP: %s", elapsed)
	}
}
