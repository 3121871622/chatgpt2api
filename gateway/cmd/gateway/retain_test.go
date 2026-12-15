package main

import (
	"net/http"
	"testing"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/scheduler"
)

func TestRetainRequiresAuthAndValidCutoff(t *testing.T) {
	s := &server{ix: scheduler.NewIndex(8), token: testToken}
	h := newMux(s)

	if rec := call(h, "POST", "/v1/accounts/retain", "", `{"updated_before":"2026-12-16T00:00:00Z"}`); rec.Code != http.StatusUnauthorized {
		t.Fatalf("missing auth: got %d body=%s", rec.Code, rec.Body.String())
	}
	for _, body := range []string{
		`{bad json`,
		`{}`,
		`{"updated_before":""}`,
		`{"updated_before":"not-a-time"}`,
		`{"updated_before":"2026-12-16 00:00:00"}`,
	} {
		if rec := call(h, "POST", "/v1/accounts/retain", testToken, body); rec.Code != http.StatusBadRequest {
			t.Fatalf("body %q: want 400, got %d body=%s", body, rec.Code, rec.Body.String())
		}
	}
	// A cutoff that is not at least 30s in the past must be rejected: a bad
	// clock or caller bug must never be able to wipe the pool being synced.
	recent := time.Now().UTC().Format(time.RFC3339)
	if rec := call(h, "POST", "/v1/accounts/retain", testToken, `{"updated_before":"`+recent+`"}`); rec.Code != http.StatusBadRequest {
		t.Fatalf("recent cutoff: want 400, got %d body=%s", rec.Code, rec.Body.String())
	}
}

func TestRetainWithoutStoreReturns503(t *testing.T) {
	s := &server{ix: scheduler.NewIndex(8), token: testToken}
	h := newMux(s)
	old := time.Now().UTC().Add(-10 * time.Minute).Format(time.RFC3339)
	rec := call(h, "POST", "/v1/accounts/retain", testToken, `{"updated_before":"`+old+`"}`)
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("no store: want 503, got %d body=%s", rec.Code, rec.Body.String())
	}
}
