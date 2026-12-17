package main

import (
	"context"
	"net"
	"net/http"
	"testing"
	"time"
)

func TestShutdownTimeoutFromEnv(t *testing.T) {
	t.Setenv("GATEWAY_SHUTDOWN_TIMEOUT_SECS", "")
	if got := shutdownTimeoutFromEnv(); got != 8*time.Second {
		t.Fatalf("default shutdown timeout: want 8s, got %s", got)
	}
	t.Setenv("GATEWAY_SHUTDOWN_TIMEOUT_SECS", "15")
	if got := shutdownTimeoutFromEnv(); got != 15*time.Second {
		t.Fatalf("configured shutdown timeout: want 15s, got %s", got)
	}
	t.Setenv("GATEWAY_SHUTDOWN_TIMEOUT_SECS", "0.2")
	if got := shutdownTimeoutFromEnv(); got != time.Second {
		t.Fatalf("clamped low shutdown timeout: want 1s, got %s", got)
	}
	t.Setenv("GATEWAY_SHUTDOWN_TIMEOUT_SECS", "999")
	if got := shutdownTimeoutFromEnv(); got != 30*time.Second {
		t.Fatalf("clamped high shutdown timeout: want 30s, got %s", got)
	}
	t.Setenv("GATEWAY_SHUTDOWN_TIMEOUT_SECS", "bogus")
	if got := shutdownTimeoutFromEnv(); got != 8*time.Second {
		t.Fatalf("invalid shutdown timeout: want default 8s, got %s", got)
	}
}

func TestServeAndWaitDrainsInFlightRequest(t *testing.T) {
	started := make(chan struct{}, 1)
	handler := http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		started <- struct{}{}
		time.Sleep(150 * time.Millisecond)
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("drained"))
	})
	srv := &http.Server{Handler: handler}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() {
		done <- serveAndWait(ctx, srv, ln, 3*time.Second, nil)
	}()

	type result struct {
		status int
		body   string
	}
	respCh := make(chan result, 1)
	go func() {
		resp, err := http.Get("http://" + ln.Addr().String())
		if err != nil {
			respCh <- result{status: -1}
			return
		}
		defer resp.Body.Close()
		buf := make([]byte, 32)
		n, _ := resp.Body.Read(buf)
		respCh <- result{status: resp.StatusCode, body: string(buf[:n])}
	}()
	select {
	case <-started:
	case <-time.After(3 * time.Second):
		t.Fatal("request never reached handler")
	}
	// Signal shutdown while the handler is still in flight: serveAndWait must
	// wait for it instead of dropping the connection.
	cancel()
	select {
	case got := <-respCh:
		if got.status != http.StatusOK || got.body != "drained" {
			t.Fatalf("in-flight request not drained: %+v", got)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("in-flight request did not complete during graceful shutdown")
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("serveAndWait returned error: %v", err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("serveAndWait did not return after shutdown")
	}
}

func TestServeAndWaitCancelBeforeServeReturns(t *testing.T) {
	srv := &http.Server{Handler: http.NewServeMux()}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := serveAndWait(ctx, srv, ln, 2*time.Second, nil); err != nil {
		t.Fatalf("cancelled serveAndWait: want nil, got %v", err)
	}
}
