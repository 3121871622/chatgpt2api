// Command gateway serves the account lease scheduler over a local HTTP API.
//
// Environment variables:
//
//	GATEWAY_TOKEN   required, ≥16 chars — shared secret for all API calls
//	GATEWAY_ADDR    optional, default "127.0.0.1:8081"
//	DATABASE_URL    optional — PostgreSQL DSN; when set accounts are persisted
//	                to PG and loaded into the in-memory index on startup
//	GATEWAY_LEASE_TTL_SECS optional lease TTL, default 900; range 60..3600;
//	                <=0 disables expiry.  Leases older than TTL are released
//	                lazily (Acquire/Release/Stats) and by a 30s sweeper, so a
//	                Python process that dies without /v1/lease/release cannot
//	                pin an account's concurrency slot forever.
//	GATEWAY_SHUTDOWN_TIMEOUT_SECS  optional graceful-drain window on
//	                SIGTERM/SIGINT, default 8; range 1..30.
//	IMAGEBED_HEALTH_INTERVAL_SECS  optional image-bed health watchdog interval,
//	                default 60; 0 disables; range 5..3600.
//	IMAGEBED_HEALTH_BASE_URL       optional initial watchdog target (normally
//	                learned from the first /v1/imagebed/* request).
//	IMAGEBED_HEALTH_API_PATH       optional, default "/GPT/api.php".
//
// Image-bed uploads (POST /v1/imagebed/upload) read assets from the same local
// image directory Python writes.  Optional operator overrides:
//
//	IMAGEBED_LOCAL_ROOT             default {QINGMENG_DATA_DIR|DATA_DIR|data}/images
//	IMAGEBED_UPLOAD_CONCURRENCY     default 16, range 1..64
//	IMAGEBED_UPLOAD_ADAPTIVE        default 1; 0 disables the idle-resource scheduler
//	IMAGEBED_UPLOAD_MIN_CONCURRENCY default max(1, concurrency/2)
//	IMAGEBED_UPLOAD_MAX_CONCURRENCY default min(64, concurrency*2)
//	IMAGEBED_UPLOAD_ADAPTIVE_INTERVAL_MS default 2000, range 100..60000
//	IMAGEBED_UPLOAD_MAX_ATTEMPTS    default 4 (1 initial + 3 retries)
//	IMAGEBED_UPLOAD_RETRY_DELAYS_MS default "1000,3000,8000"
//	IMAGEBED_MAX_BYTES              default 33554432 (32MiB)
//	IMAGEBED_UPLOAD_TIMEOUT_SECS    default 300, range 1..600
//	IMAGEBED_OPS_TIMEOUT_SECS       default 60, range 1..300 (cleanup +30s)
package main

import (
	"context"
	"crypto/subtle"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/imagebed"
	"github.com/3121871622/chatgpt2api/gateway/internal/scheduler"
	"github.com/3121871622/chatgpt2api/gateway/internal/store"
	"github.com/3121871622/chatgpt2api/gateway/internal/upstream"
)

type server struct {
	ix        *scheduler.Index
	st        *store.Store // nil when DATABASE_URL is not set
	token     string
	imagebed  *imagebed.Uploader // nil only in legacy unit-test servers
	watch     *imagebed.Watchdog // nil in legacy unit-test servers; nil-safe
	startedAt time.Time          // for /v1/ops/summary uptime_secs
}

// --- helpers -----------------------------------------------------------------

func set(items []string) map[string]struct{} {
	if len(items) == 0 {
		return nil
	}
	m := make(map[string]struct{}, len(items))
	for _, v := range items {
		m[strings.ToLower(strings.TrimSpace(v))] = struct{}{}
	}
	return m
}

func (s *server) auth(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		got := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		if subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		next(w, r)
	}
}

// upstreamAuth guards the upstream proxy routes with X-Gateway-Token.
func (s *server) upstreamAuth(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		got := r.Header.Get("X-Gateway-Token")
		if s.token != "" && subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		next(w, r)
	}
}

// imagebedAuth guards the image-bed routes with the same X-Gateway-Token
// header as upstream, but answers with JSON so Python can surface the error.
func (s *server) imagebedAuth(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		got := r.Header.Get("X-Gateway-Token")
		if s.token != "" && subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			writeImagebedError(w, http.StatusUnauthorized, "unauthorized", "", 0, 0)
			return
		}
		next(w, r)
	}
}

func decode(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	if err := json.NewDecoder(r.Body).Decode(v); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return false
	}
	return true
}

func reply(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(v)
}

// --- image bed (PHP uploader moved from Python) ------------------------------

type imagebedUploadRequest struct {
	Rel        string `json:"rel"`
	BaseURL    string `json:"base_url"`
	APIPath    string `json:"api_path"`
	Token      string `json:"token"`
	PublicBase string `json:"public_base"`
	// TimeoutSecs is the per-attempt upload timeout in seconds. JSON numbers
	// (ints or fractions) are accepted; the uploader clamps to 1..600.
	TimeoutSecs float64 `json:"timeout_secs"`
	// ContentB64 carries a delivery copy prepared by Python when compression
	// changed the bytes.  When empty the gateway streams the local file at Rel.
	ContentB64  string `json:"content_b64"`
	Filename    string `json:"filename"`
	ContentType string `json:"content_type"`
}

type imagebedUploadResponse struct {
	OK        bool   `json:"ok"`
	URL       string `json:"url,omitempty"`
	Rel       string `json:"rel,omitempty"`
	Attempts  int    `json:"attempts"`
	ElapsedMs int64  `json:"elapsed_ms"`
	ID        string `json:"id,omitempty"`
	Path      string `json:"path,omitempty"`
	ThumbURL  string `json:"thumb_url,omitempty"`
	MIME      string `json:"mime,omitempty"`
	Size      int64  `json:"size,omitempty"`
	Width     int    `json:"width,omitempty"`
	Height    int    `json:"height,omitempty"`
}

