package servermetrics

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"net/url"
	"strings"
)

const (
	certificatePEMType = "CERTIFICATE"
	maxCAFileSize      = 1 << 20
)

// Options configures optional transport trust without changing the default
// system trust used by New.
type Options struct {
	CAFile string
}

// NewWithOptions constructs a monitor and, when CAFile is set, adds the PEM
// certificates in that file to the system roots used for HTTPS verification.
// The CA file never enables insecure verification or changes hostname checks.
func NewWithOptions(endpoint string, options Options) (*Monitor, error) {
	monitor, err := New(endpoint)
	if err != nil {
		return nil, err
	}

	if options.CAFile == "" {
		return monitor, nil
	}

	if len(options.CAFile) > 4096 || strings.ContainsRune(options.CAFile, '\x00') {
		return nil, errors.New("invalid server metrics CA file")
	}

	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "https" {
		return nil, errors.New("server metrics CA file requires HTTPS")
	}

	contents, err := readCAFile(options.CAFile)
	if err != nil {
		return nil, err
	}

	certificates, err := parseCertificates(contents)
	if err != nil {
		return nil, err
	}

	roots, err := x509.SystemCertPool()
	if err != nil {
		return nil, fmt.Errorf("load system trust for server metrics: %w", err)
	}

	if roots == nil {
		return nil, errors.New("load system trust for server metrics: no certificate pool")
	}

	for _, certificate := range certificates {
		roots.AddCert(certificate)
	}

	tlsConfig := &tls.Config{MinVersion: tls.VersionTLS12}
	if monitor.transport.TLSClientConfig != nil {
		tlsConfig = monitor.transport.TLSClientConfig.Clone()
		if tlsConfig.MinVersion < tls.VersionTLS12 {
			tlsConfig.MinVersion = tls.VersionTLS12
		}
	}

	tlsConfig.RootCAs = roots
	monitor.transport.TLSClientConfig = tlsConfig

	return monitor, nil
}

func readCAFile(path string) ([]byte, error) {
	file, err := openRegularCAFile(path)
	if err != nil {
		return nil, errors.New("server metrics CA file could not be read")
	}
	defer file.Close()

	contents, err := io.ReadAll(io.LimitReader(file, maxCAFileSize+1))
	if err != nil {
		return nil, errors.New("server metrics CA file could not be read")
	}

	if len(contents) > maxCAFileSize {
		return nil, errors.New("server metrics CA file exceeds 1 MiB")
	}

	return contents, nil
}

func parseCertificates(contents []byte) ([]*x509.Certificate, error) {
	if bytes.Contains(contents, []byte("PRIVATE KEY-----")) {
		return nil, errors.New("server metrics CA file must not contain a private key")
	}

	certificates := make([]*x509.Certificate, 0, 1)
	remaining := bytes.TrimSpace(contents)

	for len(remaining) > 0 {
		block, rest := pem.Decode(remaining)
		if block == nil {
			return nil, errors.New("server metrics CA file contains invalid PEM")
		}

		// pem.Decode deliberately scans forward and can skip arbitrary text or
		// unmatched BEGIN lines. Find the block it actually decoded and allow
		// only whitespace before it.
		consumed := remaining[:len(remaining)-len(rest)]
		beginMarker := []byte("-----BEGIN " + block.Type + "-----")

		begin := bytes.LastIndex(consumed, beginMarker)
		if begin < 0 || len(bytes.TrimSpace(consumed[:begin])) != 0 {
			return nil, errors.New("server metrics CA file contains invalid PEM")
		}

		if block.Type != certificatePEMType {
			return nil, errors.New("server metrics CA file must contain only certificates")
		}

		certificate, err := x509.ParseCertificate(block.Bytes)
		if err != nil {
			return nil, errors.New("server metrics CA file contains an invalid certificate")
		}

		certificates = append(certificates, certificate)
		remaining = bytes.TrimSpace(rest)
	}

	if len(certificates) == 0 {
		return nil, errors.New("server metrics CA file contains no certificates")
	}

	return certificates, nil
}
