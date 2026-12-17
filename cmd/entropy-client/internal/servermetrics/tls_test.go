package servermetrics

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"encoding/pem"
	"io"
	"log"
	"math/big"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func writeServerCertificate(t *testing.T, server *httptest.Server, name string) string {
	t.Helper()

	path := filepath.Join(t.TempDir(), name)

	contents := pem.EncodeToMemory(&pem.Block{Type: certificatePEMType, Bytes: server.Certificate().Raw})
	if err := os.WriteFile(path, contents, 0o600); err != nil {
		t.Fatal(err)
	}

	return path
}

func newTLSMetricsServer(t *testing.T) *httptest.Server {
	t.Helper()

	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		_, _ = io.WriteString(w, "rng_ready 1\nrng_reseed_age_seconds 0.5\n")
	}))
	server.Config.ErrorLog = log.New(io.Discard, "", 0)
	t.Cleanup(server.Close)

	return server
}

func writeUnrelatedCA(t *testing.T, name string) string {
	t.Helper()

	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}

	template := &x509.Certificate{
		SerialNumber:          big.NewInt(2),
		NotBefore:             time.Now().Add(-time.Hour),
		NotAfter:              time.Now().Add(time.Hour),
		IsCA:                  true,
		BasicConstraintsValid: true,
		KeyUsage:              x509.KeyUsageCertSign,
	}

	certificate, err := x509.CreateCertificate(rand.Reader, template, template, public, private)
	if err != nil {
		t.Fatal(err)
	}

	path := filepath.Join(t.TempDir(), name)
	if err := os.WriteFile(path, pem.EncodeToMemory(&pem.Block{Type: certificatePEMType, Bytes: certificate}), 0o600); err != nil {
		t.Fatal(err)
	}

	return path
}

func TestPrivateCARetainsVerification(t *testing.T) {
	server := newTLSMetricsServer(t)
	caFile := writeServerCertificate(t, server, "private-ca.pem")
	endpoint := server.URL + "/metrics"

	trusted, err := NewWithOptions(endpoint, Options{CAFile: caFile})
	if err != nil {
		t.Fatal(err)
	}
	defer trusted.Stop()

	if snapshot := trusted.scrape(context.Background()); snapshot.State != StateReady || snapshot.Ready == nil || *snapshot.Ready != 1 {
		t.Fatalf("private CA was not trusted: %+v", snapshot)
	}

	untrusted, err := NewWithOptions(endpoint, Options{})
	if err != nil {
		t.Fatal(err)
	}
	defer untrusted.Stop()

	if snapshot := untrusted.scrape(context.Background()); snapshot.State != StateUnavailable {
		t.Fatalf("untrusted certificate was accepted: %+v", snapshot)
	}

	wrongCA := writeUnrelatedCA(t, "wrong-ca.pem")

	wrongTrust, err := NewWithOptions(endpoint, Options{CAFile: wrongCA})
	if err != nil {
		t.Fatal(err)
	}
	defer wrongTrust.Stop()

	if snapshot := wrongTrust.scrape(context.Background()); snapshot.State != StateUnavailable {
		t.Fatalf("certificate signed outside the selected trust roots was accepted: %+v", snapshot)
	}

	mismatchEndpoint := strings.Replace(endpoint, "127.0.0.1", "localhost", 1)

	mismatch, err := NewWithOptions(mismatchEndpoint, Options{CAFile: caFile})
	if err != nil {
		t.Fatal(err)
	}
	defer mismatch.Stop()

	if snapshot := mismatch.scrape(context.Background()); snapshot.State != StateUnavailable {
		t.Fatalf("hostname mismatch was accepted: %+v", snapshot)
	}
}

