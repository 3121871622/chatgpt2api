package imagebed

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestUploadSendsMultipartContract(t *testing.T) {
	root := t.TempDir()
	payload := []byte("\x89PNG\r\n\x1a\noriginal-image-bytes")
	file := writeTempImage(t, root, "2026/12/16/x.png", payload)

	captured := make(chan capturedHTTP, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(uploadEnvelope(t, defaultUploadData()))
	}))
	defer server.Close()

	result, err := NewClient().Upload(context.Background(), UploadInput{
		BaseURL:  server.URL,
		APIPath:  "/GPT/api.php",
		Token:    "imagebed-secret-token",
		Filename: "x.png",
		MIME:     "image/png",
		FilePath: file,
	})
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if result.URL != "https://image.317ak.com/GPT/uploads/2026/12/16/x.png" {
		t.Fatalf("url: got %q", result.URL)
	}
	if result.ID != "img-1" || result.Path != "2026/12/16/x.png" {
		t.Fatalf("normalized identity: %+v", result)
	}
	if result.ThumbURL != "https://image.317ak.com/GPT/thumbs/x.png" {
		t.Fatalf("thumb_url: got %q", result.ThumbURL)
	}
	if result.MIME != "image/png" || result.Size != 12 || result.Width != 2 || result.Height != 2 {
		t.Fatalf("normalized metadata: %+v", result)
	}

	got := <-captured
	if got.method != http.MethodPost {
		t.Fatalf("method: want POST, got %s", got.method)
	}
	if got.path != "/GPT/api.php" || got.rawQuery != "action=upload" {
		t.Fatalf("target: got path=%q query=%q", got.path, got.rawQuery)
	}
	if token := got.header.Get("X-Api-Token"); token != "imagebed-secret-token" {
		t.Fatalf("X-Api-Token: got %q", token)
	}
	if ua := got.header.Get("User-Agent"); ua != UserAgent {
		t.Fatalf("User-Agent: got %q", ua)
	}
	if accept := got.header.Get("Accept"); accept != "application/json" {
		t.Fatalf("Accept: got %q", accept)
	}
	upload := parseMultipartBody(t, got.header.Get("Content-Type"), got.body)
	if upload.fileParts != 1 || upload.nameParts != 1 {
		t.Fatalf("multipart fields: file=%d name=%d", upload.fileParts, upload.nameParts)
	}
	if upload.filename != "x.png" {
		t.Fatalf("filename: got %q", upload.filename)
	}
	if upload.fileMediaType != "image/png" {
		t.Fatalf("part content type: got %q", upload.fileMediaType)
	}
	if string(upload.fileContent) != string(payload) {
		t.Fatalf("file bytes: got %q", upload.fileContent)
	}
	if upload.nameField != "x.png" {
		t.Fatalf("name field: got %q", upload.nameField)
	}
}

func TestUploadBuildsPublicURLFromPath(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write(uploadEnvelope(t, map[string]any{
			"id":   "img-9",
			"path": "2026/12/11/b c+d@e.png",
			"mime": "image/png",
			"size": "4",
		}))
	}))
	defer server.Close()

	result, err := NewClient().Upload(context.Background(), UploadInput{
		BaseURL:    server.URL,
		APIPath:    "/GPT/api.php",
		Token:      "token",
		PublicBase: "https://cdn.example.com",
		Filename:   "b.png",
		MIME:       "image/png",
		Data:       []byte("\x89PNG"),
	})
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	// Percent-encoding must match Python's quote(path, safe="/"): '+' and '@'
	// are escaped, unlike Go's URL.EscapedPath default.
	if result.URL != "https://cdn.example.com/2026/12/11/b%20c%2Bd%40e.png" {
		t.Fatalf("public url: got %q", result.URL)
	}
	if result.Size != 4 {
		t.Fatalf("numeric string size: got %d", result.Size)
	}
}

