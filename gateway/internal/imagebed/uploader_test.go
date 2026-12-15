package imagebed

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

const testSuccessBody = `{"code":0,"data":{"id":"img-1","url":"https://image.317ak.com/i/x.png","path":"2026/12/16/x.png","mime":"image/png","size":12,"width":2,"height":2,"thumb_url":"https://image.317ak.com/t/x.png"}}`

func testUploader(t *testing.T, root string, cfg Config) *Uploader {
	t.Helper()
	if cfg.Root == "" {
		cfg.Root = root
	}
	if cfg.Client == nil {
		cfg.Client = NewClient()
	}
	if cfg.Concurrency == 0 {
		cfg.Concurrency = 2
	}
	if cfg.MaxAttempts == 0 {
		cfg.MaxAttempts = 4
	}
	if len(cfg.RetryDelays) == 0 {
		cfg.RetryDelays = []time.Duration{time.Millisecond, 2 * time.Millisecond, 4 * time.Millisecond}
	}
	if cfg.MaxFileBytes == 0 {
		cfg.MaxFileBytes = 1 << 20
	}
	if cfg.DefaultTimeout == 0 {
		cfg.DefaultTimeout = 2 * time.Second
	}
	if cfg.MinTimeout == 0 {
		cfg.MinTimeout = 20 * time.Millisecond
	}
	if cfg.MaxTimeout == 0 {
		cfg.MaxTimeout = 2 * time.Second
	}
	return NewUploader(cfg)
}

func requestFor(serverURL, rel string) Request {
	return Request{
		Rel:     rel,
		BaseURL: serverURL,
		APIPath: "/GPT/api.php",
		Token:   "imagebed-token",
	}
}

func TestUploadSuccessFromLocalFile(t *testing.T) {
	root := t.TempDir()
	payload := []byte("\x89PNG\r\n\x1a\nuploader-bytes")
	writeTempImage(t, root, "2026/12/16/x.png", payload)

	captured := make(chan capturedHTTP, 4)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{})
	req := requestFor(server.URL, "2026/12/16/x.png")
	req.Timeout = 2 * time.Second
	result, err := uploader.Upload(context.Background(), req)
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if result.Rel != "2026/12/16/x.png" || result.URL != "https://image.317ak.com/i/x.png" {
		t.Fatalf("result: %+v", result)
	}
	if result.ID != "img-1" || result.Path != "2026/12/16/x.png" || result.ThumbURL != "https://image.317ak.com/t/x.png" {
		t.Fatalf("result metadata: %+v", result)
	}
	if result.Attempts != 1 {
		t.Fatalf("attempts: got %d", result.Attempts)
	}
	if result.ElapsedMs < 0 {
		t.Fatalf("elapsed: %d", result.ElapsedMs)
	}

	got := <-captured
	upload := parseMultipartBody(t, got.header.Get("Content-Type"), got.body)
	if string(upload.fileContent) != string(payload) || upload.filename != "x.png" {
		t.Fatalf("uploaded file: filename=%q bytes=%q", upload.filename, upload.fileContent)
	}
	if upload.nameField != "x.png" {
		t.Fatalf("name field: %q", upload.nameField)
	}
	if got.header.Get("X-Api-Token") != "imagebed-token" {
		t.Fatalf("token header: %q", got.header.Get("X-Api-Token"))
	}
	if got.rawQuery != "action=upload" {
		t.Fatalf("query: %q", got.rawQuery)
	}
}