type imagebedErrorResponse struct {
	OK        bool   `json:"ok"`
	Error     string `json:"error"`
	Rel       string `json:"rel,omitempty"`
	Attempts  int    `json:"attempts"`
	ElapsedMs int64  `json:"elapsed_ms"`
}

// Operational image-bed calls (usage/cleanup/delete) share this envelope:
// 200 + {"ok":true,"data":<normalized>,"elapsed_ms":n}; failures reuse
// imagebedErrorResponse so Python sees one error contract for every endpoint.
type imagebedOpsRequest struct {
	BaseURL string `json:"base_url"`
	APIPath string `json:"api_path"`
	Token   string `json:"token"`
}

type imagebedCleanupRequest struct {
	BaseURL        string `json:"base_url"`
	APIPath        string `json:"api_path"`
	Token          string `json:"token"`
	MaxMB          int64  `json:"max_mb"`
	RetentionHours int64  `json:"retention_hours"`
}

type imagebedDeleteRequest struct {
	BaseURL string `json:"base_url"`
	APIPath string `json:"api_path"`
	Token   string `json:"token"`
	ID      string `json:"id"`
	Path    string `json:"path"`
}

type imagebedOpsResponse struct {
	OK        bool  `json:"ok"`
	Data      any   `json:"data"`
	ElapsedMs int64 `json:"elapsed_ms"`
}

func writeImagebedError(w http.ResponseWriter, status int, message, rel string, attempts int, elapsedMs int64) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(imagebedErrorResponse{
		OK:        false,
		Error:     truncateError(message),
		Rel:       truncateRel(rel),
		Attempts:  attempts,
		ElapsedMs: elapsedMs,
	})
}

// imagebedErrorStatus maps uploader/client failures to HTTP statuses.  Request
// and path errors are the caller's fault (4xx); remote image-bed failures are
// 502 and timeouts are 504.  Python treats any non-2xx as "fall back".
func imagebedErrorStatus(err error) int {
	switch {
	case errors.Is(err, imagebed.ErrInvalidRel),
		errors.Is(err, imagebed.ErrOutsideRoot),
		errors.Is(err, imagebed.ErrInvalidRequest):
		return http.StatusBadRequest
	case errors.Is(err, imagebed.ErrNotFound):
		return http.StatusNotFound
	case errors.Is(err, imagebed.ErrTooLarge):
		return http.StatusRequestEntityTooLarge
	case errors.Is(err, context.DeadlineExceeded):
		return http.StatusGatewayTimeout
	case errors.Is(err, context.Canceled):
		return http.StatusGatewayTimeout
	}
	var typed *imagebed.Error
	if errors.As(err, &typed) && typed != nil {
		switch typed.Kind {
		case imagebed.KindInvalid:
			return http.StatusBadRequest
		case imagebed.KindTooLarge:
			return http.StatusRequestEntityTooLarge
		case imagebed.KindTimeout:
			return http.StatusGatewayTimeout
		case imagebed.KindLocalFile:
			return http.StatusInternalServerError
		default:
			return http.StatusBadGateway
		}
	}
	return http.StatusBadGateway
}

func truncateError(message string) string {
	if len(message) > 1000 {
		return message[:1000] + "…"
	}
	return message
}

func truncateRel(rel string) string {
	if len(rel) > 256 {
		return rel[:256]
	}
	return rel
}

// decodeImagebedRequest reads one small JSON body for the operational routes
// and answers with the unified JSON error shape on failure.
func decodeImagebedRequest(w http.ResponseWriter, r *http.Request, v any, elapsedMs int64) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	if err := json.NewDecoder(r.Body).Decode(v); err != nil {
		var maxErr *http.MaxBytesError
		if errors.As(err, &maxErr) {
			writeImagebedError(w, http.StatusRequestEntityTooLarge, "request body too large", "", 0, elapsedMs)
			return false
		}
		writeImagebedError(w, http.StatusBadRequest, "bad request: "+err.Error(), "", 0, elapsedMs)
		return false
	}
	// Let net/http observe a disconnected caller while the upstream request runs.
	_, _ = io.Copy(io.Discard, r.Body)
	return true
}

// writeImagebedOpError maps an operational call failure to the unified error
// body.  Operational calls are single-attempt: attempts is 1 once the request
// reached the client, 0 for caller-side validation/configuration errors.
func writeImagebedOpError(w http.ResponseWriter, r *http.Request, err error, elapsedMs int64) {
	if r.Context().Err() != nil {
		return
	}
	attempts := 1
	if errors.Is(err, imagebed.ErrInvalidRequest) {
		attempts = 0
	}
	writeImagebedError(w, imagebedErrorStatus(err), err.Error(), "", attempts, elapsedMs)
}

