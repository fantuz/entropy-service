package main

import (
	"net/http"
	"regexp"
	"strings"
)

// Browser policy for every response on the public, private and debug
// listeners. Pages load only bundled scripts and styles, so no document needs
// inline code, remote scripts or framing. Connections are the one directive
// that differs between pages; see pageConnections.
const (
	pagePolicyHead = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src "
	pagePolicyTail = "; img-src 'self' data: blob:; media-src 'self' blob:; worker-src 'self'; " +
		"object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"

	// connect-src values. Operator endpoints cover Source Lab, where the
	// operator types the HTTP or WebSocket address to read.
	connectNone              = "'none'"
	connectSelf              = "'self'"
	connectOperatorEndpoints = "'self' http: https: ws: wss:"

	allowReadMethods = "GET, HEAD"
)

// A Host value is copied into the policy only in this conservative form. The
// trusted-host check has normally accepted it already; direct handler use and
// future listeners must not be able to inject a directive.
var policyHostPattern = regexp.MustCompile(`^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\])(?::[0-9]{1,5})?$`)

// pageConnections returns the connect-src sources for one static document.
//
// The compact randomness lab keeps samples in the browser and connects
// nowhere. The certificate page fetches service bytes only. Source Lab and
// its socket page exist to reach endpoints the operator types in, so they may
// connect to any HTTP or WebSocket origin. Every other document may reach this
// service only, including its WebSocket routes on the same host and port.
func pageConnections(name string, r *http.Request) string {
	switch name {
	case "api-randomness.html":
		return connectNone
	case "api-certificates.html":
		return connectSelf
	case "api-sources.html", "api-socket.html":
		return connectOperatorEndpoints
	}

	// Older engines do not match ws: and wss: URLs against 'self'. Name the
	// request host explicitly so stream pages keep working there.
	if r != nil && policyHostPattern.MatchString(r.Host) {
		return connectSelf + " ws://" + r.Host + " wss://" + r.Host
	}

	return connectSelf
}

// pagePolicy returns the Content-Security-Policy for a static document. An
// empty name selects the default for generated pages and other responses.
func pagePolicy(name string, r *http.Request) string {
	return pagePolicyHead + pageConnections(name, r) + pagePolicyTail
}

// setPageHeaders applies the browser policy shared by every response.
func setPageHeaders(header http.Header, policy string) {
	header.Set("Content-Security-Policy", policy)
	header.Set("X-Frame-Options", "DENY")
	header.Set("Referrer-Policy", "no-referrer")
	header.Set("X-Content-Type-Options", "nosniff")
}

// browserPolicyHandler sets the default policy before routing, so generated
// pages, API results, redirects and errors carry it too. It runs before the
// Host check and therefore never copies the request host. The static handler
// replaces the policy for documents and scripts that need other connections.
func browserPolicyHandler(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		setPageHeaders(w.Header(), pagePolicy("", nil))
		next.ServeHTTP(w, r)
	})
}

// readOnlyHandler limits a probe, metrics or static route to GET and HEAD.
// These routes never change state; refusing other methods keeps that explicit
// and gives clients an Allow header instead of a misleading success.
func readOnlyHandler(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if refuseWriteMethod(w, r) {
			return
		}

		next.ServeHTTP(w, r)
	})
}

// refuseWriteMethod answers 405 for anything but GET and HEAD and reports
// whether it did.
func refuseWriteMethod(w http.ResponseWriter, r *http.Request) bool {
	if r.Method == http.MethodGet || r.Method == http.MethodHead {
		return false
	}

	w.Header().Set("Allow", allowReadMethods)
	w.Header().Set("Cache-Control", "no-store")
	http.Error(w, http.StatusText(http.StatusMethodNotAllowed), http.StatusMethodNotAllowed)

	return true
}

// staticDirectoryRequest reports a request for a directory other than the
// site root. The embedded tree has no directory pages, and the file server
// would otherwise answer with a generated listing.
func staticDirectoryRequest(name string) bool {
	return name != "" && strings.HasSuffix(name, "/")
}
