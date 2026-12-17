package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"testing"
)

func TestUpsertBatchIndexesAccountsAndSkipsEmptyTokens(t *testing.T) {
	h := newTestMux()
	body := `{"accounts":[` +
		`{"token":"batch-a","plan":"Free","source":"Web","ready":true},` +
		`{"token":"batch-b","plan":"Plus","source":"Web","ready":true},` +
		`{"token":"   ","ready":true}]}`
	rec := call(h, "POST", "/v1/accounts/upsert-batch", testToken, body)
	if rec.Code != http.StatusOK {
		t.Fatalf("batch upsert: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}
	var got struct {
		OK       bool `json:"ok"`
		Upserted int  `json:"upserted"`
		Changed  int  `json:"changed"`
		Skipped  int  `json:"skipped"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &got); err != nil {
		t.Fatalf("decode response: %v", err)
	}
	if !got.OK || got.Upserted != 2 || got.Changed != 2 || got.Skipped != 1 {
		t.Fatalf("unexpected batch reply: %+v body=%s", got, rec.Body.String())
	}

	seen := map[string]bool{}
	for i := 0; i < 2; i++ {
		rec := call(h, "POST", "/v1/lease/acquire", testToken, `{"limit":1}`)
		var lease struct {
			OK    bool   `json:"ok"`
			Token string `json:"token"`
		}
		if err := json.Unmarshal(rec.Body.Bytes(), &lease); err != nil || !lease.OK {
			t.Fatalf("acquire #%d after batch upsert failed: %+v err=%v body=%s", i, lease, err, rec.Body.String())
		}
		seen[lease.Token] = true
	}
	if !seen["batch-a"] || !seen["batch-b"] {
		t.Fatalf("batch accounts not leaseable: %v", seen)
	}
}

func TestUpsertBatchRejectsOversizedBatchAndRequiresAuth(t *testing.T) {
	h := newTestMux()
	if rec := call(h, "POST", "/v1/accounts/upsert-batch", "", `{"accounts":[]}`); rec.Code != http.StatusUnauthorized {
		t.Fatalf("missing auth: want 401, got %d", rec.Code)
	}
	var b strings.Builder
	b.WriteString(`{"accounts":[`)
	for i := 0; i <= maxUpsertBatch; i++ {
		if i > 0 {
			b.WriteByte(',')
		}
		fmt.Fprintf(&b, `{"token":"t-%d","ready":true}`, i)
	}
	b.WriteString(`]}`)
	rec := call(h, "POST", "/v1/accounts/upsert-batch", testToken, b.String())
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("oversized batch: want 400, got %d", rec.Code)
	}
}

func TestUpsertBatchEmptyListIsNoop(t *testing.T) {
	h := newTestMux()
	rec := call(h, "POST", "/v1/accounts/upsert-batch", testToken, `{"accounts":[]}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("empty batch: want 200, got %d body=%s", rec.Code, rec.Body.String())
	}
	if !strings.Contains(rec.Body.String(), `"upserted":0`) {
		t.Fatalf("empty batch reply: %s", rec.Body.String())
	}
}
