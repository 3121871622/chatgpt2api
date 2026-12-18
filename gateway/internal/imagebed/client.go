// Package imagebed moves self-hosted PHP image-bed uploads onto the Go
// gateway: Python keeps owning the catalog, compression and fallback policy,
// while the gateway owns the slow, retryable network upload.
//
// The wire contract is frozen by services/imagebed_client.py:
//
//	POST {base_url}{api_path}?action=upload   multipart: file[, name]; X-Api-Token
//	GET  {base_url}{api_path}?action=health   no token required
//
// Successful responses are {"code":0,"data":{...}}; a non-2xx HTTP status or a
// non-zero business code is surfaced as a typed *Error so the uploader can
// decide whether a retry is worthwhile.  The token is only ever placed in the
// X-Api-Token request header; it is never part of an error message or log line.
package imagebed

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/tls"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path"
	"strconv"
	"strings"
	"time"
)

const (
	// DefaultAPIPath mirrors services.imagebed_client.DEFAULT_API_PATH.
	DefaultAPIPath = "/GPT/api.php"
	// DefaultAttemptTimeout is the per-attempt upload timeout. The Python
	// caller passes imagebed_timeout_seconds with a 300s floor.
	DefaultAttemptTimeout = 300 * time.Second
	// MinAttemptTimeout and MaxAttemptTimeout bound the caller-supplied
	// timeout_secs value.
	MinAttemptTimeout = time.Second
	MaxAttemptTimeout = 600 * time.Second
	// MaxResponseBytes matches services.imagebed_client.MAX_RESPONSE_BYTES.
	MaxResponseBytes = 8 << 20
	// UserAgent matches the Python client so the PHP side sees one client.
	UserAgent = "chatgpt2api-imagebed/1.0"
)

// ErrorKind classifies an upload failure.  Only KindNetwork, KindTimeout and
// 5xx HTTP responses are retryable; bad requests, 4xx and business errors are
// terminal so the caller can fall back to the Python path immediately.
type ErrorKind int

const (
	KindInvalid ErrorKind = iota
	KindCanceled
	KindTimeout
	KindNetwork
	KindHTTPStatus
	KindBusiness
	KindProtocol
	KindLocalFile
	KindTooLarge
)

// Error is a classified image-bed failure.
type Error struct {
	Kind       ErrorKind
	StatusCode int
	Code       string
	Message    string
	Err        error
}

func (e *Error) Error() string {
	if e == nil {
		return "<nil>"
	}
	message := e.Message
	if message == "" && e.Err != nil {
		message = e.Err.Error()
	}
	if message == "" {
		message = "imagebed error"
	}
	return message
}

func (e *Error) Unwrap() error {
	if e == nil {
		return nil
	}
	return e.Err
}

// Retryable reports whether another attempt could plausibly succeed.
func (e *Error) Retryable() bool {
	if e == nil {
		return false
	}
	switch e.Kind {
	case KindTimeout, KindNetwork:
		return true
	case KindHTTPStatus:
		// 5xx is a server-side fault; 4xx is a caller/token/payload problem.
		return e.StatusCode >= 500
	default:
		return false
	}
}

// Target is the normalized image-bed endpoint plus credentials.
type Target struct {
	BaseURL    string
	APIPath    string
	PublicBase string
	Token      string
}

// NormalizeTarget validates and normalizes the caller-supplied endpoint.
// Tokens are never echoed in error messages.
func NormalizeTarget(baseURL, apiPath, token, publicBase string) (Target, error) {
	base, err := normalizeBaseURL(baseURL)
	if err != nil {
		return Target{}, err
	}
	api, err := normalizeAPIPath(apiPath)
	if err != nil {
		return Target{}, err
	}
	pub := ""
	if trimmed := strings.TrimSpace(publicBase); trimmed != "" {
		pub, err = normalizeBaseURL(trimmed)
		if err != nil {
			return Target{}, fmt.Errorf("%w: public_base %v", ErrInvalidRequest, err)
		}
	}
	t := strings.TrimSpace(token)
	if t == "" {
		return Target{}, fmt.Errorf("%w: imagebed token is required", ErrInvalidRequest)
	}
	return Target{BaseURL: base, APIPath: api, PublicBase: pub, Token: t}, nil
}

