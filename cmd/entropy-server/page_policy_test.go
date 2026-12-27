package main

import (
	"io/fs"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
)

var (
	inlineScriptPattern  = regexp.MustCompile(`(?i)<script(?:\s[^>]*)?>`)
	inlineStylePattern   = regexp.MustCompile(`(?i)<style[\s>]|\sstyle\s*=`)
	inlineHandlerPattern = regexp.MustCompile(`(?i)\son[a-z]+\s*=`)
)

func embeddedWebRoot(t *testing.T) fs.FS {
	t.Helper()

	root, err := fs.Sub(webFS, "web")
	if err != nil {
		t.Fatal(err)
	}

	return root
}

func embeddedDocuments(t *testing.T, root fs.FS) []string {
	t.Helper()

	var documents []string

	if err := fs.WalkDir(root, ".", func(name string, entry fs.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return err
		}

		body, err := fs.ReadFile(root, name)
		if err != nil {
			return err
		}

		if strings.HasSuffix(name, ".html") || strings.HasPrefix(http.DetectContentType(body), "text/html") {
			documents = append(documents, name)
		}

		return nil
	}); err != nil {
		t.Fatal(err)
	}

	if len(documents) < 20 {
		t.Fatalf("found only %d embedded documents", len(documents))
	}

	return documents
}

// Every embedded document must carry the complete browser policy, and none
// may depend on inline code or inline styling that the policy forbids.
func TestEveryDocumentCarriesBrowserPolicy(t *testing.T) {
	root := embeddedWebRoot(t)
	handler := makeStaticHandler(t, root)

	for _, name := range embeddedDocuments(t, root) {
		t.Run(name, func(t *testing.T) {
			target := "/" + name

			if name == staticIndexAsset {
				target = "/"
			}

			response := staticRequest(t, handler, http.MethodGet, target, nil)
			if response.Code != http.StatusOK {
				t.Fatalf("HTTP %d", response.Code)
			}

			policy := response.Header().Get("Content-Security-Policy")

			for _, directive := range []string{
				"default-src 'self'", "script-src 'self'", "style-src 'self'", "worker-src 'self'",
				"object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
			} {
				if !strings.Contains(policy, directive) {
					t.Errorf("policy is missing %q: %s", directive, policy)
				}
			}

			if strings.Contains(policy, "unsafe-") || strings.Contains(policy, "*") {
				t.Errorf("policy must not use unsafe keywords or wildcards: %s", policy)
			}

			for header, want := range map[string]string{"X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"} {
				if got := response.Header().Get(header); got != want {
					t.Errorf("%s = %q, want %q", header, got, want)
				}
			}

			body := response.Body.String()
			for _, tag := range inlineScriptPattern.FindAllString(body, -1) {
				if !strings.Contains(tag, "src=") {
					t.Errorf("inline script would be blocked by the policy: %s", tag)
				}
			}

			if found := inlineStylePattern.FindString(body); found != "" {
				t.Errorf("inline style would be blocked by the policy: %q", found)
			}

			if found := inlineHandlerPattern.FindString(body); found != "" {
				t.Errorf("inline event handler would be blocked by the policy: %q", found)
			}
		})
	}
}

func TestPageConnectionsFollowEachPagePurpose(t *testing.T) {
	handler := makeStaticHandler(t, embeddedWebRoot(t))

	connections := func(target, host string) string {
		t.Helper()

		request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, target, nil)
		request.Host = host

		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)

		for directive := range strings.SplitSeq(response.Header().Get("Content-Security-Policy"), ";") {
			if value, found := strings.CutPrefix(strings.TrimSpace(directive), "connect-src "); found {
				return value
			}
		}

		t.Fatalf("%s has no connect-src directive", target)

		return ""
	}

	for _, test := range []struct{ target, host, want string }{
		{"/api-randomness.html", "localhost:8080", "'none'"},
		{"/api-certificates.html", "localhost:8080", "'self'"},
		{"/api-sources.html", "localhost:8080", "'self' http: https: ws: wss:"},
		{"/api-socket.html", "localhost:8080", "'self' http: https: ws: wss:"},
		{"/api-stream.html", "localhost:8080", "'self' ws://localhost:8080 wss://localhost:8080"},
		{"/api-bytes.html", "[::1]:8443", "'self' ws://[::1]:8443 wss://[::1]:8443"},
		{"/entropy-display-worker.js", "entropy.example.test", "'self' ws://entropy.example.test wss://entropy.example.test"},
		{"/", "192.0.2.10:8080", "'self' ws://192.0.2.10:8080 wss://192.0.2.10:8080"},
	} {
		if got := connections(test.target, test.host); got != test.want {
			t.Errorf("%s on %s: connect-src %q, want %q", test.target, test.host, got, test.want)
		}
	}

	// A Host value that is not a plain host and port never reaches the header.
	for _, host := range []string{
		"", "localhost:8080; script-src *", "localhost 'unsafe-inline'", "a,b", "host/path", "user@host",
		"*.example.test", "[::1", "host:port", "host:123456", "-host", "host-", strings.Repeat("a", 300),
	} {
		if got := connections("/api-stream.html", host); got != "'self'" {
			t.Errorf("Host %q reached the policy: %q", host, got)
		}
	}
}