// imagebedUpload handles POST /v1/imagebed/upload.
//
// Contract:
//   - 200 + {"ok":true,"url":...,"rel":...,"attempts":n,"elapsed_ms":n,...}
//     on success (normalized url/id/path/thumb_url/mime/size/width/height).
//   - non-2xx + {"ok":false,"error":...,"attempts":n,"elapsed_ms":n} on any
//     failure: 400 bad request/path, 401 unauthorized, 404 missing local image,
//     413 too large, 502 image-bed failure, 504 timeout.
//
// timeout_secs is the per-attempt upload timeout (default 300, clamped 1..600).
// The handler extends its write deadline to the uploader's full retry budget
// so the server-wide 315s timeout that SSE needs does not cut slow uploads.
func (s *server) imagebedUpload(w http.ResponseWriter, r *http.Request) {
	started := time.Now()
	elapsed := func() int64 { return time.Since(started).Milliseconds() }
	if s.imagebed == nil {
		writeImagebedError(w, http.StatusServiceUnavailable, "imagebed upload is not configured", "", 0, elapsed())
		return
	}
	cfg := s.imagebed.Config()
	r.Body = http.MaxBytesReader(w, r.Body, s.imagebed.MaxBodyBytes())
	// A delivery copy can be several megabytes of base64; give the body read a
	// clear deadline of its own (localhost transfers finish in milliseconds).
	controller := http.NewResponseController(w)
	_ = controller.SetReadDeadline(time.Now().Add(2 * time.Minute))
	var in imagebedUploadRequest
	if err := json.NewDecoder(r.Body).Decode(&in); err != nil {
		var maxErr *http.MaxBytesError
		if errors.As(err, &maxErr) {
			writeImagebedError(w, http.StatusRequestEntityTooLarge, "request body too large", "", 0, elapsed())
			return
		}
		writeImagebedError(w, http.StatusBadRequest, "bad request: "+err.Error(), "", 0, elapsed())
		return
	}
	// Drain the remaining JSON body so net/http can start its background read
	// and cancel r.Context() promptly when Python times out and disconnects.
	// Without this a canceled caller could leave the gateway retrying in the
	// background and uploading a duplicate after Python fell back.
	_, _ = io.Copy(io.Discard, r.Body)
	// Remember the target for the health watchdog even if the upload itself
	// later fails validation.
	s.watch.RememberTarget(in.BaseURL, in.APIPath)
	timeoutSeconds := in.TimeoutSecs
	if timeoutSeconds < 0 || timeoutSeconds != timeoutSeconds {
		timeoutSeconds = 0 // non-finite/negative -> uploader default
	}
	if timeoutSeconds > float64(imagebed.MaxAttemptTimeout/time.Second) {
		timeoutSeconds = float64(imagebed.MaxAttemptTimeout / time.Second)
	}
	timeout := s.imagebed.ResolveTimeout(time.Duration(timeoutSeconds * float64(time.Second)))
	_ = controller.SetWriteDeadline(time.Now().Add(s.imagebed.TotalBudget(timeout) + 15*time.Second))

	req := imagebed.Request{
		Rel:         in.Rel,
		BaseURL:     in.BaseURL,
		APIPath:     in.APIPath,
		Token:       in.Token,
		PublicBase:  in.PublicBase,
		Timeout:     timeout,
		Filename:    in.Filename,
		ContentType: in.ContentType,
	}
	if in.ContentB64 != "" {
		raw, decodeErr := base64.StdEncoding.DecodeString(strings.TrimSpace(in.ContentB64))
		if decodeErr != nil {
			writeImagebedError(w, http.StatusBadRequest, "invalid content_b64: "+decodeErr.Error(), in.Rel, 0, elapsed())
			return
		}
		if int64(len(raw)) > cfg.MaxFileBytes {
			writeImagebedError(
				w,
				http.StatusRequestEntityTooLarge,
				fmt.Sprintf("inline image is %d bytes (limit %d)", len(raw), cfg.MaxFileBytes),
				in.Rel,
				0,
				elapsed(),
			)
			return
		}
		req.Data = raw
	}

	res, err := s.imagebed.Upload(r.Context(), req)
	if err != nil {
		if r.Context().Err() != nil {
			// Python timed out or disconnected; the derived context already
			// aborted the image-bed request and there is nobody left to answer.
			return
		}
		writeImagebedError(w, imagebedErrorStatus(err), err.Error(), res.Rel, res.Attempts, elapsed())
		return
	}
	reply(w, imagebedUploadResponse{
		OK:        true,
		URL:       res.URL,
		Rel:       res.Rel,
		Attempts:  res.Attempts,
		ElapsedMs: elapsed(),
		ID:        res.ID,
		Path:      res.Path,
		ThumbURL:  res.ThumbURL,
		MIME:      res.MIME,
		Size:      res.Size,
		Width:     res.Width,
		Height:    res.Height,
	})
}

// imagebedHealth handles GET /v1/imagebed/health?base_url=...&api_path=....
// It calls the PHP action=health endpoint (which needs no token) so operators
// can observe connectivity from inside the gateway.
func (s *server) imagebedHealth(w http.ResponseWriter, r *http.Request) {
	started := time.Now()
	elapsed := func() int64 { return time.Since(started).Milliseconds() }
	if s.imagebed == nil {
		writeImagebedError(w, http.StatusServiceUnavailable, "imagebed upload is not configured", "", 0, elapsed())
		return
	}
	query := r.URL.Query()
	s.watch.RememberTarget(query.Get("base_url"), query.Get("api_path"))
	health, err := s.imagebed.Health(r.Context(), query.Get("base_url"), query.Get("api_path"), "")
	if err != nil {
		if r.Context().Err() != nil {
			return
		}
		writeImagebedError(w, imagebedErrorStatus(err), err.Error(), "", 0, elapsed())
		return
	}
	reply(w, map[string]any{
		"ok":         true,
		"health":     health,
		"elapsed_ms": elapsed(),
	})
}