// NormalizeEndpoint validates base_url + api_path for endpoints that do not
// need a token (health checks).
func NormalizeEndpoint(baseURL, apiPath string) (string, string, error) {
	base, err := normalizeBaseURL(baseURL)
	if err != nil {
		return "", "", err
	}
	api, err := normalizeAPIPath(apiPath)
	if err != nil {
		return "", "", err
	}
	return base, api, nil
}

func normalizeBaseURL(raw string) (string, error) {
	value := strings.TrimSpace(raw)
	if value == "" {
		return "", fmt.Errorf("%w: base_url is required", ErrInvalidRequest)
	}
	for _, r := range value {
		if r < 0x20 || r == 0x7f {
			return "", fmt.Errorf("%w: base_url contains control characters", ErrInvalidRequest)
		}
	}
	parsed, err := url.Parse(value)
	if err != nil {
		return "", fmt.Errorf("%w: invalid base_url: %v", ErrInvalidRequest, err)
	}
	if parsed.Scheme != "http" && parsed.Scheme != "https" {
		return "", fmt.Errorf("%w: base_url must be an http(s) URL", ErrInvalidRequest)
	}
	if parsed.Host == "" {
		return "", fmt.Errorf("%w: base_url must include a host", ErrInvalidRequest)
	}
	return strings.TrimRight(value, "/"), nil
}

func normalizeAPIPath(raw string) (string, error) {
	value := strings.TrimSpace(raw)
	if value == "" {
		return DefaultAPIPath, nil
	}
	for _, r := range value {
		if r < 0x20 || r == 0x7f {
			return "", fmt.Errorf("%w: api_path contains control characters", ErrInvalidRequest)
		}
	}
	if strings.ContainsAny(value, "?#\\") {
		return "", fmt.Errorf("%w: api_path must be a plain path without query, fragment or backslash", ErrInvalidRequest)
	}
	if !strings.HasPrefix(value, "/") {
		value = "/" + value
	}
	return value, nil
}

// UploadInput describes one upload attempt.  FilePath and Data are mutually
// exclusive: FilePath streams the bytes from disk (opened on every retry so a
// transient failure really retries the file), while Data uploads an in-memory
// delivery copy prepared by Python.
type UploadInput struct {
	BaseURL    string
	APIPath    string
	PublicBase string
	Token      string
	Filename   string
	MIME       string
	FilePath   string
	Data       []byte
}

// UploadResult is the normalized subset of the PHP upload response that the
// Python catalog persists (same fields as ImagebedClient._normalize_upload).
type UploadResult struct {
	URL      string
	ID       string
	Path     string
	ThumbURL string
	MIME     string
	Size     int64
	Width    int
	Height   int
}

// Client performs a single image-bed HTTP request.  Retries, concurrency and
// deduplication live in Uploader; the client only owns one attempt.
type Client struct {
	HTTPClient       *http.Client
	MaxResponseBytes int64
}

// NewClient builds an image-bed HTTP client with connection pooling and
// sane dial/TLS timeouts.  Per-request deadlines come from the caller context.
//
// HTTP/2 is deliberately disabled: Go multiplexes every request to a host onto
// one HTTP/2 connection, and nginx's HTTP/2 receive-window handling starves
// concurrent large uploads sharing that connection.  Measured 2026-12-16
// 10:35-11:05 during the traffic ramp: 14 concurrent 2-3MB uploads crawled at
// 150-320s each and 15s health probes sharing the connection timed out, while a
// fresh curl upload of the same 2.1MB image over a new connection took 4.2s and
// health took 0.54s.  HTTP/1.1 gives each concurrent upload its own TCP
// connection from the pool, so one slow connection cannot stall the rest.
func NewClient() *Client {
	transport := &http.Transport{
		Proxy: http.ProxyFromEnvironment,
		DialContext: (&net.Dialer{
			Timeout:   10 * time.Second,
			KeepAlive: 30 * time.Second,
		}).DialContext,
		ForceAttemptHTTP2: false,
		// Empty non-nil map is the documented way to keep net/http from
		// negotiating h2 even when the server advertises it via ALPN.
		TLSNextProto: map[string]func(string, *tls.Conn) http.RoundTripper{},
		// Size the idle pool for the adaptive gate's upper bound
		// (MaxConcurrency=64), so growth never has to re-dial or reuse a
		// connection across an in-flight upload.
		MaxIdleConns:          128,
		MaxIdleConnsPerHost:   MaxConcurrency,
		IdleConnTimeout:       90 * time.Second,
		TLSHandshakeTimeout:   15 * time.Second,
		ExpectContinueTimeout: time.Second,
	}
	return &Client{
		HTTPClient:       &http.Client{Transport: transport},
		MaxResponseBytes: MaxResponseBytes,
	}
}