func TestBrowserPolicyCoversGeneratedAndErrorResponses(t *testing.T) {
	mux := http.NewServeMux()
	mux.HandleFunc("/page", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = w.Write([]byte("<!doctype html><title>Generated</title>"))
	})

	handler := browserPolicyHandler(trustedHostHandler(mux, nil))

	for _, test := range []struct {
		target, host string
		status       int
	}{
		{"/page", "localhost:8080", http.StatusOK},
		{"/missing", "localhost:8080", http.StatusNotFound},
		{"/page", "attacker.example", http.StatusMisdirectedRequest},
	} {
		request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, test.target, nil)
		request.Host = test.host

		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)

		if response.Code != test.status {
			t.Fatalf("%s on %s: HTTP %d, want %d", test.target, test.host, response.Code, test.status)
		}

		policy := response.Header().Get("Content-Security-Policy")
		if !strings.Contains(policy, "frame-ancestors 'none'") || !strings.Contains(policy, "script-src 'self'") {
			t.Errorf("%s on %s: incomplete policy %q", test.target, test.host, policy)
		}

		if strings.Contains(policy, "attacker.example") {
			t.Errorf("an untrusted Host reached the policy: %q", policy)
		}

		if response.Header().Get("X-Content-Type-Options") != "nosniff" || response.Header().Get("X-Frame-Options") != "DENY" {
			t.Errorf("%s on %s: missing shared headers", test.target, test.host)
		}
	}
}

func TestReadOnlyRoutesRefuseOtherMethods(t *testing.T) {
	served := 0
	probe := readOnlyHandler(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		served++

		w.WriteHeader(http.StatusOK)
	}))
	static := makeStaticHandler(t, staticFixtureFS())

	for name, handler := range map[string]http.Handler{"probe": probe, "static": static} {
		for _, method := range []string{http.MethodGet, http.MethodHead} {
			if response := staticRequest(t, handler, method, "/", nil); response.Code != http.StatusOK {
				t.Errorf("%s %s: HTTP %d", name, method, response.Code)
			}
		}

		for _, method := range []string{http.MethodPost, http.MethodPut, http.MethodPatch, http.MethodDelete, http.MethodOptions, http.MethodTrace} {
			response := staticRequest(t, handler, method, "/", nil)
			if response.Code != http.StatusMethodNotAllowed {
				t.Errorf("%s %s: HTTP %d, want 405", name, method, response.Code)
			}

			if response.Header().Get("Allow") != "GET, HEAD" || response.Header().Get("Cache-Control") != "no-store" {
				t.Errorf("%s %s: Allow %q, Cache-Control %q", name, method, response.Header().Get("Allow"), response.Header().Get("Cache-Control"))
			}
		}
	}

	if served != 2 {
		t.Fatalf("probe handler ran %d times, want only GET and HEAD", served)
	}
}

func TestStaticAssetsNeverListDirectories(t *testing.T) {
	root := embeddedWebRoot(t)
	handler := makeStaticHandler(t, root)

	if _, err := fs.Stat(root, "locales/en.json"); err != nil {
		t.Fatal(err)
	}

	for _, target := range []string{"/locales/", "/locales", "/locales/?v=1"} {
		response := staticRequest(t, handler, http.MethodGet, target, nil)
		if response.Code == http.StatusOK || strings.Contains(response.Body.String(), "en.json") {
			t.Errorf("%s exposed a directory listing: HTTP %d", target, response.Code)
		}
	}

	response := staticRequest(t, handler, http.MethodGet, "/locales/", nil)
	if response.Code != http.StatusNotFound || response.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("directory request: HTTP %d, Cache-Control %q", response.Code, response.Header().Get("Cache-Control"))
	}

	// The catalogs themselves and a file path with a trailing slash still work.
	if response := staticRequest(t, handler, http.MethodGet, "/locales/en.json", nil); response.Code != http.StatusOK {
		t.Fatalf("catalog: HTTP %d", response.Code)
	}

	if response := staticRequest(t, handler, http.MethodGet, "/theme.css/", nil); response.Code != http.StatusMovedPermanently {
		t.Fatalf("file with trailing slash: HTTP %d, want the file server redirect", response.Code)
	}
}

// The redirect stubs listed on the home page work without script.
func TestRedirectStubsUsePlainRefresh(t *testing.T) {
	root := embeddedWebRoot(t)

	for name, target := range map[string]string{
		"aa_health-1": "/health-1", "aa_health-2": "/health-2", "aa_metrics-1": "/metrics-1", "aa_metrics-2": "/metrics-2",
		"zz_v1-data-random.html": "/v1/data/random", "zz_v1-data-test.html": "/v1/data/test",
		"zz_v1-image-random.html": "/v1/image/random", "zz_v1-image-heatmap.html": "/v1/image/heatmap",
		"zz_v1-meta-random.html": "/v1/meta/random", "zz_v1-qr-random.html": "/v1/qr/random",
	} {
		body, err := fs.ReadFile(root, name)
		if err != nil {
			t.Fatal(err)
		}

		if !strings.Contains(string(body), `<meta http-equiv="refresh" content="0; url=`+target+`">`) || strings.Contains(string(body), "<script") {
			t.Errorf("%s must redirect to %s with a plain refresh", name, target)
		}
	}
}