func TestUploadRetries5xxThenSucceeds(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nretry"))
	var calls atomic.Int32
	captured := make(chan capturedHTTP, 8)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := calls.Add(1)
		captured <- captureHTTP(r)
		if n <= 2 {
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte("temporary overload"))
			return
		}
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{
		MaxAttempts: 4,
		RetryDelays: []time.Duration{2 * time.Millisecond, 3 * time.Millisecond, 4 * time.Millisecond},
	})
	result, err := uploader.Upload(context.Background(), requestFor(server.URL, "2026/12/16/x.png"))
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if result.Attempts != 3 {
		t.Fatalf("attempts: want 3, got %d", result.Attempts)
	}
	if result.URL != "https://image.317ak.com/i/x.png" {
		t.Fatalf("url: %q", result.URL)
	}
	if got := calls.Load(); got != 3 {
		t.Fatalf("server calls: want 3, got %d", got)
	}
	// Every retry must stream the complete file again.
	for i := 0; i < 3; i++ {
		got := <-captured
		upload := parseMultipartBody(t, got.header.Get("Content-Type"), got.body)
		if string(upload.fileContent) != "\x89PNG\r\n\x1a\nretry" {
			t.Fatalf("attempt %d bytes: %q", i+1, upload.fileContent)
		}
	}
}

func TestUpload5xxExhaustsAttempts(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nfail"))
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(http.StatusBadGateway)
		_, _ = w.Write([]byte("bad gateway"))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{
		MaxAttempts: 3,
		RetryDelays: []time.Duration{time.Millisecond, time.Millisecond},
	})
	result, err := uploader.Upload(context.Background(), requestFor(server.URL, "2026/12/16/x.png"))
	if err == nil {
		t.Fatal("expected error")
	}
	if result.Attempts != 3 {
		t.Fatalf("attempts: want 3, got %d", result.Attempts)
	}
	if got := calls.Load(); got != 3 {
		t.Fatalf("server calls: want 3, got %d", got)
	}
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindHTTPStatus || typed.StatusCode != http.StatusBadGateway {
		t.Fatalf("error: %v", err)
	}
}

func TestUploadDoesNotRetry4xx(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nfail"))
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte("bad token"))
	}))
	defer server.Close()

	result, err := testUploader(t, root, Config{}).Upload(context.Background(), requestFor(server.URL, "2026/12/16/x.png"))
	if err == nil {
		t.Fatal("expected error")
	}
	if result.Attempts != 1 || calls.Load() != 1 {
		t.Fatalf("4xx must not be retried: attempts=%d calls=%d", result.Attempts, calls.Load())
	}
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindHTTPStatus || typed.StatusCode != http.StatusForbidden {
		t.Fatalf("error: %v", err)
	}
}

func TestUploadDoesNotRetryBusinessError(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nfail"))
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = w.Write([]byte(`{"code":1,"message":"令牌错误"}`))
	}))
	defer server.Close()

	result, err := testUploader(t, root, Config{}).Upload(context.Background(), requestFor(server.URL, "2026/12/16/x.png"))
	if err == nil {
		t.Fatal("expected error")
	}
	if result.Attempts != 1 || calls.Load() != 1 {
		t.Fatalf("business errors must not be retried: attempts=%d calls=%d", result.Attempts, calls.Load())
	}
	if !strings.Contains(err.Error(), "令牌错误") {
		t.Fatalf("error: %v", err)
	}
}

func TestUploadRetriesTimeoutThenSucceeds(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\ntimeout"))
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := calls.Add(1)
		_, _ = io.Copy(io.Discard, r.Body)
		if n == 1 {
			select {
			case <-r.Context().Done():
			case <-time.After(2 * time.Second):
			}
			return
		}
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{
		MaxAttempts: 3,
		RetryDelays: []time.Duration{5 * time.Millisecond, 10 * time.Millisecond},
	})
	req := requestFor(server.URL, "2026/12/16/x.png")
	req.Timeout = 50 * time.Millisecond
	started := time.Now()
	result, err := uploader.Upload(context.Background(), req)
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if result.Attempts != 2 {
		t.Fatalf("attempts: want 2, got %d", result.Attempts)
	}
	if calls.Load() != 2 {
		t.Fatalf("server calls: want 2, got %d", calls.Load())
	}
	if elapsed := time.Since(started); elapsed > 2*time.Second {
		t.Fatalf("timeout retry took too long: %s", elapsed)
	}
}