func TestUploadFallsBackToBaseURLForPublicURL(t *testing.T) {
	var base string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write(uploadEnvelope(t, map[string]any{"id": "img-2", "path": "2026/12/16/y.png"}))
	}))
	defer server.Close()
	base = server.URL

	result, err := NewClient().Upload(context.Background(), UploadInput{
		BaseURL:  base,
		APIPath:  "/GPT/api.php",
		Token:    "token",
		Filename: "y.png",
		MIME:     "image/png",
		Data:     []byte("\x89PNG"),
	})
	if err != nil {
		t.Fatalf("upload: %v", err)
	}
	if result.URL != base+"/2026/12/16/y.png" {
		t.Fatalf("public url: got %q", result.URL)
	}
}

func TestUploadHTTPErrorClassification(t *testing.T) {
	for _, status := range []int{400, 403, 404, 413, 429, 500, 502, 503} {
		status := status
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(status)
			_, _ = w.Write([]byte("upstream says no"))
		}))
		_, err := NewClient().Upload(context.Background(), UploadInput{
			BaseURL:  server.URL,
			APIPath:  "/GPT/api.php",
			Token:    "token",
			Filename: "x.png",
			MIME:     "image/png",
			Data:     []byte("\x89PNG"),
		})
		server.Close()
		if err == nil {
			t.Fatalf("status %d: expected error", status)
		}
		var typed *Error
		if !errors.As(err, &typed) {
			t.Fatalf("status %d: want *Error, got %T", status, err)
		}
		if typed.Kind != KindHTTPStatus || typed.StatusCode != status {
			t.Fatalf("status %d: got kind=%v code=%d", status, typed.Kind, typed.StatusCode)
		}
		if typed.Retryable() != (status >= 500) {
			t.Fatalf("status %d: retryable=%v", status, typed.Retryable())
		}
		if !strings.Contains(typed.Error(), "HTTP") || !strings.Contains(typed.Error(), "upstream says no") {
			t.Fatalf("status %d: message %q", status, typed.Error())
		}
	}
}