// imagebedUsage handles POST /v1/imagebed/usage (alias: POST /v1/imagebed/stats).
// It calls PHP action=stats with X-Api-Token and returns the same normalized
// usage object as image_storage_service._normalize_imagebed_usage.
func (s *server) imagebedUsage(w http.ResponseWriter, r *http.Request) {
	started := time.Now()
	elapsed := func() int64 { return time.Since(started).Milliseconds() }
	if s.imagebed == nil {
		writeImagebedError(w, http.StatusServiceUnavailable, "imagebed is not configured", "", 0, elapsed())
		return
	}
	var in imagebedOpsRequest
	if !decodeImagebedRequest(w, r, &in, elapsed()) {
		return
	}
	s.watch.RememberTarget(in.BaseURL, in.APIPath)
	usage, err := s.imagebed.Usage(r.Context(), in.BaseURL, in.APIPath, in.Token)
	if err != nil {
		writeImagebedOpError(w, r, err, elapsed())
		return
	}
	s.watch.RecordUsage()
	reply(w, imagebedOpsResponse{OK: true, Data: usage, ElapsedMs: elapsed()})
}

// imagebedCleanup handles POST /v1/imagebed/cleanup.  It mirrors
// ImagebedClient.cleanup(): form fields max_mb/retention_hours, clamped >= 0,
// and returns {removed, freed_mb, after} with the after snapshot normalized.
func (s *server) imagebedCleanup(w http.ResponseWriter, r *http.Request) {
	started := time.Now()
	elapsed := func() int64 { return time.Since(started).Milliseconds() }
	if s.imagebed == nil {
		writeImagebedError(w, http.StatusServiceUnavailable, "imagebed is not configured", "", 0, elapsed())
		return
	}
	var in imagebedCleanupRequest
	if !decodeImagebedRequest(w, r, &in, elapsed()) {
		return
	}
	s.watch.RememberTarget(in.BaseURL, in.APIPath)
	cleanupStarted := time.Now()
	result, err := s.imagebed.Cleanup(
		r.Context(),
		in.BaseURL,
		in.APIPath,
		in.Token,
		in.MaxMB,
		in.RetentionHours,
	)
	cleanupElapsed := time.Since(cleanupStarted)
	// Record both success and failure so /v1/ops/summary can show the last
	// cleanup outcome; the token is passed only for error redaction.
	s.watch.RecordCleanup(result, err, cleanupElapsed, in.Token)
	if err != nil {
		writeImagebedOpError(w, r, err, elapsed())
		return
	}
	reply(w, imagebedOpsResponse{OK: true, Data: result, ElapsedMs: elapsed()})
}

// imagebedDelete handles POST /v1/imagebed/delete.  id and path are passed as
// form fields exactly like ImagebedClient.delete(); at least one is required.
func (s *server) imagebedDelete(w http.ResponseWriter, r *http.Request) {
	started := time.Now()
	elapsed := func() int64 { return time.Since(started).Milliseconds() }
	if s.imagebed == nil {
		writeImagebedError(w, http.StatusServiceUnavailable, "imagebed is not configured", "", 0, elapsed())
		return
	}
	var in imagebedDeleteRequest
	if !decodeImagebedRequest(w, r, &in, elapsed()) {
		return
	}
	s.watch.RememberTarget(in.BaseURL, in.APIPath)
	result, err := s.imagebed.Delete(r.Context(), in.BaseURL, in.APIPath, in.Token, in.ID, in.Path)
	if err != nil {
		writeImagebedOpError(w, r, err, elapsed())
		return
	}
	reply(w, imagebedOpsResponse{OK: true, Data: result, ElapsedMs: elapsed()})
}

// --- handlers ----------------------------------------------------------------

// upsertInput is the wire shape shared by POST /v1/accounts/upsert and the
// batched POST /v1/accounts/upsert-batch ({"accounts":[...]}).
type upsertInput struct {
	Token        string  `json:"token"`
	Plan         string  `json:"plan"`
	Source       string  `json:"source"`
	Ready        bool    `json:"ready"`
	Status       string  `json:"status"`
	Quota        int     `json:"quota"`
	QuotaUnknown bool    `json:"quota_unknown"`
	LastUsedAt   *string `json:"last_used_at"`
	RestoreAt    *string `json:"restore_at"`
}

func (in upsertInput) bucket() scheduler.Bucket {
	return scheduler.Bucket{
		Plan:   strings.ToLower(in.Plan),
		Source: strings.ToLower(in.Source),
	}
}

func (in upsertInput) storeAccount() store.Account {
	status := in.Status
	if status == "" {
		if in.Ready {
			status = "normal"
		} else {
			status = "disabled"
		}
	}
	acc := store.Account{
		AccessToken:  in.Token,
		Plan:         strings.ToLower(in.Plan),
		Source:       strings.ToLower(in.Source),
		Status:       status,
		Quota:        in.Quota,
		QuotaUnknown: in.QuotaUnknown,
	}
	if in.LastUsedAt != nil {
		if t, err := time.Parse(time.RFC3339, *in.LastUsedAt); err == nil {
			acc.LastUsedAt = &t
		}
	}
	if in.RestoreAt != nil {
		if t, err := time.Parse(time.RFC3339, *in.RestoreAt); err == nil {
			acc.RestoreAt = &t
		}
	}
	return acc
}

const maxUpsertBatch = 1000

func (s *server) upsert(w http.ResponseWriter, r *http.Request) {
	var in upsertInput
	if !decode(w, r, &in) {
		return
	}
	changed := s.ix.Upsert(in.Token, in.bucket(), in.Ready)
	if s.st != nil {
		acc := in.storeAccount()
		if err := s.st.Upsert(r.Context(), acc); err != nil {
			log.Printf("store upsert %s: %v", in.Token[:min(8, len(in.Token))], err)
		}
	}
	reply(w, map[string]bool{"changed": changed})
}