func TestUploadTimeoutExhaustsAttempts(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\ntimeout"))
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
		}
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{
		MaxAttempts: 2,
		RetryDelays: []time.Duration{5 * time.Millisecond},
	})
	req := requestFor(server.URL, "2026/12/16/x.png")
	req.Timeout = 40 * time.Millisecond
	started := time.Now()
	result, err := uploader.Upload(context.Background(), req)
	if err == nil {
		t.Fatal("expected timeout")
	}
	if result.Attempts != 2 {
		t.Fatalf("attempts: want 2, got %d", result.Attempts)
	}
	if calls.Load() != 2 {
		t.Fatalf("server calls: want 2, got %d", calls.Load())
	}
	var typed *Error
	if !errors.As(err, &typed) || !typed.Retryable() {
		t.Fatalf("want retryable timeout error, got %v", err)
	}
	if elapsed := time.Since(started); elapsed > 2*time.Second {
		t.Fatalf("timeout attempts took too long: %s", elapsed)
	}
}

func TestUploadMissingFile(t *testing.T) {
	root := t.TempDir()
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	result, err := testUploader(t, root, Config{}).Upload(context.Background(), requestFor(server.URL, "2026/12/16/missing.png"))
	if !errors.Is(err, ErrNotFound) {
		t.Fatalf("want ErrNotFound, got %v", err)
	}
	if result.Attempts != 0 || calls.Load() != 0 {
		t.Fatalf("missing file must not hit the image bed: attempts=%d calls=%d", result.Attempts, calls.Load())
	}
}

