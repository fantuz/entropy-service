package main

import (
	"net"
	"net/http"
	"net/netip"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/hosttrust"
)

func loopbackListenAddress(address string) bool {
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return false
	}

	if host == localhostHostName {
		return true
	}

	ip, err := netip.ParseAddr(host)

	return err == nil && ip.Unmap().IsLoopback()
}

// listenerRouteHandlers constructs the public/private route boundary once at
// startup. The default split keeps the public generation hot path on its
// original mux; the private listener is a same-origin superset so its status
// and LAB pages can continue to use relative URLs.
func listenerRouteHandlers(public http.Handler, registerPrivate func(*http.ServeMux), privateEnabled bool) (http.Handler, http.Handler) {
	privateMux := http.NewServeMux()
	registerPrivate(privateMux)
	privateMux.Handle("/", public)

	if privateEnabled {
		return public, privateMux
	}

	return privateMux, nil
}

func registerOperationalRoutes(mux *http.ServeMux, canonicalMetrics, legacyMetrics, labCatalog, labStream http.Handler) {
	mux.Handle("/metrics", canonicalMetrics)
	mux.Handle("/metrics-1", legacyMetrics)
	mux.Handle("/metrics-2", legacyMetrics)

	if labCatalog != nil && labStream != nil {
		mux.Handle("/lab/sources", labCatalog)
		mux.Handle("/lab/stream", labStream)
	}
}

func trustedHostHandler(next http.Handler, trusted []string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !hosttrust.TrustedHost(r.Host, trusted) {
			w.Header().Set("Cache-Control", "no-store")
			http.Error(w, "untrusted request Host", http.StatusMisdirectedRequest)

			return
		}

		next.ServeHTTP(w, r)
	})
}

func localHostHandler(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !hosttrust.TrustedLocalHost(r.Host, nil) {
			w.Header().Set("Cache-Control", "no-store")
			http.Error(w, "debug listener requires a loopback Host", http.StatusMisdirectedRequest)

			return
		}

		next.ServeHTTP(w, r)
	})
}
