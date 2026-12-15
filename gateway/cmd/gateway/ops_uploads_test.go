package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/imagebed"
	"github.com/3121871622/chatgpt2api/gateway/internal/scheduler"
)

type opsUploadsSummary struct {
	OK       bool `json:"ok"`
	Imagebed struct {
		Uploads imagebed.UploadStats   `json:"uploads"`
		Watch   imagebed.WatchSnapshot `json:"watch"`
	} `json:"imagebed"`
}

func decodeOpsUploads(t *testing.T, h http.Handler) opsUploadsSummary {
	t.Helper()
	rec := call(h, "GET", "/v1/ops/summary", testToken, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("summary: got %d body=%s", rec.Code, rec.Body.String())
	}
	var got opsUploadsSummary
	if err := json.Unmarshal(rec.Body.Bytes(), &got); err != nil {
		t.Fatalf("decode summary %q: %v", rec.Body.String(), err)
	}
	return got
}

func newOpsUploadsMux(root string, attempts int) (*server, http.Handler) {
	uploader := imagebed.NewUploader(imagebed.Config{
		Root:           root,
		Client:         imagebed.NewClient(),
		Concurrency:    2,
		MaxAttempts:    attempts,
		RetryDelays:    []time.Duration{time.Millisecond, 2 * time.Millisecond},
		MaxFileBytes:   1 << 20,
		DefaultTimeout: 2 * time.Second,
		MinTimeout:     20 * time.Millisecond,
		MaxTimeout:     2 * time.Second,
	})
	s := &server{
		ix:        scheduler.NewIndex(32),
		token:     testToken,
		imagebed:  uploader,
		watch:     imagebed.NewWatchdog(uploader, 0, "", "", nil),
		startedAt: time.Now().Add(-time.Second),
	}
	return s, newMux(s)
}

func uploadBodyFor(t *testing.T, serverURL, rel string) string {
	t.Helper()
	body, err := json.Marshal(map[string]any{
		"rel":          rel,
		"base_url":     serverURL,
		"api_path":     "/GPT/api.php",
		"token":        "imagebed-secret",
		"timeout_secs": 5,
	})
	if err != nil {
		t.Fatalf("marshal upload body: %v", err)
	}
	return string(body)
}

func TestOpsSummaryIncludesUploadStats(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nops-upload"))
	php := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(imagebedSuccessBody))
	}))
	defer php.Close()

	_, h := newOpsUploadsMux(root, 2)

	// Before any upload: uploads block exists with zero counters.
	if got := decodeOpsUploads(t, h).Imagebed.Uploads; got.Started != 0 || got.Completed != 0 || got.Succeeded != 0 || got.Inflight != 0 || got.LastAt != nil {
		t.Fatalf("initial upload stats not zero: %+v", got)
	}

	rec := postImagebed(h, uploadBodyFor(t, php.URL, "2026/12/16/x.png"), testToken)
	if rec.Code != http.StatusOK {
		t.Fatalf("upload: got %d body=%s", rec.Code, rec.Body.String())
	}
	uploads := decodeOpsUploads(t, h).Imagebed.Uploads
	if uploads.Started != 1 || uploads.Completed != 1 || uploads.Succeeded != 1 || uploads.Failed != 0 {
		t.Fatalf("upload counters: %+v", uploads)
	}
	if uploads.Inflight != 0 || uploads.Retries != 0 || uploads.LastAt == nil || uploads.LastError != "" {
		t.Fatalf("upload detail: %+v", uploads)
	}

	// Failed uploads are counted and expose a sanitized last_error while the
	// successful totals remain intact.
	writeLocalImage(t, root, "2026/12/16/bad.png", []byte("\x89PNG\r\n\x1a\nbad"))
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte("rejected imagebed-secret payload"))
	}))
	defer bad.Close()
	rec = postImagebed(h, uploadBodyFor(t, bad.URL, "2026/12/16/bad.png"), testToken)
	if rec.Code == http.StatusOK {
		t.Fatalf("bad upload should fail, body=%s", rec.Body.String())
	}
	uploads = decodeOpsUploads(t, h).Imagebed.Uploads
	if uploads.Started != 2 || uploads.Completed != 2 || uploads.Succeeded != 1 || uploads.Failed != 1 {
		t.Fatalf("failure counters: %+v", uploads)
	}
	if uploads.LastError == "" {
		t.Fatalf("last_error missing: %+v", uploads)
	}
	if uploads.LastError == "rejected imagebed-secret payload" {
		t.Fatalf("last_error should be sanitized/truncated: %q", uploads.LastError)
	}
}

func TestOpsSummaryUploadsBlockPresentWithoutUploader(t *testing.T) {
	// Legacy test servers can have imagebed=nil; the summary must still carry a
	// stable zero uploads block instead of omitting the key.
	s := &server{ix: scheduler.NewIndex(8), token: testToken}
	h := newMux(s)
	raw := call(h, "GET", "/v1/ops/summary", testToken, "")
	if raw.Code != http.StatusOK {
		t.Fatalf("summary: got %d body=%s", raw.Code, raw.Body.String())
	}
	var parsed struct {
		Imagebed map[string]json.RawMessage `json:"imagebed"`
	}
	if err := json.Unmarshal(raw.Body.Bytes(), &parsed); err != nil {
		t.Fatalf("decode summary: %v", err)
	}
	uploads, ok := parsed.Imagebed["uploads"]
	if !ok {
		t.Fatalf("uploads block missing: %s", raw.Body.String())
	}
	var stats imagebed.UploadStats
	if err := json.Unmarshal(uploads, &stats); err != nil {
		t.Fatalf("decode uploads: %v (%s)", err, uploads)
	}
	if stats.Started != 0 || stats.Completed != 0 || stats.Inflight != 0 || stats.LastAt != nil {
		t.Fatalf("zero uploads stats: %+v", stats)
	}
}