// upsertBatch handles POST /v1/accounts/upsert-batch: full-pool syncs send
// 200 accounts per request instead of ~8.4k individual HTTP calls/transactions.
func (s *server) upsertBatch(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Accounts []upsertInput `json:"accounts"`
	}
	if !decode(w, r, &in) {
		return
	}
	if len(in.Accounts) > maxUpsertBatch {
		http.Error(w, "too many accounts in one batch", http.StatusBadRequest)
		return
	}
	accepted := 0
	changed := 0
	skipped := 0
	stored := make([]store.Account, 0, len(in.Accounts))
	for _, item := range in.Accounts {
		if strings.TrimSpace(item.Token) == "" {
			skipped++
			continue
		}
		accepted++
		if s.ix.Upsert(item.Token, item.bucket(), item.Ready) {
			changed++
		}
		if s.st != nil {
			stored = append(stored, item.storeAccount())
		}
	}
	if s.st != nil && len(stored) > 0 {
		written, err := s.st.UpsertMany(r.Context(), stored)
		if err != nil {
			log.Printf("store batch upsert (%d rows, %d written): %v", len(stored), written, err)
			http.Error(w, "store batch upsert failed", http.StatusInternalServerError)
			return
		}
	}
	reply(w, map[string]any{
		"ok":       true,
		"upserted": accepted,
		"changed":  changed,
		"skipped":  skipped,
	})
}

func min(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func (s *server) remove(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Token string `json:"token"`
	}
	if !decode(w, r, &in) {
		return
	}
	removed := s.ix.Remove(in.Token)
	if s.st != nil && removed {
		if err := s.st.Delete(r.Context(), in.Token); err != nil {
			log.Printf("store delete %s: %v", in.Token[:min(8, len(in.Token))], err)
		}
	}
	reply(w, map[string]bool{"removed": removed})
}

// retain prunes stale accounts after a complete Python snapshot sync.
//
// The sync upserts every current account (refreshing updated_at), so rows older
// than a cutoff just before the sync started belong to accounts that no longer
// exist locally (old pool generations / rotated credentials).  Leaving them in
// the gateway pool made leases hand out revoked tokens, causing auth failures
// and gateway bypass windows under batch revocation.
func (s *server) retain(w http.ResponseWriter, r *http.Request) {
	var in struct {
		UpdatedBefore string `json:"updated_before"`
	}
	if !decode(w, r, &in) {
		return
	}
	raw := strings.TrimSpace(in.UpdatedBefore)
	cutoff, err := time.Parse(time.RFC3339, raw)
	if raw == "" || err != nil {
		http.Error(w, "updated_before must be an RFC3339 timestamp", http.StatusBadRequest)
		return
	}
	// Never allow a future/near-now cutoff: a bad clock or buggy caller must not
	// be able to wipe the pool that is being synced right now.
	if cutoff.After(time.Now().Add(-30 * time.Second)) {
		http.Error(w, "updated_before must be at least 30s in the past", http.StatusBadRequest)
		return
	}
	if s.st == nil {
		http.Error(w, "account store is not configured", http.StatusServiceUnavailable)
		return
	}
	removed, err := s.st.RetainUpdatedBefore(r.Context(), cutoff)
	if err != nil {
		log.Printf("store retain updated_before=%s: %v", raw, err)
		http.Error(w, "store retain failed", http.StatusInternalServerError)
		return
	}
	schedulerRemoved := 0
	for _, token := range removed {
		if s.ix.Remove(token) {
			schedulerRemoved++
		}
	}
	reply(w, map[string]any{
		"ok":                true,
		"removed":           len(removed),
		"scheduler_removed": schedulerRemoved,
		"updated_before":    cutoff.UTC().Format(time.RFC3339),
	})
}

func (s *server) acquire(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Plans    []string `json:"plans"`
		Sources  []string `json:"sources"`
		Excluded []string `json:"excluded"`
		Limit    int      `json:"limit"`
	}
	if !decode(w, r, &in) {
		return
	}
	excluded := map[string]struct{}{}
	for _, t := range in.Excluded {
		excluded[t] = struct{}{}
	}
	tok, ok := s.ix.Acquire(set(in.Plans), set(in.Sources), excluded, in.Limit)
	reply(w, map[string]any{"ok": ok, "token": tok})
}

func (s *server) release(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Token string `json:"token"`
		Limit int    `json:"limit"`
	}
	if !decode(w, r, &in) {
		return
	}
	s.ix.Release(in.Token, in.Limit)
	reply(w, map[string]bool{"ok": true})
}

func (s *server) stats(w http.ResponseWriter, _ *http.Request) {
	out := map[string]any{"index": s.ix.Stats()}
	if s.st != nil {
		if counts, err := s.st.CountByStatus(context.Background()); err == nil {
			out["db"] = counts
		}
	}
	reply(w, out)
}

// opsSummary handles GET /v1/ops/summary: one aggregated view for load
// dashboards / incident response.  It reuses scheduler.Stats (the exact same
// struct /v1/stats serializes) and the image-bed watchdog snapshot; keys are
// stable and additive:
//
//	ok            always true on a 200 response
//	uptime_secs   gateway process uptime (0 in legacy test servers without startedAt)
//	db            status counts; null when DATABASE_URL is unset or the query fails
//	index         same object as /v1/stats "index"
//	imagebed      {"watch": {...}, "last_cleanup": {...}|null, "last_usage_at": "..."|null,
//	               "uploads": {...}}
//
// No image-bed history is represented by watch.target=null, watch.last_probe_*=null
// and last_cleanup=null (the watch object itself is always present).
// uploads is always present (zero counters when no upload has run).
type opsImagebedView struct {
	imagebed.ImagebedSnapshot
	Uploads imagebed.UploadStats `json:"uploads"`
}

func (s *server) opsImagebedSummary() opsImagebedView {
	var uploads imagebed.UploadStats
	if s.imagebed != nil {
		uploads = s.imagebed.Stats()
	}
	return opsImagebedView{
		ImagebedSnapshot: s.watch.Snapshot(),
		Uploads:          uploads,
	}
}

