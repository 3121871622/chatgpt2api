package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/imagebed"
	"github.com/3121871622/chatgpt2api/gateway/internal/scheduler"
)

const imagebedSuccessBody = `{"code":0,"data":{"id":"img-1","url":"https://image.317ak.com/GPT/uploads/2026/12/16/x.png","path":"2026/12/16/x.png","mime":"image/png","size":12,"width":2,"height":2,"thumb_url":"https://image.317ak.com/GPT/thumbs/x.png"}}`

func imagebedTestMux(t *testing.T, cfg imagebed.Config) http.Handler {
	t.Helper()
	if cfg.Root == "" {
		cfg.Root = t.TempDir()
	}
	if cfg.Client == nil {
		cfg.Client = imagebed.NewClient()
	}
	if cfg.Concurrency == 0 {
		cfg.Concurrency = 4
	}
	if cfg.MaxAttempts == 0 {
		cfg.MaxAttempts = 3
	}
	if len(cfg.RetryDelays) == 0 {
		cfg.RetryDelays = []time.Duration{2 * time.Millisecond, 3 * time.Millisecond, 4 * time.Millisecond}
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
	uploader := imagebed.NewUploader(cfg)
	s := &server{ix: scheduler.NewIndex(32), token: testToken, imagebed: uploader}
	return newMux(s)
}

func writeLocalImage(t *testing.T, root, rel string, data []byte) {
	t.Helper()
	target := filepath.Join(root, filepath.FromSlash(rel))
	if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	if err := os.WriteFile(target, data, 0o644); err != nil {
		t.Fatalf("write image: %v", err)
	}
}

func postImagebed(h http.Handler, body, token string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(http.MethodPost, "/v1/imagebed/upload", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	if token != "" {
		req.Header.Set("X-Gateway-Token", token)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func getImagebedHealth(h http.Handler, query, token string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(http.MethodGet, "/v1/imagebed/health?"+query, nil)
	if token != "" {
		req.Header.Set("X-Gateway-Token", token)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

type imagebedUploadJSON struct {
	OK        bool   `json:"ok"`
	URL       string `json:"url"`
	Rel       string `json:"rel"`
	Attempts  int    `json:"attempts"`
	ElapsedMs int64  `json:"elapsed_ms"`
	ID        string `json:"id"`
	Path      string `json:"path"`
	ThumbURL  string `json:"thumb_url"`
	MIME      string `json:"mime"`
	Size      int64  `json:"size"`
	Width     int    `json:"width"`
	Height    int    `json:"height"`
	Error     string `json:"error"`
}

func decodeUploadJSON(t *testing.T, rec *httptest.ResponseRecorder) imagebedUploadJSON {
	t.Helper()
	var got imagebedUploadJSON
	if err := json.Unmarshal(rec.Body.Bytes(), &got); err != nil {
		t.Fatalf("decode response %q: %v", rec.Body.String(), err)
	}
	return got
}

func TestImagebedUploadRequiresGatewayToken(t *testing.T) {
	h := imagebedTestMux(t, imagebed.Config{})
	for name, token := range map[string]string{
		"missing": "",
		"wrong":   "wrong-token-value-xxxx",
	} {
		rec := postImagebed(h, `{}`, token)
		if rec.Code != http.StatusUnauthorized {
			t.Fatalf("%s token: want 401, got %d body=%s", name, rec.Code, rec.Body.String())
		}
		got := decodeUploadJSON(t, rec)
		if got.OK || got.Error != "unauthorized" {
			t.Fatalf("%s token body: %+v", name, got)
		}
		if strings.Contains(rec.Body.String(), testToken) {
			t.Fatalf("%s token: response leaks gateway token", name)
		}
	}
}

func TestImagebedUploadEndToEnd(t *testing.T) {
	root := t.TempDir()
	payload := []byte("\x89PNG\r\n\x1a\ngateway-handler")
	writeLocalImage(t, root, "2026/12/16/x.png", payload)

	type capturedRequest struct {
		header http.Header
		body   []byte
		path   string
		query  string
	}
	captured := make(chan capturedRequest, 2)
	imagebedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		captured <- capturedRequest{header: r.Header.Clone(), body: body, path: r.URL.Path, query: r.URL.RawQuery}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(imagebedSuccessBody))
	}))
	defer imagebedServer.Close()

	h := imagebedTestMux(t, imagebed.Config{Root: root})
	body, _ := json.Marshal(map[string]any{
		"rel":          "2026/12/16/x.png",
		"base_url":     imagebedServer.URL,
		"api_path":     "/GPT/api.php",
		"token":        "imagebed-secret",
		"timeout_secs": 5,
	})
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusOK {
		t.Fatalf("status: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}
	if ct := rec.Header().Get("Content-Type"); ct != "application/json" {
		t.Fatalf("content type: %q", ct)
	}
	got := decodeUploadJSON(t, rec)
	if !got.OK || got.URL != "https://image.317ak.com/GPT/uploads/2026/12/16/x.png" {
		t.Fatalf("response: %+v", got)
	}
	if got.Rel != "2026/12/16/x.png" || got.Attempts != 1 || got.ElapsedMs < 0 {
		t.Fatalf("response envelope: %+v", got)
	}
	if got.ID != "img-1" || got.Path != "2026/12/16/x.png" || got.ThumbURL != "https://image.317ak.com/GPT/thumbs/x.png" {
		t.Fatalf("normalized metadata: %+v", got)
	}
	if got.MIME != "image/png" || got.Size != 12 || got.Width != 2 || got.Height != 2 {
		t.Fatalf("normalized media: %+v", got)
	}

	request := <-captured
	if request.path != "/GPT/api.php" || request.query != "action=upload" {
		t.Fatalf("imagebed target: %s?%s", request.path, request.query)
	}
	if request.header.Get("X-Api-Token") != "imagebed-secret" {
		t.Fatalf("imagebed token: %q", request.header.Get("X-Api-Token"))
	}
	if !strings.Contains(string(request.body), string(payload)) {
		t.Fatal("multipart body does not contain the local file bytes")
	}
}

func TestImagebedUploadRetries5xxThenSucceeds(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nretry"))
	var calls atomic.Int32
	imagebedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) == 1 {
			w.WriteHeader(http.StatusBadGateway)
			_, _ = w.Write([]byte("temporary"))
			return
		}
		_, _ = w.Write([]byte(imagebedSuccessBody))
	}))
	defer imagebedServer.Close()

	h := imagebedTestMux(t, imagebed.Config{
		Root:        root,
		MaxAttempts: 3,
		RetryDelays: []time.Duration{2 * time.Millisecond, 4 * time.Millisecond},
	})
	body, _ := json.Marshal(map[string]any{
		"rel":      "2026/12/16/x.png",
		"base_url": imagebedServer.URL,
		"token":    "imagebed-secret",
	})
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusOK {
		t.Fatalf("status: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}
	got := decodeUploadJSON(t, rec)
	if !got.OK || got.Attempts != 2 {
		t.Fatalf("retry response: %+v", got)
	}
	if calls.Load() != 2 {
		t.Fatalf("imagebed calls: want 2, got %d", calls.Load())
	}
}

func TestImagebedUploadUpstream4xxBecomes502(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nfail"))
	var calls atomic.Int32
	imagebedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte("bad token"))
	}))
	defer imagebedServer.Close()

	h := imagebedTestMux(t, imagebed.Config{Root: root})
	body, _ := json.Marshal(map[string]any{"rel": "2026/12/16/x.png", "base_url": imagebedServer.URL, "token": "t"})
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusBadGateway {
		t.Fatalf("status: want 502, got %d body=%s", rec.Code, rec.Body.String())
	}
	got := decodeUploadJSON(t, rec)
	if got.OK || got.Attempts != 1 || !strings.Contains(got.Error, "403") {
		t.Fatalf("error response: %+v", got)
	}
	if calls.Load() != 1 {
		t.Fatalf("4xx must not be retried: calls=%d", calls.Load())
	}
}

