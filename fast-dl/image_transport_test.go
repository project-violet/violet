package main

import (
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"
	"time"

	"github.com/quic-go/quic-go/http3"
)

func TestImageProtocols(t *testing.T) {
	if _, err := parseOptions([]string{"-image-http", "unknown"}); err == nil {
		t.Fatal("accepted an unknown image protocol")
	}
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, "image")
	})
	server := httptest.NewUnstartedServer(handler)
	server.EnableHTTP2 = true
	server.StartTLS()
	defer server.Close()
	roots := x509.NewCertPool()
	roots.AddCert(server.Certificate())
	conn, err := net.ListenPacket("udp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	quic := &http3.Server{
		TLSConfig: &tls.Config{Certificates: server.TLS.Certificates},
		Handler:   handler,
	}
	defer quic.Close()
	go quic.Serve(conn)

	for version, expected := range map[string]string{"1.1": "HTTP/1.1", "2": "HTTP/2.0", "3": "HTTP/3.0"} {
		t.Run(version, func(t *testing.T) {
			client, closeClient := imageClient(version)
			defer closeClient()
			client.Timeout = 5 * time.Second
			cfg := &tls.Config{RootCAs: roots}
			url := server.URL
			switch tr := client.Transport.(type) {
			case directQUIC:
				url = "https://" + conn.LocalAddr().String()
				tr.TLSClientConfig = cfg
			case *http.Transport:
				tr.TLSClientConfig = cfg
			}
			stats := &requestStats{base: client.Transport}
			client.Transport = stats
			n, err := downloadFile(client, url, filepath.Join(t.TempDir(), "page"), "", 0)
			var metrics struct{ Protocols map[string]int }
			if err != nil || n != 5 || json.Unmarshal([]byte(stats.summary()), &metrics) != nil ||
				metrics.Protocols[expected] != 1 {
				t.Fatal(n, err, stats.summary())
			}
		})
	}
}