func TestUploadRejectsTraversalBeforeAnyAttempt(t *testing.T) {
	root := t.TempDir()
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	result, err := testUploader(t, root, Config{}).Upload(context.Background(), requestFor(server.URL, "../secret.png"))
	if !errors.Is(err, ErrInvalidRel) {
		t.Fatalf("want ErrInvalidRel, got %v", err)
	}
	if result.Attempts != 0 || calls.Load() != 0 {
		t.Fatalf("traversal must not hit the image bed: attempts=%d calls=%d", result.Attempts, calls.Load())
	}

	// A symlink that lexically looks inside the root but resolves outside it.
	outside := filepath.Join(t.TempDir(), "secret.png")
	if err := os.WriteFile(outside, []byte("secret"), 0o644); err != nil {
		t.Fatalf("write outside: %v", err)
	}
	link := filepath.Join(root, "2026", "12", "16", "escape.png")
	if err := os.MkdirAll(filepath.Dir(link), 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	if err := os.Symlink(outside, link); err != nil {
		t.Skipf("symlink not supported: %v", err)
	}
	if _, err := testUploader(t, root, Config{}).Upload(context.Background(), requestFor(server.URL, "2026/12/16/escape.png")); !errors.Is(err, ErrOutsideRoot) {
		t.Fatalf("symlink escape: want ErrOutsideRoot, got %v", err)
	}
	if calls.Load() != 0 {
		t.Fatalf("symlink escape hit the image bed %d times", calls.Load())
	}
}

func TestUploadTooLarge(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/big.png", make([]byte, 129))
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	result, err := testUploader(t, root, Config{MaxFileBytes: 128}).Upload(context.Background(), requestFor(server.URL, "2026/12/16/big.png"))
	if !errors.Is(err, ErrTooLarge) {
		t.Fatalf("want ErrTooLarge, got %v", err)
	}
	if result.Attempts != 0 || calls.Load() != 0 {
		t.Fatalf("oversized file must not hit the image bed: attempts=%d calls=%d", result.Attempts, calls.Load())
	}
}

func TestUploadInlineUsesDeliveryBytes(t *testing.T) {
	root := t.TempDir()
	original := []byte("\x89PNG\r\n\x1a\noriginal")
	writeTempImage(t, root, "2026/12/16/x.png", original)
	delivery := []byte("RIFF\x00\x00\x00\x00WEBPVP8 delivery-copy")

	captured := make(chan capturedHTTP, 4)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	req := requestFor(server.URL, "2026/12/16/x.png")
	req.Data = delivery
	req.Filename = "x.webp"
	req.ContentType = "image/webp"
	result, err := testUploader(t, root, Config{}).Upload(context.Background(), req)
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if result.Attempts != 1 {
		t.Fatalf("attempts: %d", result.Attempts)
	}
	got := <-captured
	upload := parseMultipartBody(t, got.header.Get("Content-Type"), got.body)
	if string(upload.fileContent) != string(delivery) {
		t.Fatalf("inline bytes not used: %q", upload.fileContent)
	}
	if upload.filename != "x.webp" || upload.nameField != "x.webp" || upload.fileMediaType != "image/webp" {
		t.Fatalf("inline metadata: filename=%q name=%q type=%q", upload.filename, upload.nameField, upload.fileMediaType)
	}
}

func TestUploadInlineStillRequiresLocalAsset(t *testing.T) {
	root := t.TempDir()
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	req := requestFor(server.URL, "2026/12/16/missing.png")
	req.Data = []byte("delivery")
	req.Filename = "missing.webp"
	req.ContentType = "image/webp"
	result, err := testUploader(t, root, Config{}).Upload(context.Background(), req)
	if !errors.Is(err, ErrNotFound) {
		t.Fatalf("want ErrNotFound, got %v", err)
	}
	if result.Attempts != 0 || calls.Load() != 0 {
		t.Fatalf("inline without local asset must not upload: attempts=%d calls=%d", result.Attempts, calls.Load())
	}
}

func TestConcurrentSameRelIsCoalesced(t *testing.T) {
	root := t.TempDir()
	writeTempImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\ndedupe"))
	var calls atomic.Int32
	started := make(chan struct{}, 1)
	release := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) == 1 {
			started <- struct{}{}
		}
		<-release
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{Concurrency: 4})
	req := requestFor(server.URL, "2026/12/16/x.png")
	results := make(chan Result, 3)
	errs := make(chan error, 3)
	var wg sync.WaitGroup
	for i := 0; i < 3; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			result, err := uploader.Upload(context.Background(), req)
			results <- result
			errs <- err
		}()
	}
	select {
	case <-started:
	case <-time.After(3 * time.Second):
		t.Fatal("upload never reached the image bed")
	}
	// Give the two waiters time to attach to the in-flight call.
	time.Sleep(100 * time.Millisecond)
	if got := calls.Load(); got != 1 {
		close(release)
		t.Fatalf("same rel uploaded %d times, want 1", got)
	}
	close(release)
	wg.Wait()
	close(results)
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatalf("coalesced upload error: %v", err)
		}
	}
	count := 0
	for result := range results {
		count++
		if result.URL != "https://image.317ak.com/i/x.png" || result.Attempts != 1 {
			t.Fatalf("coalesced result: %+v", result)
		}
	}
	if count != 3 {
		t.Fatalf("results: got %d", count)
	}
	if got := calls.Load(); got != 1 {
		t.Fatalf("final server calls: want 1, got %d", got)
	}
}

