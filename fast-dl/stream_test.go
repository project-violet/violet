package main

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

type streamTestResolver struct{ url string }

func (r streamTestResolver) ResolveFiles(_ context.Context, id string) ([]FileRef, error) {
	return []FileRef{{1, r.url + "/" + id + "/a", "jpg"}, {2, r.url + "/" + id + "/b", "jpg"}}, nil
}

func TestStreamPageSelection(t *testing.T) {
	var mu sync.Mutex
	var calls []string
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		calls = append(calls, r.URL.Path)
		w.Write([]byte("image"))
	}))
	defer s.Close()
	opts := options{fileWorkers: 1, pagePlan: true, tmpDir: t.TempDir()}
	var out bytes.Buffer
	input := "1\n{\"ID\":\"1\",\"Pages\":[2]}\n2\n{\"ID\":\"2\",\"Pages\":[]}\n3\n{\"ID\":\"3\",\"Pages\":[1,1]}\n"
	if err := serveStream(strings.NewReader(input), &out, opts, streamTestResolver{s.URL}, s.Client()); err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(&out)
	for i, count := range []int{1, 0, 0} {
		var plan struct{ Keys []string }
		var result streamResult
		if dec.Decode(&plan) != nil || strings.Join(plan.Keys, ",") != "a,b" ||
			dec.Decode(&result) != nil || result.Expected != 2 || result.Files != count || (result.Error != "") != (i == 2) {
			t.Fatal(plan, result)
		}
	}
	mu.Lock()
	defer mu.Unlock()
	if len(calls) != 1 || calls[0] != "/1/b" {
		t.Fatal(calls)
	}
	if _, err := os.Stat(filepath.Join(opts.tmpDir, "1", "0002.jpg")); err != nil {
		t.Fatal(err)
	}
}

func TestStreamDoesNotBlockOnFileRetry(t *testing.T) {
	var mu sync.Mutex
	var requests []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		requests = append(requests, r.URL.Path)
		if len(requests) == 1 {
			w.WriteHeader(503)
			return
		}
		w.Write([]byte("sample"))
	}))
	defer server.Close()
	opts := options{fileWorkers: 1, retries: 2, resume: true, spacing: 1, tmpDir: t.TempDir()}
	var out bytes.Buffer
	err := serveStream(strings.NewReader("1\n2\n1\n../other\n"), &out, opts, streamTestResolver{server.URL}, server.Client())
	if err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(&out)
	for i, expected := range []int{2, 2, 2, 0} {
		var v streamResult
		if err := dec.Decode(&v); err != nil {
			t.Fatal(err)
		}
		if v.Files != expected || (v.Error != "") != (i == 3) || (i == 2 && v.Bytes != 0) {
			t.Fatal(v)
		}
	}
	mu.Lock()
	defer mu.Unlock()
	if len(requests) != 5 || requests[0] == requests[1] || requests[0] != requests[2] {
		t.Fatal(requests)
	}
}

func TestActivityNeedsNoPermits(t *testing.T) {
	var hits int
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		if hits == 1 {
			w.WriteHeader(503)
			return
		}
		w.Write([]byte("page"))
	}))
	defer server.Close()
	opts := options{fileWorkers: 1, reportActivity: true, retries: 1, tmpDir: t.TempDir()}
	var out bytes.Buffer
	err := serveStream(strings.NewReader("1\n"), &out, opts, streamTestResolver{server.URL}, server.Client())
	if err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(&out)
	for _, count := range []int{1, 0, 1, 0, 1, 0} {
		var report struct{ Active int }
		if dec.Decode(&report) != nil || report.Active != count {
			t.Fatal(report)
		}
	}
	var result streamResult
	if dec.Decode(&result) != nil || result.Files != 2 || !strings.Contains(string(result.Network), `"retry_ms":100`) {
		t.Fatal(result)
	}
}