func TestImagebedUploadMissingLocalFileIs404(t *testing.T) {
	root := t.TempDir()
	h := imagebedTestMux(t, imagebed.Config{Root: root})
	body, _ := json.Marshal(map[string]any{
		"rel":      "2026/12/16/missing.png",
		"base_url": "https://image.317ak.com",
		"token":    "t",
	})
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusNotFound {
		t.Fatalf("status: want 404, got %d body=%s", rec.Code, rec.Body.String())
	}
	got := decodeUploadJSON(t, rec)
	if got.OK || got.Attempts != 0 || got.Error == "" {
		t.Fatalf("missing-file response: %+v", got)
	}
}

func TestImagebedUploadRejectsPathTraversal(t *testing.T) {
	root := t.TempDir()
	h := imagebedTestMux(t, imagebed.Config{Root: root})
	for _, rel := range []string{"../secret.png", "/etc/passwd.png", `2026\12\x.png`} {
		body, _ := json.Marshal(map[string]any{
			"rel":      rel,
			"base_url": "https://image.317ak.com",
			"token":    "t",
		})
		rec := postImagebed(h, string(body), testToken)
		if rec.Code != http.StatusBadRequest {
			t.Fatalf("rel %q: want 400, got %d body=%s", rel, rec.Code, rec.Body.String())
		}
		got := decodeUploadJSON(t, rec)
		if got.OK || got.Attempts != 0 {
			t.Fatalf("rel %q: %+v", rel, got)
		}
	}
}