func (c *Client) httpClient() *http.Client {
	if c != nil && c.HTTPClient != nil {
		return c.HTTPClient
	}
	return NewClient().HTTPClient
}

func (c *Client) maxResponseBytes() int64 {
	if c != nil && c.MaxResponseBytes > 0 {
		return c.MaxResponseBytes
	}
	return MaxResponseBytes
}

// Upload performs one multipart upload attempt.  The caller controls the
// deadline through ctx; retries are the Uploader's responsibility.
func (c *Client) Upload(ctx context.Context, in UploadInput) (*UploadResult, error) {
	target, err := NormalizeTarget(in.BaseURL, in.APIPath, in.Token, in.PublicBase)
	if err != nil {
		return nil, err
	}
	filename, err := resolveUploadFilename(in)
	if err != nil {
		return nil, err
	}
	contentType := strings.TrimSpace(in.MIME)
	if contentType == "" {
		contentType = MIMEType(filename, in.Data)
	}
	if err := validateContentType(contentType); err != nil {
		return nil, err
	}

	var file *os.File
	var payloadSize int64
	if in.FilePath != "" {
		opened, openErr := os.Open(in.FilePath)
		if openErr != nil {
			return nil, &Error{
				Kind:    KindLocalFile,
				Message: fmt.Sprintf("open local image: %v", openErr),
				Err:     openErr,
			}
		}
		defer opened.Close()
		info, statErr := opened.Stat()
		if statErr != nil {
			return nil, &Error{Kind: KindLocalFile, Message: fmt.Sprintf("stat local image: %v", statErr), Err: statErr}
		}
		if !info.Mode().IsRegular() {
			return nil, &Error{Kind: KindLocalFile, Message: "local image is not a regular file", Err: ErrNotFound}
		}
		file = opened
		payloadSize = info.Size()
	} else {
		if len(in.Data) == 0 {
			return nil, fmt.Errorf("%w: upload payload is empty", ErrInvalidRequest)
		}
		payloadSize = int64(len(in.Data))
	}

	boundary, err := newBoundary()
	if err != nil {
		return nil, &Error{Kind: KindLocalFile, Message: "generate multipart boundary: " + err.Error(), Err: err}
	}
	head, tail := buildMultipartParts(boundary, filename, contentType)
	contentLength := int64(len(head)) + payloadSize + int64(len(tail))

	var body io.Reader
	if file != nil {
		body = io.MultiReader(bytes.NewReader(head), file, bytes.NewReader(tail))
	} else {
		body = io.MultiReader(bytes.NewReader(head), bytes.NewReader(in.Data), bytes.NewReader(tail))
	}

	endpoint := target.BaseURL + target.APIPath + "?action=upload"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, body)
	if err != nil {
		return nil, &Error{Kind: KindInvalid, Message: "build imagebed request: " + err.Error(), Err: err}
	}
	req.ContentLength = contentLength
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", UserAgent)
	req.Header.Set("X-Api-Token", target.Token)
	req.Header.Set("Content-Type", "multipart/form-data; boundary="+boundary)

	resp, err := c.httpClient().Do(req)
	if err != nil {
		return nil, classifyTransportError("imagebed upload", err)
	}
	defer resp.Body.Close()

	data, parseErr := c.readEnvelope(resp)
	if parseErr != nil {
		return nil, parseErr
	}
	result, normalizeErr := normalizeUploadData(data, target)
	if normalizeErr != nil {
		return nil, normalizeErr
	}
	return result, nil
}

