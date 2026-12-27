package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"sync"
	"time"
)

type requestGate struct {
	fixedWorkers bool
	activity     *activityReport
	slots        chan struct{}
	mu           sync.Mutex
	next         time.Time
	spacing      time.Duration
}

// Reporting needs no acknowledgement from the reader.
type activityReport struct {
	mu     sync.Mutex
	enc    *json.Encoder
	active int
}

func (a *activityReport) change(delta int) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.active += delta
	return a.enc.Encode(struct{ Active int }{a.active})
}

func (g *requestGate) acquire() error {
	g.slots <- struct{}{}
	for {
		g.mu.Lock()
		delay := time.Until(g.next)
		if delay <= 0 {
			g.next = time.Now().Add(g.spacing)
			g.mu.Unlock()
			if g.activity != nil {
				if err := g.activity.change(1); err != nil {
					<-g.slots
					return err
				}
			}
			return nil
		}
		g.mu.Unlock()
		time.Sleep(delay)
	}
}

func (g *requestGate) release(err error) {
	var e httpStatusError
	if errors.As(err, &e) && (e.RetryAfter > 0 || e.StatusCode == 429) {
		delay := e.RetryAfter
		if e.StatusCode == 429 {
			delay = max(delay, time.Second)
		}
		g.mu.Lock()
		if end := time.Now().Add(delay); end.After(g.next) {
			g.next = end
		}
		g.mu.Unlock()
	}
	if g.activity != nil {
		_ = g.activity.change(-1)
	}
	<-g.slots
}

type streamResult struct {
	ID       string
	Files    int
	Expected int
	Bytes    int64
	Error    string
	Network  json.RawMessage
}

// The caller can reuse OCR from the same source hash and rendition. Only
// select from the resolved files, never accept paths or URLs from stdin.
func planPages(id string, files []FileRef, scanner *bufio.Scanner, enc *json.Encoder) ([]FileRef, error) {
	keys := make([]string, len(files))
	hosts := make([]string, len(files))
	for i, file := range files {
		u, err := url.Parse(file.URL)
		if err != nil || file.Num != i+1 {
			return nil, fmt.Errorf("invalid resolved image %d", i+1)
		}
		keys[i] = path.Base(u.Path)
		hosts[i] = imageHostLabel(u.Hostname())
	}
	if err := enc.Encode(struct {
		ID    string
		Keys  []string
		Hosts []string
	}{id, keys, hosts}); err != nil {
		return nil, err
	}
	if !scanner.Scan() {
		return nil, fmt.Errorf("missing page selection")
	}
	var selection struct {
		ID    string
		Pages []int
	}
	if err := json.Unmarshal(scanner.Bytes(), &selection); err != nil || selection.ID != id || selection.Pages == nil {
		return nil, fmt.Errorf("invalid page selection")
	}
	var selected []FileRef
	last := 0
	for _, n := range selection.Pages {
		if n <= last || n > len(files) {
			return nil, fmt.Errorf("invalid page number %d", n)
		}
		selected = append(selected, files[n-1])
		last = n
	}
	return selected, nil
}

// One input stream per batch download slot. Reuse the resolver and HTTP pool
// across works, but scope response counts and partial-file checks to one ID.
func serveStream(in io.Reader, out io.Writer, opts options, resolver GalleryResolver, base *http.Client) error {
	if opts.fileWorkers < 1 || opts.fileWorkers > 256 || opts.spacing < 0 || opts.retries < 0 {
		return fmt.Errorf("invalid stream limits")
	}
	gate := &requestGate{slots: make(chan struct{}, opts.fileWorkers), spacing: opts.spacing}
	scanner := bufio.NewScanner(in)
	enc := json.NewEncoder(out)
	if opts.reportActivity {
		gate.activity = &activityReport{enc: enc}
	}
	gate.fixedWorkers = opts.spacing == 0
	for scanner.Scan() {
		id := scanner.Text()
		result := streamResult{ID: id}
		if _, err := strconv.ParseUint(id, 10, 64); err != nil {
			result.Error = "invalid work ID"
		} else {
			ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
			files, err := resolver.ResolveFiles(ctx, id)
			cancel()
			result.Expected = len(files)
			switch {
			case err != nil:
				result.Error = err.Error()
			case len(files) == 0:
				result.Error = "empty image list"
			case opts.maxPages > 0 && len(files) > opts.maxPages:
				result.Error = "page limit"
			default:
				if opts.pagePlan {
					files, err = planPages(id, files, scanner, enc)
					if err != nil {
						result.Error = err.Error()
						break
					}
				}
				stats := &requestStats{base: base.Transport, gate: gate}
				client := *base
				client.Transport = stats
				work := Work{ID: id, Resume: opts.resume, Files: files}
				r := downloadWork(&client, opts.tmpDir, work, opts.fileWorkers, opts.retries)
				result.Files = r.Files
				result.Bytes = r.Bytes
				result.Network = json.RawMessage(stats.summary())
				if r.Err != nil {
					result.Error = r.Err.Error()
				}
			}
		}
		if err := enc.Encode(result); err != nil {
			return err
		}
	}
	return scanner.Err()
}