func TestImagebedUploadBadJSONAndBadBaseURL(t *testing.T) {
	h := imagebedTestMux(t, imagebed.Config{})
	if rec := postImagebed(h, `{not json`, testToken); rec.Code != http.StatusBadRequest {
		t.Fatalf("bad json: want 400, got %d", rec.Code)
	}
	body, _ := json.Marshal(map[string]any{
		"rel":      "2026/12/16/x.png",
		"base_url": "ftp://image.317ak.com",
		"token":    "t",
	})
	if rec := postImagebed(h, string(body), testToken); rec.Code != http.StatusBadRequest {
		t.Fatalf("bad base_url: want 400, got %d body=%s", rec.Code, rec.Body.String())
	}
}

func TestImagebedUploadInlineDeliveryCopy(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\noriginal"))
	delivery := []byte("RIFF\x00\x00\x00\x00WEBPVP8 delivery")

	captured := make(chan []byte, 2)
	imagebedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		captured <- body
		_, _ = w.Write([]byte(imagebedSuccessBody))
	}))
	defer imagebedServer.Close()

	h := imagebedTestMux(t, imagebed.Config{Root: root})
	body, _ := json.Marshal(map[string]any{
		"rel":          "2026/12/16/x.png",
		"base_url":     imagebedServer.URL,
		"token":        "imagebed-secret",
		"content_b64":  base64.StdEncoding.EncodeToString(delivery),
		"filename":     "x.webp",
		"content_type": "image/webp",
	})
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusOK {
		t.Fatalf("status: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}
	uploaded := <-captured
	text := string(uploaded)
	if !strings.Contains(text, string(delivery)) {
		t.Fatal("multipart body does not contain the inline delivery copy")
	}
	if strings.Contains(text, "original") {
		t.Fatal("inline mode must not upload the local original")
	}
	if !strings.Contains(text, `filename="x.webp"`) || !strings.Contains(text, "Content-Type: image/webp") {
		t.Fatalf("inline metadata missing from multipart: %s", text)
	}
}

func TestImagebedUploadInlineTooLarge(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG"))
	h := imagebedTestMux(t, imagebed.Config{Root: root, MaxFileBytes: 64})
	body, _ := json.Marshal(map[string]any{
		"rel":          "2026/12/16/x.png",
		"base_url":     "https://image.317ak.com",
		"token":        "t",
		"content_b64":  base64.StdEncoding.EncodeToString(make([]byte, 100)),
		"filename":     "x.webp",
		"content_type": "image/webp",
	})
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("status: want 413, got %d body=%s", rec.Code, rec.Body.String())
	}
	got := decodeUploadJSON(t, rec)
	if got.OK || got.Attempts != 0 {
		t.Fatalf("inline too large: %+v", got)
	}
}