// Health calls action=health and normalizes the PHP payload like
// ImagebedClient.health().
func (c *Client) Health(ctx context.Context, baseURL, apiPath, token string) (*HealthResult, error) {
	base, api, err := NormalizeEndpoint(baseURL, apiPath)
	if err != nil {
		return nil, err
	}
	endpoint := base + api + "?action=health"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, &Error{Kind: KindInvalid, Message: "build imagebed health request: " + err.Error(), Err: err}
	}
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", UserAgent)
	if trimmed := strings.TrimSpace(token); trimmed != "" {
		req.Header.Set("X-Api-Token", trimmed)
	}
	resp, err := c.httpClient().Do(req)
	if err != nil {
		return nil, classifyTransportError("imagebed health", err)
	}
	defer resp.Body.Close()
	data, parseErr := c.readEnvelope(resp)
	if parseErr != nil {
		return nil, parseErr
	}
	return normalizeHealthData(data), nil
}

// readEnvelope validates the HTTP status, enforces the response size cap,
// parses the {"code":0,"data":{...}} envelope and returns the data map.
func (c *Client) readEnvelope(resp *http.Response) (map[string]any, *Error) {
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		detail := readSnippet(resp.Body, 512)
		message := fmt.Sprintf("imagebed HTTP %d", resp.StatusCode)
		if detail != "" {
			message += ": " + detail
		}
		return nil, &Error{
			Kind:       KindHTTPStatus,
			StatusCode: resp.StatusCode,
			Message:    message,
		}
	}
	raw, err := io.ReadAll(io.LimitReader(resp.Body, c.maxResponseBytes()+1))
	if err != nil {
		return nil, classifyTransportError("read imagebed response", err)
	}
	if int64(len(raw)) > c.maxResponseBytes() {
		return nil, &Error{Kind: KindProtocol, Message: "imagebed response is too large"}
	}
	var envelope struct {
		Code    json.RawMessage `json:"code"`
		Data    json.RawMessage `json:"data"`
		Message string          `json:"message"`
		Msg     string          `json:"msg"`
		Error   string          `json:"error"`
	}
	if err := json.Unmarshal(raw, &envelope); err != nil {
		return nil, &Error{
			Kind:    KindProtocol,
			Message: "imagebed returned non-JSON response: " + snippet(raw, 200),
		}
	}
	code := strings.TrimSpace(string(envelope.Code))
	if code != "" && code != "null" && code != "0" && code != `"0"` {
		businessCode := strings.Trim(code, `"`)
		message := firstNonEmpty(envelope.Message, envelope.Msg, envelope.Error)
		if message == "" {
			message = "code=" + businessCode
		}
		return nil, &Error{
			Kind:    KindBusiness,
			Code:    businessCode,
			Message: "imagebed error: " + message,
		}
	}
	trimmed := bytes.TrimSpace(envelope.Data)
	if len(trimmed) == 0 || bytes.Equal(trimmed, []byte("null")) {
		return map[string]any{}, nil
	}
	decoder := json.NewDecoder(bytes.NewReader(trimmed))
	decoder.UseNumber()
	var data map[string]any
	if err := decoder.Decode(&data); err != nil {
		return nil, &Error{Kind: KindProtocol, Message: "imagebed returned invalid data field: " + snippet(trimmed, 200)}
	}
	if data == nil {
		data = map[string]any{}
	}
	return data, nil
}

// HealthResult mirrors ImagebedClient.health().
type HealthResult struct {
	OK              bool     `json:"ok"`
	StorageWritable bool     `json:"storage_writable"`
	PHP             string   `json:"php"`
	Formats         []string `json:"formats"`
}

func normalizeHealthData(data map[string]any) *HealthResult {
	formats := make([]string, 0)
	switch value := data["formats"].(type) {
	case string:
		for _, item := range strings.FieldsFunc(value, func(r rune) bool {
			return r == ',' || r == '/' || r == ' ' || r == '\t' || r == '\n' || r == '\r'
		}) {
			if item != "" {
				formats = append(formats, item)
			}
		}
	case []any:
		for _, item := range value {
			if text := strings.TrimSpace(fmt.Sprint(item)); text != "" && text != "<nil>" {
				formats = append(formats, text)
			}
		}
	}
	storage, hasStorage := data["storage_writable"]
	if !hasStorage || storage == nil {
		storage = data["storage"]
	}
	return &HealthResult{
		OK:              jsonBool(data, "ok", true),
		StorageWritable: jsonBoolValue(storage, false),
		PHP:             jsonString(data, "php"),
		Formats:         formats,
	}
}

