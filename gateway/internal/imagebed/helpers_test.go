package imagebed

import (
	"bytes"
	"encoding/json"
	"io"
	"mime"
	"mime/multipart"
	"net/http"
	"os"
	"path/filepath"
	"testing"
)

// writeTempImage writes rel under root and returns the absolute path.
func writeTempImage(t *testing.T, root, rel string, data []byte) string {
	t.Helper()
	target := filepath.Join(root, filepath.FromSlash(rel))
	if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
		t.Fatalf("mkdir %s: %v", filepath.Dir(target), err)
	}
	if err := os.WriteFile(target, data, 0o644); err != nil {
		t.Fatalf("write %s: %v", target, err)
	}
	return target
}

// multipartUpload is the decoded form of the imagebed upload body.
type multipartUpload struct {
	filename      string
	fileContent   []byte
	fileMediaType string
	nameField     string
	fileParts     int
	nameParts     int
}

// parseMultipartBody asserts the exact multipart shape Python's
// imagebed_client.py produces: one "file" part with filename/content type and
// one plain "name" part.
func parseMultipartBody(t *testing.T, contentType string, body []byte) multipartUpload {
	t.Helper()
	mediaType, params, err := mime.ParseMediaType(contentType)
	if err != nil {
		t.Fatalf("parse content type %q: %v", contentType, err)
	}
	if mediaType != "multipart/form-data" {
		t.Fatalf("content type: want multipart/form-data, got %q", mediaType)
	}
	reader := multipart.NewReader(bytes.NewReader(body), params["boundary"])
	var out multipartUpload
	for {
		part, nextErr := reader.NextPart()
		if nextErr == io.EOF {
			break
		}
		if nextErr != nil {
			t.Fatalf("read multipart part: %v", nextErr)
		}
		content, readErr := io.ReadAll(part)
		if readErr != nil {
			t.Fatalf("read part %q: %v", part.FormName(), readErr)
		}
		switch part.FormName() {
		case "file":
			out.fileParts++
			out.filename = part.FileName()
			out.fileContent = content
			out.fileMediaType = part.Header.Get("Content-Type")
		case "name":
			out.nameParts++
			out.nameField = string(content)
		default:
			t.Fatalf("unexpected multipart field %q", part.FormName())
		}
		_ = part.Close()
	}
	return out
}

// capturedHTTP snapshots a request for assertions made outside the handler
// goroutine.
type capturedHTTP struct {
	method   string
	path     string
	rawQuery string
	header   http.Header
	body     []byte
}

func captureHTTP(r *http.Request) capturedHTTP {
	body, _ := io.ReadAll(r.Body)
	return capturedHTTP{
		method:   r.Method,
		path:     r.URL.Path,
		rawQuery: r.URL.RawQuery,
		header:   r.Header.Clone(),
		body:     body,
	}
}

// uploadEnvelope builds a successful PHP envelope for the given data object.
func uploadEnvelope(t *testing.T, data map[string]any) []byte {
	t.Helper()
	payload, err := json.Marshal(map[string]any{"code": 0, "data": data})
	if err != nil {
		t.Fatalf("marshal envelope: %v", err)
	}
	return payload
}

func defaultUploadData() map[string]any {
	return map[string]any{
		"id":        "img-1",
		"url":       "https://image.317ak.com/GPT/uploads/2026/12/16/x.png",
		"path":      "2026/12/16/x.png",
		"mime":      "image/png",
		"size":      12,
		"width":     2,
		"height":    2,
		"thumb_url": "https://image.317ak.com/GPT/thumbs/x.png",
	}
}