func (s *server) opsSummary(w http.ResponseWriter, r *http.Request) {
	var db map[string]int
	if s.st != nil {
		if counts, err := s.st.CountByStatus(r.Context()); err == nil {
			db = counts
		}
	}
	uptime := 0.0
	if !s.startedAt.IsZero() {
		uptime = math.Round(time.Since(s.startedAt).Seconds()*1000) / 1000
		if uptime < 0 {
			uptime = 0
		}
	}
	reply(w, map[string]any{
		"ok":          true,
		"uptime_secs": uptime,
		"db":          db,
		"index":       s.ix.Stats(),
		"imagebed":    s.opsImagebedSummary(),
	})
}

// --- startup -----------------------------------------------------------------

func loadFromDB(ctx context.Context, st *store.Store, ix *scheduler.Index) error {
	accounts, err := st.LoadAll(ctx)
	if err != nil {
		return err
	}
	ready := 0
	for _, a := range accounts {
		isReady := (a.Status == "normal") && (a.QuotaUnknown || a.Quota > 0)
		if a.RestoreAt != nil && a.Status == "limited" {
			if a.RestoreAt.After(time.Now()) {
				isReady = false
			} else {
				isReady = true
			}
		}
		b := scheduler.Bucket{Plan: a.Plan, Source: a.Source}
		ix.Upsert(a.AccessToken, b, isReady)
		if isReady {
			ready++
		}
	}
	log.Printf("gateway: loaded %d accounts (%d ready) from PostgreSQL", len(accounts), ready)
	return nil
}

type storeOpener func(context.Context, string) (*store.Store, error)

// waitForStore retries the PostgreSQL connection until it succeeds or the
// deadline/ctx expires. Deployment recreates the database container and the
// app container together; starting the gateway before PostgreSQL is ready must
// not permanently kill the process.
func waitForStore(
	ctx context.Context,
	dsn string,
	open storeOpener,
	logf func(format string, args ...any),
	initialBackoff time.Duration,
	maxWait time.Duration,
) (*store.Store, error) {
	if initialBackoff <= 0 {
		initialBackoff = 2 * time.Second
	}
	const maxBackoff = 30 * time.Second
	backoff := initialBackoff
	deadline := time.Now().Add(maxWait)
	var lastErr error
	for attempt := 1; ; attempt++ {
		attemptCtx, cancel := context.WithTimeout(ctx, 15*time.Second)
		st, err := open(attemptCtx, dsn)
		cancel()
		if err == nil {
			return st, nil
		}
		lastErr = err
		if time.Now().Add(backoff).After(deadline) {
			return nil, lastErr
		}
		logf("gateway: PostgreSQL not ready (attempt %d): %v; retrying in %s", attempt, err, backoff)
		select {
		case <-ctx.Done():
			return nil, lastErr
		case <-time.After(backoff):
		}
		if backoff < maxBackoff {
			backoff *= 2
			if backoff > maxBackoff {
				backoff = maxBackoff
			}
		}
	}
}

// leaseSweepInterval is how often the gateway proactively expires overdue
// leases when no request is touching the index.  Acquire/Release/Stats also
// expire lazily, so correctness does not depend on this ticker.
const leaseSweepInterval = 30 * time.Second

// leaseTTLFromEnv parses GATEWAY_LEASE_TTL_SECS.
//
//	unset / empty -> default 900s
//	<= 0          -> disabled (0)
//	1..59         -> clamped to 60s
//	> 3600        -> clamped to 3600s
//	invalid       -> log warning + default 900s
//
// The gateway clamps the env value while scheduler.NewIndexWithTTL accepts any
// positive duration so tests can use short TTLs without waiting minutes.
func leaseTTLFromEnv(logf func(string, ...any)) time.Duration {
	raw := strings.TrimSpace(os.Getenv("GATEWAY_LEASE_TTL_SECS"))
	if raw == "" {
		return scheduler.DefaultLeaseTTL
	}
	seconds, err := strconv.Atoi(raw)
	if err != nil {
		if logf != nil {
			logf(
				"gateway: invalid GATEWAY_LEASE_TTL_SECS=%q, using default %s",
				raw,
				scheduler.DefaultLeaseTTL,
			)
		}
		return scheduler.DefaultLeaseTTL
	}
	if seconds <= 0 {
		return 0
	}
	ttl := time.Duration(seconds) * time.Second
	if ttl < scheduler.MinLeaseTTL {
		ttl = scheduler.MinLeaseTTL
	}
	if ttl > scheduler.MaxLeaseTTL {
		ttl = scheduler.MaxLeaseTTL
	}
	return ttl
}

// healthIntervalFromEnv parses IMAGEBED_HEALTH_INTERVAL_SECS.
//
//	unset / empty -> default 60s
//	<= 0          -> disabled (0)
//	1..4          -> clamped to 5s
//	> 3600        -> clamped to 3600s
//	invalid       -> log warning + default 60s
func healthIntervalFromEnv(logf func(string, ...any)) time.Duration {
	raw := strings.TrimSpace(os.Getenv("IMAGEBED_HEALTH_INTERVAL_SECS"))
	if raw == "" {
		return imagebed.DefaultHealthInterval
	}
	seconds, err := strconv.Atoi(raw)
	if err != nil {
		if logf != nil {
			logf(
				"gateway: invalid IMAGEBED_HEALTH_INTERVAL_SECS=%q, using default %s",
				raw,
				imagebed.DefaultHealthInterval,
			)
		}
		return imagebed.DefaultHealthInterval
	}
	if seconds <= 0 {
		return 0
	}
	interval := time.Duration(seconds) * time.Second
	if interval < imagebed.MinHealthInterval {
		interval = imagebed.MinHealthInterval
	}
	if interval > imagebed.MaxHealthInterval {
		interval = imagebed.MaxHealthInterval
	}
	return interval
}