func normalizeUploadData(data map[string]any, target Target) (*UploadResult, error) {
	publicURL := jsonString(data, "url")
	objectPath := jsonString(data, "path")
	if publicURL == "" && objectPath != "" {
		publicBase := target.PublicBase
		if publicBase == "" {
			publicBase = target.BaseURL
		}
		if publicBase != "" {
			publicURL = publicBase + "/" + escapeObjectPath(objectPath)
		}
	}
	if publicURL == "" {
		// A successful envelope without a usable URL is a protocol failure, not
		// a business error: retrying the same bytes rarely fixes it.
		return nil, &Error{Kind: KindProtocol, Message: "imagebed response is missing a public URL (url/path)"}
	}
	thumbURL := jsonString(data, "thumb_url")
	mimeType := jsonString(data, "mime")
	if mimeType == "" {
		mimeType = "image/png"
	}
	return &UploadResult{
		URL:      publicURL,
		ID:       jsonString(data, "id"),
		Path:     objectPath,
		ThumbURL: thumbURL,
		MIME:     mimeType,
		Size:     jsonInt(data, "size"),
		Width:    int(jsonInt(data, "width")),
		Height:   int(jsonInt(data, "height")),
	}, nil
}

func escapeObjectPath(raw string) string {
	trimmed := strings.TrimLeft(strings.TrimSpace(raw), "/")
	if trimmed == "" {
		return ""
	}
	// Match Python's urllib.parse.quote(raw, safe="/") byte-for-byte: only
	// unreserved characters and '/' stay literal; every other UTF-8 byte is
	// percent-encoded with uppercase hex.
	var builder strings.Builder
	builder.Grow(len(trimmed))
	for i := 0; i < len(trimmed); i++ {
		c := trimmed[i]
		if (c >= 'a' && c <= 'z') ||
			(c >= 'A' && c <= 'Z') ||
			(c >= '0' && c <= '9') ||
			c == '-' || c == '_' || c == '.' || c == '~' || c == '/' {
			builder.WriteByte(c)
			continue
		}
		builder.WriteByte('%')
		builder.WriteByte("0123456789ABCDEF"[c>>4])
		builder.WriteByte("0123456789ABCDEF"[c&0x0f])
	}
	return builder.String()
}

func resolveUploadFilename(in UploadInput) (string, error) {
	if trimmed := strings.TrimSpace(in.Filename); trimmed != "" {
		return CleanFilename(trimmed)
	}
	if in.FilePath != "" {
		base := path.Base(strings.ReplaceAll(in.FilePath, "\\", "/"))
		if base != "" && base != "." && base != "/" {
			return base, nil
		}
	}
	return "image.png", nil
}

func newBoundary() (string, error) {
	var buf [16]byte
	if _, err := rand.Read(buf[:]); err != nil {
		return "", err
	}
	return "----chatgpt2api" + hex.EncodeToString(buf[:]), nil
}

// buildMultipartParts matches services/imagebed_client._encode_multipart:
// part "file" carries the filename/content type/bytes, part "name" repeats the
// filename as a plain field.  The file bytes stay out of memory (streamed from
// the caller's reader between head and tail), and Content-Length is exact so
// PHP does not have to accept chunked request bodies.
func buildMultipartParts(boundary, filename, contentType string) ([]byte, []byte) {
	quoted := quoteMultipartValue(filename)
	var head bytes.Buffer
	head.WriteString("--")
	head.WriteString(boundary)
	head.WriteString("\r\n")
	head.WriteString(`Content-Disposition: form-data; name="file"; filename=`)
	head.WriteString(quoted)
	head.WriteString("\r\n")
	head.WriteString("Content-Type: ")
	head.WriteString(contentType)
	head.WriteString("\r\n\r\n")

	var tail bytes.Buffer
	tail.WriteString("\r\n--")
	tail.WriteString(boundary)
	tail.WriteString("\r\n")
	tail.WriteString(`Content-Disposition: form-data; name="name"`)
	tail.WriteString("\r\n\r\n")
	tail.WriteString(filename)
	tail.WriteString("\r\n--")
	tail.WriteString(boundary)
	tail.WriteString("--\r\n")
	return head.Bytes(), tail.Bytes()
}

