package lab

import "github.com/fantuz/entropy-service/cmd/entropy-server/internal/hosttrust"

// ParseAllowedHosts accepts additional exact DNS names or bare IP addresses.
// These are operator trust decisions; no DNS lookup establishes host trust.
func ParseAllowedHosts(value string) ([]string, error) {
	return hosttrust.ParseExactHosts(value, "lab-allowed-hosts")
}

// TrustedLocalHost checks the actual HTTP authority, never forwarded headers.
// extra contains the normalized entries returned by ParseAllowedHosts.
func TrustedLocalHost(authority string, extra []string) bool {
	return hosttrust.TrustedLocalHost(authority, extra)
}
