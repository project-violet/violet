package main

import (
	"encoding/json"
	"net/http"
	"strings"
	"sync"
	"time"
)

// Aggregate attempts, including recovered HTTP errors. Never record URLs.
type requestStats struct {
	gate       *requestGate
	base       http.RoundTripper
	mu         sync.Mutex
	statuses   map[int]int
	protocols  map[string]int
	wait       time.Duration
	backoff    time.Duration
	retryAfter int
	headersMS  map[int]int64
	origins    map[string]map[int]int
	errors503  map[string]int
}

func imageHostLabel(host string) string {
	if name, ok := strings.CutSuffix(host, ".gold-usergeneratedcontent.net"); ok && len(name) <= 3 {
		return name
	}
	return "other"
}

func (s *requestStats) RoundTrip(req *http.Request) (*http.Response, error) {
	start := time.Now()
	resp, err := s.base.RoundTrip(req)
	elapsed := time.Since(start)
	code := 0
	if resp != nil {
		code = resp.StatusCode
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.statuses == nil {
		s.statuses = make(map[int]int)
		s.protocols = make(map[string]int)
		s.headersMS = make(map[int]int64)
		s.origins = make(map[string]map[int]int)
		s.errors503 = make(map[string]int)
	}
	s.statuses[code]++
	if resp != nil {
		s.protocols[resp.Proto]++
	}
	s.headersMS[code] += elapsed.Milliseconds()
	// Only record known image host labels and coarse header classifications.
	label := imageHostLabel(req.URL.Hostname())
	if s.origins[label] == nil {
		s.origins[label] = make(map[int]int)
	}
	s.origins[label][code]++
	if code == http.StatusServiceUnavailable {
		server := strings.ToLower(strings.SplitN(resp.Header.Get("Server"), "/", 2)[0])
		switch server {
		case "nginx", "openresty", "cloudflare", "varnish", "envoy":
		default:
			server = "other"
		}
		s.errors503[server]++
		if resp.Header.Get("Via") != "" {
			s.errors503["with_via"]++
		}
		if resp.Header.Get("CF-Ray") != "" {
			s.errors503["with_cf_ray"]++
		}
	}
	if resp != nil && resp.Header.Get("Retry-After") != "" {
		s.retryAfter++
	}
	s.wait += elapsed
	return resp, err
}

func (s *requestStats) summary() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	data, _ := json.Marshal(map[string]any{
		"status": s.statuses, "header_ms": s.wait.Milliseconds(),
		"protocols": s.protocols,
		"retry_ms":  s.backoff.Milliseconds(), "retry_after_count": s.retryAfter,
		"header_ms_by_status": s.headersMS, "by_host": s.origins, "headers_503": s.errors503,
	})
	return string(data)
}
