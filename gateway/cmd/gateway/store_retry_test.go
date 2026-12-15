package main

import (
	"context"
	"errors"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/3121871622/chatgpt2api/gateway/internal/store"
)

func TestWaitForStoreSucceedsAfterRetries(t *testing.T) {
	var attempts atomic.Int32
	open := func(context.Context, string) (*store.Store, error) {
		if attempts.Add(1) < 3 {
			return nil, errors.New("connection refused")
		}
		return &store.Store{}, nil
	}
	var logs []string
	st, err := waitForStore(context.Background(), "dsn", open, func(format string, args ...any) {
		logs = append(logs, format)
	}, 5*time.Millisecond, time.Second)
	if err != nil {
		t.Fatalf("expected success, got %v", err)
	}
	if st == nil {
		t.Fatal("expected non-nil store")
	}
	if got := attempts.Load(); got != 3 {
		t.Fatalf("attempts = %d, want 3", got)
	}
	if len(logs) != 2 {
		t.Fatalf("retry logs = %d, want 2", len(logs))
	}
	if !strings.Contains(logs[0], "PostgreSQL not ready") {
		t.Fatalf("unexpected log %q", logs[0])
	}
}

func TestWaitForStoreGivesUpAfterMaxWait(t *testing.T) {
	var attempts atomic.Int32
	open := func(context.Context, string) (*store.Store, error) {
		attempts.Add(1)
		return nil, errors.New("still down")
	}
	start := time.Now()
	st, err := waitForStore(context.Background(), "dsn", open, func(string, ...any) {}, 20*time.Millisecond, 80*time.Millisecond)
	if err == nil {
		t.Fatal("expected error")
	}
	if st != nil {
		t.Fatal("expected nil store")
	}
	if got := attempts.Load(); got < 2 {
		t.Fatalf("attempts = %d, want at least 2", got)
	}
	if elapsed := time.Since(start); elapsed > 2*time.Second {
		t.Fatalf("waitForStore took too long: %s", elapsed)
	}
}

func TestWaitForStoreStopsOnContextCancel(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	var attempts atomic.Int32
	open := func(context.Context, string) (*store.Store, error) {
		if attempts.Add(1) == 1 {
			cancel()
		}
		return nil, errors.New("down")
	}
	_, err := waitForStore(ctx, "dsn", open, func(string, ...any) {}, 5*time.Second, 10*time.Second)
	if err == nil {
		t.Fatal("expected error")
	}
	if got := attempts.Load(); got != 1 {
		t.Fatalf("attempts = %d, want 1", got)
	}
}
