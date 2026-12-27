package main

import (
	"errors"
	"net/http"

	"github.com/quic-go/quic-go"
	"github.com/quic-go/quic-go/http3"
)

// Keep gallery metadata on its existing transport. Never fall back to a
// different image protocol in an explicitly selected benchmark arm.
func imageClient(version string) (*http.Client, func()) {
	client := makeHTTPClient()
	t := client.Transport.(*http.Transport)
	switch version {
	case "1.1", "2":
		t.Protocols = new(http.Protocols)
		t.Protocols.SetHTTP1(version == "1.1")
		t.Protocols.SetHTTP2(version == "2")
	case "3":
		// A 1280-byte UDP payload plus IP and UDP headers can exceed a
		// tunnel's MTU. Start at QUIC's minimum and keep path MTU discovery.
		h3 := &http3.Transport{
			DisableCompression: true,
			QUICConfig:         &quic.Config{InitialPacketSize: 1200},
		}
		client.Transport = directQUIC{h3}
		return client, func() { _ = h3.Close() }
	}
	return client, t.CloseIdleConnections
}

type directQUIC struct{ *http3.Transport }

func (q directQUIC) RoundTrip(req *http.Request) (*http.Response, error) {
	// A direct UDP connection must not silently bypass a configured proxy.
	if proxy, err := http.ProxyFromEnvironment(req); err != nil {
		return nil, err
	} else if proxy != nil {
		return nil, errQUICProxy
	}
	return q.Transport.RoundTrip(req)
}

var errQUICProxy = errors.New("HTTP/3 image downloads cannot use the configured HTTP proxy")