// runLeaseSweeper calls ExpireLeases on a fixed interval until ctx is done or
// the process exits.  The gateway starts it only when the lease TTL is > 0.
func runLeaseSweeper(ctx context.Context, ix *scheduler.Index, interval time.Duration) {
	if interval <= 0 {
		interval = leaseSweepInterval
	}
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			ix.ExpireLeases()
		}
	}
}

// leaseTokenPrefix masks an account access token for logs.  Only the first
// eight characters are kept, matching the existing store error log style.
func leaseTokenPrefix(token string) string {
	if len(token) <= 8 {
		return token
	}
	return token[:8] + "…"
}

// logLeaseExpired emits one lease_expired line per expiry pass (batch), with
// token prefixes rather than full credentials.  The Expired counter in
// /v1/stats is the machine-readable counterpart.
func logLeaseExpired(expired []scheduler.ExpiredLease, logf func(string, ...any)) {
	if len(expired) == 0 || logf == nil {
		return
	}
	prefixes := make([]string, 0, len(expired))
	oldest := time.Duration(0)
	for _, event := range expired {
		prefixes = append(prefixes, leaseTokenPrefix(event.Token))
		if event.Age > oldest {
			oldest = event.Age
		}
	}
	if len(prefixes) > 8 {
		prefixes = append(prefixes[:8], "…")
	}
	logf(
		"gateway: lease_expired count=%d tokens=%s oldest_age=%.1fs",
		len(expired),
		strings.Join(prefixes, ","),
		oldest.Seconds(),
	)
}

// newLeaseIndex builds the gateway's scheduler index with the configured TTL
// and the lease_expired log hook.  Tests use it to assert the log wiring.
func newLeaseIndex(leaseTTL time.Duration, logf func(string, ...any)) *scheduler.Index {
	ix := scheduler.NewIndexWithTTL(32, leaseTTL)
	ix.SetExpireHook(func(expired []scheduler.ExpiredLease) {
		logLeaseExpired(expired, logf)
	})
	return ix
}

func main() {
	// SIGTERM/SIGINT drain the HTTP server instead of dropping in-flight
	// requests/streams; the lease sweeper and image-bed watchdog stop via ctx.
	rootCtx, stopSignals := signal.NotifyContext(
		context.Background(),
		syscall.SIGTERM,
		syscall.SIGINT,
	)
	defer stopSignals()

	token := os.Getenv("GATEWAY_TOKEN")
	if len(token) < 16 {
		log.Fatal("GATEWAY_TOKEN must be set to at least 16 characters")
	}
	addr := os.Getenv("GATEWAY_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8081"
	}
	startedAt := time.Now()

	leaseTTL := leaseTTLFromEnv(log.Printf)
	ix := newLeaseIndex(leaseTTL, log.Printf)
	if leaseTTL > 0 {
		log.Printf(
			"gateway: lease ttl=%s sweep=%s (GATEWAY_LEASE_TTL_SECS)",
			leaseTTL,
			leaseSweepInterval,
		)
		go runLeaseSweeper(rootCtx, ix, leaseSweepInterval)
	} else {
		log.Println(
			"gateway: lease ttl=disabled (GATEWAY_LEASE_TTL_SECS<=0); leases never expire automatically",
		)
	}
	var st *store.Store

	if dsn := os.Getenv("DATABASE_URL"); dsn != "" {
		var err error
		st, err = waitForStore(rootCtx, dsn, store.New, log.Printf, 2*time.Second, 2*time.Minute)
		if err != nil {
			log.Fatalf("gateway: connect to PostgreSQL: %v", err)
		}
		defer st.Close()
		ctx, cancel := context.WithTimeout(rootCtx, 60*time.Second)
		defer cancel()
		if err = loadFromDB(ctx, st, ix); err != nil {
			log.Fatalf("gateway: load accounts: %v", err)
		}
	} else {
		log.Println("gateway: DATABASE_URL not set, running with in-memory index only")
	}

	imagebedConfig := imagebed.ConfigFromEnv()
	imagebedConfig.Logf = log.Printf
	uploader := imagebed.NewUploader(imagebedConfig)
	defer uploader.Close()
	imagebedConfig = uploader.Config()
	log.Printf(
		"gateway: imagebed upload root=%s concurrency=%d max_attempts=%d retry_delays=%v timeout=%s ops_timeout=%s",
		imagebedConfig.Root,
		imagebedConfig.Concurrency,
		imagebedConfig.MaxAttempts,
		imagebedConfig.RetryDelays,
		imagebedConfig.DefaultTimeout,
		imagebedConfig.OpsTimeout,
	)
	if imagebedConfig.Adaptive {
		log.Printf(
			"gateway: imagebed adaptive uploads min=%d max=%d interval=%s",
			imagebedConfig.MinConcurrency,
			imagebedConfig.MaxConcurrency,
			imagebedConfig.AdaptiveInterval,
		)
	}
	healthInterval := healthIntervalFromEnv(log.Printf)
	watch := imagebed.NewWatchdog(
		uploader,
		healthInterval,
		os.Getenv("IMAGEBED_HEALTH_BASE_URL"),
		os.Getenv("IMAGEBED_HEALTH_API_PATH"),
		log.Printf,
	)
	if healthInterval > 0 {
		if target := watch.Target(); target != nil {
			log.Printf(
				"gateway: imagebed health watchdog interval=%s target=%s%s",
				healthInterval,
				target.BaseURL,
				target.APIPath,
			)
		} else {
			log.Printf(
				"gateway: imagebed health watchdog interval=%s target=unset (learns from first /v1/imagebed/* request)",
				healthInterval,
			)
		}
		go watch.Run(rootCtx)
	} else {
		log.Println(
			"gateway: imagebed health watchdog disabled (IMAGEBED_HEALTH_INTERVAL_SECS<=0)",
		)
	}
	s := &server{
		ix:        ix,
		st:        st,
		token:     token,
		imagebed:  uploader,
		watch:     watch,
		startedAt: startedAt,
	}
	mux := newMux(s)
	srv := &http.Server{
		Addr:              addr,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
		// SSE streams can run for 5+ minutes; write timeout must exceed that.
		// The image-bed handler extends its own write deadline per request
		// (http.ResponseController) so uploads may run up to the retry budget
		// without changing this SSE-oriented default.
		ReadTimeout:  315 * time.Second,
		WriteTimeout: 315 * time.Second,
		IdleTimeout:  120 * time.Second,
	}
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		log.Fatalf("gateway: listen %s: %v", addr, err)
	}
	log.Printf("gateway listening on %s", ln.Addr())
	if err := serveAndWait(
		rootCtx,
		srv,
		ln,
		shutdownTimeoutFromEnv(),
		log.Printf,
	); err != nil {
		log.Fatalf("gateway: serve: %v", err)
	}
	log.Printf("gateway: stopped cleanly")
}

