package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
)

func TestMetricsIncludeRecoveredErrors(t *testing.T) {
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) == 1 {
			w.Header().Set("Server", "nginx/1")
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		w.Write([]byte("page"))
	}))
	defer server.Close()
	client := server.Client()
	stats := &requestStats{base: client.Transport}
	client.Transport = stats
	_, err := downloadFile(client, server.URL, filepath.Join(t.TempDir(), "page"), "", 1)
	var metrics struct {
		Status map[int]int
		Retry  int64                  `json:"retry_ms"`
		Hosts  map[string]map[int]int `json:"by_host"`
		Errors map[string]int         `json:"headers_503"`
	}
	if err != nil || json.Unmarshal([]byte(stats.summary()), &metrics) != nil ||
		metrics.Status[200] != 1 || metrics.Status[503] != 1 || metrics.Retry < 500 ||
		metrics.Hosts["other"][200] != 1 || metrics.Errors["nginx"] != 1 {
		t.Fatal(err, stats.summary())
	}
}

func TestResumeOnlyCompletePages(t *testing.T) {
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.Write([]byte("page"))
	}))
	defer server.Close()
	root := t.TempDir()
	work := Work{ID: "1", Resume: true, Files: []FileRef{{1, server.URL, "avif"}, {2, server.URL, "avif"}}}
	run := func() {
		result := downloadWork(server.Client(), root, work, 2, 0)
		if !result.OK || result.Files != 2 {
			t.Fatal(result)
		}
	}
	run()
	if err := os.Truncate(filepath.Join(root, "1", "0002.avif"), 0); err != nil {
		t.Fatal(err)
	}
	run()
	if calls.Load() != 3 {
		t.Fatal(calls.Load())
	}
}

func TestBackoff(t *testing.T) {
	err := httpStatusError{StatusCode: 503, RetryAfter: 5 * time.Second}
	if retryDelay(err, 0) < err.RetryAfter || retryDelay(err, 5) < 16*time.Second {
		t.Fatal("retry too early")
	}
	if shouldRetryDownload(httpStatusError{StatusCode: 404}, 0, 3) {
		t.Fatal("permanent error")
	}
}