func quoteMultipartValue(value string) string {
	value = strings.ReplaceAll(value, `\`, `\\`)
	value = strings.ReplaceAll(value, `"`, `\"`)
	value = strings.ReplaceAll(value, "\r", "")
	value = strings.ReplaceAll(value, "\n", "")
	return `"` + value + `"`
}

func validateContentType(value string) error {
	trimmed := strings.TrimSpace(value)
	if trimmed == "" {
		return fmt.Errorf("%w: content_type is empty", ErrInvalidRequest)
	}
	if len(trimmed) > 128 || strings.ContainsAny(trimmed, "\r\n") {
		return fmt.Errorf("%w: invalid content_type", ErrInvalidRequest)
	}
	if !strings.HasPrefix(strings.ToLower(trimmed), "image/") {
		return fmt.Errorf("%w: content_type must be an image/* type", ErrInvalidRequest)
	}
	for _, r := range trimmed {
		if r < 0x20 || r == 0x7f {
			return fmt.Errorf("%w: invalid content_type", ErrInvalidRequest)
		}
	}
	return nil
}

func classifyTransportError(operation string, err error) *Error {
	if err == nil {
		return nil
	}
	if errors.Is(err, context.Canceled) {
		return &Error{Kind: KindCanceled, Message: operation + ": canceled", Err: err}
	}
	if errors.Is(err, context.DeadlineExceeded) {
		return &Error{Kind: KindTimeout, Message: operation + ": timed out", Err: err}
	}
	var netErr net.Error
	if errors.As(err, &netErr) && netErr.Timeout() {
		return &Error{Kind: KindTimeout, Message: operation + ": timed out: " + err.Error(), Err: err}
	}
	return &Error{Kind: KindNetwork, Message: operation + ": " + err.Error(), Err: err}
}

func readSnippet(reader io.Reader, limit int64) string {
	raw, _ := io.ReadAll(io.LimitReader(reader, limit))
	return snippet(raw, int(limit))
}

func snippet(raw []byte, limit int) string {
	value := strings.TrimSpace(string(raw))
	if limit > 0 && len(value) > limit {
		value = value[:limit] + "…"
	}
	return value
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if trimmed := strings.TrimSpace(value); trimmed != "" {
			return trimmed
		}
	}
	return ""
}

func jsonString(data map[string]any, key string) string {
	value, ok := data[key]
	if !ok || value == nil {
		return ""
	}
	switch typed := value.(type) {
	case string:
		return strings.TrimSpace(typed)
	case json.Number:
		return typed.String()
	case float64:
		return strconv.FormatFloat(typed, 'f', -1, 64)
	case bool:
		return strconv.FormatBool(typed)
	default:
		return strings.TrimSpace(fmt.Sprint(typed))
	}
}

func jsonInt(data map[string]any, key string) int64 {
	value, ok := data[key]
	if !ok || value == nil {
		return 0
	}
	switch typed := value.(type) {
	case json.Number:
		if parsed, err := typed.Int64(); err == nil {
			return parsed
		}
		if parsed, err := typed.Float64(); err == nil {
			return int64(parsed)
		}
	case float64:
		return int64(typed)
	case string:
		trimmed := strings.TrimSpace(typed)
		if trimmed == "" {
			return 0
		}
		if parsed, err := strconv.ParseInt(trimmed, 10, 64); err == nil {
			return parsed
		}
		if parsed, err := strconv.ParseFloat(trimmed, 64); err == nil {
			return int64(parsed)
		}
	case bool:
		if typed {
			return 1
		}
	}
	return 0
}

func jsonBool(data map[string]any, key string, fallback bool) bool {
	value, ok := data[key]
	if !ok {
		return fallback
	}
	return jsonBoolValue(value, fallback)
}

func jsonBoolValue(value any, fallback bool) bool {
	switch typed := value.(type) {
	case bool:
		return typed
	case string:
		switch strings.ToLower(strings.TrimSpace(typed)) {
		case "1", "true", "yes", "on", "ok":
			return true
		case "0", "false", "no", "off":
			return false
		}
		return fallback
	case json.Number:
		if parsed, err := typed.Int64(); err == nil {
			return parsed != 0
		}
		if parsed, err := typed.Float64(); err == nil {
			return parsed != 0
		}
		return fallback
	case float64:
		return typed != 0
	case nil:
		return fallback
	default:
		return fallback
	}
}