func TestUploadBusinessErrorIsNotRetryable(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"code":1,"message":"令牌错误"}`))
	}))
	defer server.Close()

	_, err := NewClient().Upload(context.Background(), UploadInput{
		BaseURL:  server.URL,
		APIPath:  "/GPT/api.php",
		Token:    "token",
		Filename: "x.png",
		MIME:     "image/png",
		Data:     []byte("\x89PNG"),
	})
	if err == nil {
		t.Fatal("expected an error")
	}
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindBusiness {
		t.Fatalf("want business error, got %v", err)
	}
	if typed.Retryable() {
		t.Fatal("business errors must not be retried")
	}
	if !strings.Contains(typed.Error(), "令牌错误") {
		t.Fatalf("message: %q", typed.Error())
	}
}

func TestUploadBadJSONIsProtocolError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("<html>not json</html>"))
	}))
	defer server.Close()

	_, err := NewClient().Upload(context.Background(), UploadInput{
		BaseURL:  server.URL,
		APIPath:  "/GPT/api.php",
		Token:    "token",
		Filename: "x.png",
		MIME:     "image/png",
		Data:     []byte("\x89PNG"),
	})
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindProtocol {
		t.Fatalf("want protocol error, got %v", err)
	}
	if typed.Retryable() {
		t.Fatal("bad JSON must not be retried")
	}
	if !strings.Contains(typed.Error(), "non-JSON") {
		t.Fatalf("message: %q", typed.Error())
	}
}

func TestUploadMissingPublicURLIsProtocolError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write(uploadEnvelope(t, map[string]any{"id": "img-1"}))
	}))
	defer server.Close()

	_, err := NewClient().Upload(context.Background(), UploadInput{
		BaseURL:  server.URL,
		APIPath:  "/GPT/api.php",
		Token:    "token",
		Filename: "x.png",
		MIME:     "image/png",
		Data:     []byte("\x89PNG"),
	})
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindProtocol {
		t.Fatalf("want protocol error, got %v", err)
	}
	if !strings.Contains(typed.Error(), "public URL") {
		t.Fatalf("message: %q", typed.Error())
	}
}

func TestUploadTimeoutIsRetryableTimeoutError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Drain the body so net/http starts its background read and cancels
		// r.Context() as soon as the client closes the connection on timeout.
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
		}
	}))
	defer server.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 80*time.Millisecond)
	defer cancel()
	started := time.Now()
	_, err := NewClient().Upload(ctx, UploadInput{
		BaseURL:  server.URL,
		APIPath:  "/GPT/api.php",
		Token:    "token",
		Filename: "x.png",
		MIME:     "image/png",
		Data:     []byte("\x89PNG"),
	})
	if err == nil {
		t.Fatal("expected a timeout error")
	}
	var typed *Error
	if !errors.As(err, &typed) || typed.Kind != KindTimeout {
		t.Fatalf("want timeout error, got %v", err)
	}
	if !typed.Retryable() {
		t.Fatal("timeouts must be retryable")
	}
	if elapsed := time.Since(started); elapsed > time.Second {
		t.Fatalf("timeout did not abort the request promptly: %s", elapsed)
	}
}

func TestUploadRejectsInvalidInput(t *testing.T) {
	cases := []struct {
		name  string
		input UploadInput
	}{
		{
			name:  "missing token",
			input: UploadInput{BaseURL: "https://image.317ak.com", APIPath: "/GPT/api.php", Filename: "x.png", MIME: "image/png", Data: []byte("x")},
		},
		{
			name:  "ftp base",
			input: UploadInput{BaseURL: "ftp://image.317ak.com", APIPath: "/GPT/api.php", Token: "t", Filename: "x.png", MIME: "image/png", Data: []byte("x")},
		},
		{
			name:  "query in api path",
			input: UploadInput{BaseURL: "https://image.317ak.com", APIPath: "/GPT/api.php?x=1", Token: "t", Filename: "x.png", MIME: "image/png", Data: []byte("x")},
		},
		{
			name:  "non image content type",
			input: UploadInput{BaseURL: "https://image.317ak.com", APIPath: "/GPT/api.php", Token: "t", Filename: "x.png", MIME: "text/html", Data: []byte("x")},
		},
		{
			name:  "empty payload",
			input: UploadInput{BaseURL: "https://image.317ak.com", APIPath: "/GPT/api.php", Token: "t", Filename: "x.png", MIME: "image/png"},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := NewClient().Upload(context.Background(), tc.input); err == nil {
				t.Fatal("expected validation error")
			}
		})
	}
}

func TestNormalizeTarget(t *testing.T) {
	target, err := NormalizeTarget("https://image.317ak.com/", "", "secret", "")
	if err != nil {
		t.Fatalf("valid target: %v", err)
	}
	if target.BaseURL != "https://image.317ak.com" {
		t.Fatalf("base url: %q", target.BaseURL)
	}
	if target.APIPath != "/GPT/api.php" {
		t.Fatalf("api path default: %q", target.APIPath)
	}
	if target.PublicBase != "" {
		t.Fatalf("public base: %q", target.PublicBase)
	}

	target, err = NormalizeTarget("https://image.317ak.com", "GPT/api.php", "secret", "https://cdn.example.com/")
	if err != nil {
		t.Fatalf("valid target: %v", err)
	}
	if target.APIPath != "/GPT/api.php" || target.PublicBase != "https://cdn.example.com" {
		t.Fatalf("normalized: %+v", target)
	}

	for name, args := range map[string][4]string{
		"missing base":       {"", "/GPT/api.php", "secret", ""},
		"ftp base":           {"ftp://host", "/GPT/api.php", "secret", ""},
		"no host":            {"https://", "/GPT/api.php", "secret", ""},
		"missing token":      {"https://host", "/GPT/api.php", "", ""},
		"bad public base":    {"https://host", "/GPT/api.php", "secret", "file:///tmp"},
		"api path with ?":    {"https://host", "/GPT/api.php?a=b", "secret", ""},
		"api path backslash": {"https://host", `\GPT\api.php`, "secret", ""},
	} {
		t.Run(name, func(t *testing.T) {
			_, err := NormalizeTarget(args[0], args[1], args[2], args[3])
			if err == nil {
				t.Fatal("expected error")
			}
			if strings.Contains(err.Error(), "secret") {
				t.Fatalf("token leaked in error: %v", err)
			}
		})
	}
}

func TestHealth(t *testing.T) {
	captured := make(chan capturedHTTP, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		_, _ = w.Write([]byte(`{"code":0,"data":{"ok":true,"storage_writable":true,"php":"8.2.20","formats":"jpg,png,webp,gif"}}`))
	}))
	defer server.Close()

	health, err := NewClient().Health(context.Background(), server.URL, "/GPT/api.php", "")
	if err != nil {
		t.Fatalf("health: %v", err)
	}
	if !health.OK || !health.StorageWritable || health.PHP != "8.2.20" {
		t.Fatalf("health: %+v", health)
	}
	if strings.Join(health.Formats, ",") != "jpg,png,webp,gif" {
		t.Fatalf("formats: %+v", health.Formats)
	}
	got := <-captured
	if got.method != http.MethodGet || got.path != "/GPT/api.php" || got.rawQuery != "action=health" {
		t.Fatalf("health request: %s %s?%s", got.method, got.path, got.rawQuery)
	}
	if token := got.header.Get("X-Api-Token"); token != "" {
		t.Fatalf("health must not send a token by default, got %q", token)
	}
}

func TestHealthKeepsOptionalTokenHeader(t *testing.T) {
	captured := make(chan capturedHTTP, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		captured <- captureHTTP(r)
		_, _ = w.Write([]byte(`{"code":0,"data":{"ok":1,"storage":"1","formats":["png","webp"]}}`))
	}))
	defer server.Close()

	health, err := NewClient().Health(context.Background(), server.URL, "/GPT/api.php", "tok")
	if err != nil {
		t.Fatalf("health: %v", err)
	}
	if !health.OK || !health.StorageWritable {
		t.Fatalf("health bool coercion: %+v", health)
	}
	if strings.Join(health.Formats, ",") != "png,webp" {
		t.Fatalf("formats list: %+v", health.Formats)
	}
	if got := <-captured; got.header.Get("X-Api-Token") != "tok" {
		t.Fatalf("optional token header: got %q", got.header.Get("X-Api-Token"))
	}
}

// TestNewClientDisablesHTTP2 guards the 2026-12-16 traffic-ramp incident:
// concurrent large uploads multiplexed on Go's single HTTP/2 connection to
// nginx crawled at 150-320s and starved the watchdog health probe, while fresh
// HTTP/1.1 connections completed the same upload in ~4s.  The transport must
// keep HTTP/2 off so uploads get independent pooled connections.
func TestNewClientDisablesHTTP2ForUploadIsolation(t *testing.T) {
	client := NewClient()
	tr, ok := client.HTTPClient.Transport.(*http.Transport)
	if !ok {
		t.Fatalf("transport = %T, want *http.Transport", client.HTTPClient.Transport)
	}
	if tr.ForceAttemptHTTP2 {
		t.Fatal("ForceAttemptHTTP2 must be false (single shared h2 connection starves concurrent uploads)")
	}
	if tr.TLSNextProto == nil || len(tr.TLSNextProto) != 0 {
		t.Fatalf("TLSNextProto must be an empty non-nil map to disable h2 negotiation, got %#v", tr.TLSNextProto)
	}
	if tr.MaxIdleConnsPerHost < 16 {
		t.Fatalf("MaxIdleConnsPerHost = %d, want >= 16 for concurrent uploads", tr.MaxIdleConnsPerHost)
	}
}