func TestPrivateCAConfigurationFailsClosed(t *testing.T) {
	malformed := filepath.Join(t.TempDir(), "malformed.pem")
	if err := os.WriteFile(malformed, []byte("not a certificate"), 0o600); err != nil {
		t.Fatal(err)
	}

	server := newTLSMetricsServer(t)
	certificate := pem.EncodeToMemory(&pem.Block{Type: certificatePEMType, Bytes: server.Certificate().Raw})

	withPrivateKey := filepath.Join(t.TempDir(), "certificate-and-key.pem")

	privateKey := pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: []byte("not disclosed")})
	if err := os.WriteFile(withPrivateKey, append(certificate, privateKey...), 0o600); err != nil {
		t.Fatal(err)
	}

	oversized := filepath.Join(t.TempDir(), "oversized.pem")
	if err := os.WriteFile(oversized, bytes.Repeat([]byte{'x'}, maxCAFileSize+1), 0o600); err != nil {
		t.Fatal(err)
	}

	for name, test := range map[string][2]string{
		"plain HTTP":  {"http://127.0.0.1/metrics", malformed},
		"missing":     {"https://127.0.0.1/metrics", malformed + ".missing"},
		"malformed":   {"https://127.0.0.1/metrics", malformed},
		"private key": {"https://127.0.0.1/metrics", withPrivateKey},
		"oversized":   {"https://127.0.0.1/metrics", oversized},
	} {
		t.Run(name, func(t *testing.T) {
			monitor, err := NewWithOptions(test[0], Options{CAFile: test[1]})
			if err == nil || monitor != nil {
				t.Fatalf("invalid CA configuration accepted: monitor=%v err=%v", monitor, err)
			}

			if strings.Contains(err.Error(), test[1]) || strings.Contains(err.Error(), filepath.Base(test[1])) {
				t.Fatalf("CA error disclosed its path: %v", err)
			}
		})
	}

	exactLimit := filepath.Join(t.TempDir(), "exact-limit.pem")
	exactContents := bytes.Repeat([]byte{'\n'}, maxCAFileSize)
	copy(exactContents, certificate)

	if err := os.WriteFile(exactLimit, exactContents, 0o600); err != nil {
		t.Fatal(err)
	}

	monitor, err := NewWithOptions(server.URL+"/metrics", Options{CAFile: exactLimit})
	if err != nil {
		t.Fatalf("exact 1 MiB CA file rejected: %v", err)
	}

	monitor.Stop()
}

func TestCAFileRequiresRegularFile(t *testing.T) {
	if _, err := readCAFile(t.TempDir()); err == nil {
		t.Fatal("directory was accepted as a CA file")
	}
}

func TestCAFileAllowsSymlinkToRegularFile(t *testing.T) {
	directory := t.TempDir()
	target := filepath.Join(directory, "target.pem")
	link := filepath.Join(directory, "link.pem")
	want := []byte("regular file contents")

	if err := os.WriteFile(target, want, 0o600); err != nil {
		t.Fatal(err)
	}

	if err := os.Symlink(target, link); err != nil {
		t.Skipf("symlink unavailable: %v", err)
	}

	got, err := readCAFile(link)
	if err != nil {
		t.Fatalf("symlink to regular file rejected: %v", err)
	}

	if !bytes.Equal(got, want) {
		t.Fatalf("read through symlink = %q, want %q", got, want)
	}
}

func TestCertificatePEMAllowsOnlySurroundingWhitespace(t *testing.T) {
	certificate, err := os.ReadFile(writeUnrelatedCA(t, "bundle-ca.pem"))
	if err != nil {
		t.Fatal(err)
	}

	bundle := append(append([]byte(" \n\t"), certificate...), certificate...)
	bundle = append(bundle, '\r', '\n')

	certificates, err := parseCertificates(bundle)
	if err != nil {
		t.Fatalf("certificate bundle with surrounding whitespace rejected: %v", err)
	}

	if len(certificates) != 2 {
		t.Fatalf("parsed %d certificates, want 2", len(certificates))
	}

	for name, contents := range map[string][]byte{
		"leading text":    append([]byte("not PEM\n"), certificate...),
		"trailing text":   append(append([]byte(nil), certificate...), []byte("not PEM\n")...),
		"between blocks":  append(append(append([]byte(nil), certificate...), []byte("not PEM\n")...), certificate...),
		"unmatched begin": append([]byte("-----BEGIN CERTIFICATE-----\n"), certificate...),
	} {
		t.Run(name, func(t *testing.T) {
			if parsed, err := parseCertificates(contents); err == nil || parsed != nil {
				t.Fatalf("non-whitespace outside certificate blocks accepted: parsed=%v err=%v", parsed, err)
			}
		})
	}
}

func TestUnsetPrivateCAUsesDefaultTrust(t *testing.T) {
	monitor, err := NewWithOptions("https://metrics.example.test/metrics", Options{})
	if err != nil {
		t.Fatal(err)
	}
	defer monitor.Stop()

	if monitor.transport.TLSClientConfig != nil && monitor.transport.TLSClientConfig.RootCAs != nil {
		t.Fatal("unset CA file replaced the default system trust behavior")
	}
}