// serveAndWait runs srv.Serve on ln and drains in-flight requests when ctx is
// cancelled (SIGTERM/SIGINT).  Shutdown is bounded by shutdownTimeout; a stuck
// connection is force-closed after the drain deadline.
func serveAndWait(
	ctx context.Context,
	srv *http.Server,
	ln net.Listener,
	shutdownTimeout time.Duration,
	logf func(string, ...any),
) error {
	errCh := make(chan error, 1)
	go func() {
		errCh <- srv.Serve(ln)
	}()
	select {
	case err := <-errCh:
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return err
	case <-ctx.Done():
		if logf != nil {
			logf("gateway: shutdown requested; draining (timeout=%s)", shutdownTimeout)
		}
		drainCtx, cancel := context.WithTimeout(context.Background(), shutdownTimeout)
		defer cancel()
		if err := srv.Shutdown(drainCtx); err != nil {
			if logf != nil {
				logf("gateway: graceful drain incomplete: %v; closing", err)
			}
			_ = srv.Close()
		}
		err := <-errCh
		if err == nil || errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return err
	}
}

// shutdownTimeoutFromEnv reads GATEWAY_SHUTDOWN_TIMEOUT_SECS (default 8s,
// clamped to 1..30s).  Docker's default stop grace period is 10s.
func shutdownTimeoutFromEnv() time.Duration {
	raw := strings.TrimSpace(os.Getenv("GATEWAY_SHUTDOWN_TIMEOUT_SECS"))
	if raw == "" {
		return 8 * time.Second
	}
	secs, err := strconv.ParseFloat(raw, 64)
	if err != nil || secs <= 0 {
		return 8 * time.Second
	}
	if secs < 1 {
		secs = 1
	}
	if secs > 30 {
		secs = 30
	}
	return time.Duration(secs * float64(time.Second))
}

// newMux wires every gateway route.  Keeping it in one place lets tests use the
// real routing table instead of a hand-built subset.
func newMux(s *server) *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		reply(w, map[string]bool{"ok": true})
	})
	mux.HandleFunc("GET /v1/stats", s.auth(s.stats))
	// Lease-focused alias for dashboards; same payload/auth as /v1/stats.
	mux.HandleFunc("GET /v1/lease/stats", s.auth(s.stats))
	// Aggregated ops view for load dashboards / incident response.
	mux.HandleFunc("GET /v1/ops/summary", s.auth(s.opsSummary))
	mux.HandleFunc("POST /v1/accounts/upsert", s.auth(s.upsert))
	mux.HandleFunc("POST /v1/accounts/upsert-batch", s.auth(s.upsertBatch))
	mux.HandleFunc("POST /v1/accounts/remove", s.auth(s.remove))
	mux.HandleFunc("POST /v1/accounts/retain", s.auth(s.retain))
	mux.HandleFunc("POST /v1/lease/acquire", s.auth(s.acquire))
	mux.HandleFunc("POST /v1/lease/release", s.auth(s.release))
	// Upstream proxy: Python delegates SSE streams and conversation polling here.
	// Auth reuses the same GATEWAY_TOKEN via X-Gateway-Token header.
	mux.HandleFunc("POST /v1/upstream/stream", s.upstreamAuth(upstream.StreamHandler))
	mux.HandleFunc("POST /v1/upstream/poll", s.upstreamAuth(upstream.PollHandler))
	// Image-bed upload: Python's async worker delegates slow uploads here and
	// falls back to services/imagebed_client.py on any non-2xx/failure.
	mux.HandleFunc("POST /v1/imagebed/upload", s.imagebedAuth(s.imagebedUpload))
	mux.HandleFunc("GET /v1/imagebed/health", s.imagebedAuth(s.imagebedHealth))
	// Image-bed operations: Python prefers these over the direct PHP client and
	// falls back once on any non-2xx/failure (single attempt, no retry storm).
	mux.HandleFunc("POST /v1/imagebed/usage", s.imagebedAuth(s.imagebedUsage))
	mux.HandleFunc("POST /v1/imagebed/stats", s.imagebedAuth(s.imagebedUsage)) // alias
	mux.HandleFunc("POST /v1/imagebed/cleanup", s.imagebedAuth(s.imagebedCleanup))
	mux.HandleFunc("POST /v1/imagebed/delete", s.imagebedAuth(s.imagebedDelete))
	return mux
}