func TestDifferentRelsUploadConcurrently(t *testing.T) {
	root := t.TempDir()
	for _, rel := range []string{"2026/12/16/a.png", "2026/12/16/b.png", "2026/12/16/c.png"} {
		writeTempImage(t, root, rel, []byte("\x89PNG\r\n\x1a\n"+rel))
	}
	var calls atomic.Int32
	started := make(chan struct{}, 3)
	release := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		started <- struct{}{}
		<-release
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{Concurrency: 4})
	rels := []string{"2026/12/16/a.png", "2026/12/16/b.png", "2026/12/16/c.png"}
	var wg sync.WaitGroup
	errs := make(chan error, len(rels))
	for _, rel := range rels {
		wg.Add(1)
		go func(rel string) {
			defer wg.Done()
			_, err := uploader.Upload(context.Background(), requestFor(server.URL, rel))
			errs <- err
		}(rel)
	}
	for i := 0; i < len(rels); i++ {
		select {
		case <-started:
		case <-time.After(3 * time.Second):
			t.Fatalf("only %d distinct uploads reached the image bed", i)
		}
	}
	if got := calls.Load(); got != int32(len(rels)) {
		t.Fatalf("distinct rels coalesced unexpectedly: calls=%d", got)
	}
	close(release)
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatalf("upload error: %v", err)
		}
	}
}

func TestUploadConcurrencyLimit(t *testing.T) {
	root := t.TempDir()
	rels := make([]string, 6)
	for i := range rels {
		rels[i] = "2026/12/16/img" + string(rune('a'+i)) + ".png"
		writeTempImage(t, root, rels[i], []byte("\x89PNG\r\n\x1a\nconcurrency"))
	}
	var calls atomic.Int32
	var active atomic.Int32
	var maximum atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		current := active.Add(1)
		for {
			previous := maximum.Load()
			if current <= previous || maximum.CompareAndSwap(previous, current) {
				break
			}
		}
		time.Sleep(30 * time.Millisecond)
		active.Add(-1)
		_, _ = w.Write([]byte(testSuccessBody))
	}))
	defer server.Close()

	uploader := testUploader(t, root, Config{Concurrency: 2})
	var wg sync.WaitGroup
	errs := make(chan error, len(rels))
	for _, rel := range rels {
		wg.Add(1)
		go func(rel string) {
			defer wg.Done()
			_, err := uploader.Upload(context.Background(), requestFor(server.URL, rel))
			errs <- err
		}(rel)
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatalf("upload error: %v", err)
		}
	}
	if got := calls.Load(); got != int32(len(rels)) {
		t.Fatalf("calls: want %d, got %d", len(rels), got)
	}
	if peak := maximum.Load(); peak > 2 {
		t.Fatalf("concurrency limit exceeded: peak=%d", peak)
	} else if peak < 1 {
		t.Fatalf("no uploads observed: peak=%d", peak)
	}
}

func TestResolveTimeoutAndTotalBudget(t *testing.T) {
	uploader := NewUploader(Config{Root: t.TempDir()})
	if got := uploader.ResolveTimeout(0); got != 300*time.Second {
		t.Fatalf("default timeout: got %s", got)
	}
	if got := uploader.ResolveTimeout(700 * time.Second); got != 600*time.Second {
		t.Fatalf("max timeout: got %s", got)
	}
	if got := uploader.ResolveTimeout(10 * time.Millisecond); got != time.Second {
		t.Fatalf("min timeout: got %s", got)
	}
	// 4 attempts * 300s + (1s+3s+8s) + 5s slack.
	if got, want := uploader.TotalBudget(300*time.Second), 1217*time.Second; got != want {
		t.Fatalf("total budget: got %s want %s", got, want)
	}
	if got := uploader.Config().OpsTimeout; got != 60*time.Second {
		t.Fatalf("default ops timeout: got %s", got)
	}
}