func TestImagebedUploadTimeoutReturns504(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\nslow"))
	imagebedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
		}
	}))
	defer imagebedServer.Close()

	h := imagebedTestMux(t, imagebed.Config{
		Root:           root,
		MaxAttempts:    1,
		DefaultTimeout: 60 * time.Millisecond,
	})
	body, _ := json.Marshal(map[string]any{
		"rel":          "2026/12/16/x.png",
		"base_url":     imagebedServer.URL,
		"token":        "imagebed-secret",
		"timeout_secs": 0.06,
	})
	started := time.Now()
	rec := postImagebed(h, string(body), testToken)
	if rec.Code != http.StatusGatewayTimeout {
		t.Fatalf("status: want 504, got %d body=%s", rec.Code, rec.Body.String())
	}
	got := decodeUploadJSON(t, rec)
	if got.OK || got.Attempts != 1 {
		t.Fatalf("timeout response: %+v", got)
	}
	if elapsed := time.Since(started); elapsed > 2*time.Second {
		t.Fatalf("timeout response took too long: %s", elapsed)
	}
}

func TestImagebedUploadClientCancelStopsImagebedRequest(t *testing.T) {
	root := t.TempDir()
	writeLocalImage(t, root, "2026/12/16/x.png", []byte("\x89PNG\r\n\x1a\ncancel"))
	started := make(chan struct{}, 1)
	canceled := make(chan struct{}, 1)
	imagebedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case started <- struct{}{}:
		default:
		}
		select {
		case <-r.Context().Done():
			select {
			case canceled <- struct{}{}:
			default:
			}
		case <-time.After(5 * time.Second):
		}
	}))
	defer imagebedServer.Close()

	uploader := imagebed.NewUploader(imagebed.Config{
		Root:           root,
		Client:         imagebed.NewClient(),
		MaxAttempts:    3,
		DefaultTimeout: 5 * time.Second,
		MinTimeout:     20 * time.Millisecond,
		MaxTimeout:     5 * time.Second,
	})
	gatewayServer := httptest.NewServer(newMux(&server{
		ix:       scheduler.NewIndex(32),
		token:    testToken,
		imagebed: uploader,
	}))
	defer gatewayServer.Close()

	body, _ := json.Marshal(map[string]any{
		"rel":      "2026/12/16/x.png",
		"base_url": imagebedServer.URL,
		"token":    "imagebed-secret",
	})
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Millisecond)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, gatewayServer.URL+"/v1/imagebed/upload", bytes.NewReader(body))
	if err != nil {
		t.Fatalf("build request: %v", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Gateway-Token", testToken)
	if _, err := http.DefaultClient.Do(req); err == nil {
		t.Fatal("expected the canceled gateway call to fail")
	}

	select {
	case <-started:
	case <-time.After(3 * time.Second):
		t.Fatal("upload never reached the image bed")
	}
	select {
	case <-canceled:
	case <-time.After(3 * time.Second):
		t.Fatal("gateway did not cancel the image-bed request after the caller disconnected")
	}
}

func TestImagebedHealth(t *testing.T) {
	healthServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("action") != "health" {
			t.Errorf("health action: %q", r.URL.RawQuery)
		}
		_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true,"php":"8.2.20","formats":"jpg,png,webp,gif"}}`))
	}))
	defer healthServer.Close()

	h := imagebedTestMux(t, imagebed.Config{})
	query := "base_url=" + healthServer.URL + "&api_path=/GPT/api.php"
	rec := getImagebedHealth(h, query, testToken)
	if rec.Code != http.StatusOK {
		t.Fatalf("status: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}
	var got struct {
		OK     bool `json:"ok"`
		Health struct {
			OK              bool     `json:"ok"`
			StorageWritable bool     `json:"storage_writable"`
			PHP             string   `json:"php"`
			Formats         []string `json:"formats"`
		} `json:"health"`
		ElapsedMs int64 `json:"elapsed_ms"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &got); err != nil {
		t.Fatalf("decode health: %v body=%s", err, rec.Body.String())
	}
	if !got.OK || !got.Health.OK || !got.Health.StorageWritable || got.Health.PHP != "8.2.20" {
		t.Fatalf("health response: %+v", got)
	}
	if strings.Join(got.Health.Formats, ",") != "jpg,png,webp,gif" {
		t.Fatalf("formats: %+v", got.Health.Formats)
	}
	if rec := getImagebedHealth(h, query, ""); rec.Code != http.StatusUnauthorized {
		t.Fatalf("health without token: want 401, got %d", rec.Code)
	}
	if rec := getImagebedHealth(h, "", testToken); rec.Code != http.StatusBadRequest {
		t.Fatalf("health without base_url: want 400, got %d body=%s", rec.Code, rec.Body.String())
	}
}