func TestConfigFromEnv(t *testing.T) {
	root := t.TempDir()
	t.Setenv("IMAGEBED_LOCAL_ROOT", root)
	t.Setenv("IMAGEBED_UPLOAD_CONCURRENCY", "7")
	t.Setenv("IMAGEBED_UPLOAD_MAX_ATTEMPTS", "2")
	t.Setenv("IMAGEBED_UPLOAD_RETRY_DELAYS_MS", "10, 20, 30")
	t.Setenv("IMAGEBED_MAX_BYTES", "12345")
	t.Setenv("IMAGEBED_UPLOAD_TIMEOUT_SECS", "45")
	t.Setenv("IMAGEBED_OPS_TIMEOUT_SECS", "35")

	cfg := ConfigFromEnv()
	if cfg.Root != root {
		t.Fatalf("root: got %q", cfg.Root)
	}
	if cfg.Concurrency != 7 || cfg.MaxAttempts != 2 {
		t.Fatalf("concurrency/attempts: %+v", cfg)
	}
	if len(cfg.RetryDelays) != 3 || cfg.RetryDelays[0] != 10*time.Millisecond || cfg.RetryDelays[2] != 30*time.Millisecond {
		t.Fatalf("retry delays: %+v", cfg.RetryDelays)
	}
	if cfg.MaxFileBytes != 12345 {
		t.Fatalf("max bytes: %d", cfg.MaxFileBytes)
	}
	if cfg.DefaultTimeout != 45*time.Second {
		t.Fatalf("default timeout: %s", cfg.DefaultTimeout)
	}
	if cfg.OpsTimeout != 35*time.Second {
		t.Fatalf("ops timeout: %s", cfg.OpsTimeout)
	}

	// Invalid values fall back to defaults instead of failing startup.
	t.Setenv("IMAGEBED_UPLOAD_CONCURRENCY", "nope")
	t.Setenv("IMAGEBED_UPLOAD_MAX_ATTEMPTS", "-1")
	t.Setenv("IMAGEBED_UPLOAD_RETRY_DELAYS_MS", "bad,values")
	t.Setenv("IMAGEBED_MAX_BYTES", "abc")
	t.Setenv("IMAGEBED_UPLOAD_TIMEOUT_SECS", "9999")
	t.Setenv("IMAGEBED_OPS_TIMEOUT_SECS", "nope")
	fallback := ConfigFromEnv()
	if fallback.Concurrency != DefaultConcurrency {
		t.Fatalf("fallback concurrency: %d", fallback.Concurrency)
	}
	if fallback.MaxAttempts != 1 {
		t.Fatalf("negative attempts should clamp to 1, got %d", fallback.MaxAttempts)
	}
	if len(fallback.RetryDelays) != len(DefaultRetryDelays) || fallback.RetryDelays[0] != DefaultRetryDelays[0] {
		t.Fatalf("fallback retry delays: %+v", fallback.RetryDelays)
	}
	if fallback.MaxFileBytes != DefaultMaxFileBytes {
		t.Fatalf("fallback max bytes: %d", fallback.MaxFileBytes)
	}
	if fallback.DefaultTimeout != 600*time.Second {
		t.Fatalf("timeout should clamp to 600s, got %s", fallback.DefaultTimeout)
	}
	if fallback.OpsTimeout != 60*time.Second {
		t.Fatalf("fallback ops timeout: %s", fallback.OpsTimeout)
	}

	t.Setenv("IMAGEBED_OPS_TIMEOUT_SECS", "9999")
	if got := ConfigFromEnv().OpsTimeout; got != 300*time.Second {
		t.Fatalf("ops timeout should clamp to 300s, got %s", got)
	}
}

func TestMaxBodyBytes(t *testing.T) {
	uploader := NewUploader(Config{Root: t.TempDir(), MaxFileBytes: 1024})
	if got, want := uploader.MaxBodyBytes(), int64(1024*4/3+128*1024); got != want {
		t.Fatalf("max body bytes: got %d want %d", got, want)
	}
}

func TestConfigCopyDoesNotAliasRetryDelays(t *testing.T) {
	uploader := NewUploader(Config{Root: t.TempDir(), RetryDelays: []time.Duration{time.Second}})
	cfg := uploader.Config()
	cfg.RetryDelays[0] = 99 * time.Second
	if got := uploader.Config().RetryDelays[0]; got != time.Second {
		t.Fatalf("config copy mutated uploader: %s", got)
	}
}
