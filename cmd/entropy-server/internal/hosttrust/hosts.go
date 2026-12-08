// Package hosttrust validates HTTP authorities against explicit host trust
// policies. It never consults DNS or forwarded proxy headers.
package hosttrust

import (
	"errors"
	"net/netip"
	"slices"
	"strings"
)

const (
	localhostHost = "localhost"
	maxExactHosts = 32
)

// ParseExactHosts accepts additional exact DNS names or bare IP addresses.
// option identifies the configuration option in validation errors.
func ParseExactHosts(value, option string) ([]string, error) {
	if value == "" {
		return nil, nil
	}

	parts := strings.Split(value, ",")
	if len(parts) > maxExactHosts {
		return nil, errors.New(option + " accepts at most 32 exact hosts")
	}

	var hosts []string

	for _, part := range parts {
		host, valid := canonicalHost(strings.TrimSpace(part))
		if !valid {
			return nil, errors.New(option + " requires exact DNS names or bare IPs, without URLs, ports, zones or wildcards")
		}

		if !slices.Contains(hosts, host) {
			hosts = append(hosts, host)
		}
	}

	return hosts, nil
}

// TrustedHost checks the actual HTTP authority, never forwarded headers.
// Exact localhost and strict IP literals are trusted by default. Extra contains
// normalized entries returned by ParseExactHosts.
func TrustedHost(authority string, extra []string) bool {
	host, ip, valid := authorityHost(authority)
	if !valid {
		return false
	}

	if host == localhostHost || slices.Contains(extra, host) {
		return true
	}

	return ip.IsValid()
}

// TrustedLocalHost applies the stricter LAB policy: exact localhost and literal
// loopback IPs are trusted by default. Explicit entries remain operator trust
// decisions and may name non-loopback addresses.
func TrustedLocalHost(authority string, extra []string) bool {
	host, ip, valid := authorityHost(authority)
	if !valid {
		return false
	}

	if host == localhostHost || slices.Contains(extra, host) {
		return true
	}

	if !ip.IsValid() {
		return false
	}

	ip = ip.Unmap()
	if ip.IsLoopback() {
		return true
	}

	for _, candidate := range extra {
		allowed, err := netip.ParseAddr(candidate)
		if err == nil && allowed.Unmap() == ip {
			return true
		}
	}

	return false
}

func authorityHost(authority string) (string, netip.Addr, bool) {
	if authority == "" {
		return "", netip.Addr{}, false
	}

	if authority[0] == '[' {
		end := strings.IndexByte(authority, ']')
		if end < 2 {
			return "", netip.Addr{}, false
		}

		rest := authority[end+1:]
		if rest != "" && (rest[0] != ':' || !validPort(rest[1:])) {
			return "", netip.Addr{}, false
		}

		ip, err := netip.ParseAddr(authority[1:end])
		if err != nil || ip.Zone() != "" {
			return "", netip.Addr{}, false
		}

		return "", ip.Unmap(), true
	}

	if strings.ContainsAny(authority, "[]") {
		return "", netip.Addr{}, false
	}

	host := authority
	if colon := strings.LastIndexByte(authority, ':'); colon >= 0 {
		// IPv6 authorities must use brackets; a single colon separates port.
		if strings.Contains(authority[:colon], ":") || !validPort(authority[colon+1:]) {
			return "", netip.Addr{}, false
		}

		host = authority[:colon]
	}

	if looksLikeIPLiteral(host) {
		ip, err := netip.ParseAddr(host)
		if err != nil || ip.Zone() != "" {
			return "", netip.Addr{}, false
		}

		return "", ip.Unmap(), true
	}

	host, valid := canonicalDNSHost(host)

	return host, netip.Addr{}, valid
}

func validPort(port string) bool {
	if port == "" {
		return false
	}

	value := 0

	for index := range len(port) {
		digit := port[index]
		if digit < '0' || digit > '9' {
			return false
		}

		value = value*10 + int(digit-'0')
		if value > 65535 {
			return false
		}
	}

	return value != 0
}

func canonicalHost(host string) (string, bool) {
	if looksLikeIPLiteral(host) {
		if ip, err := netip.ParseAddr(host); err == nil {
			return ip.Unmap().String(), ip.Zone() == ""
		}

		return "", false
	}

	return canonicalDNSHost(host)
}

func looksLikeIPLiteral(host string) bool {
	if strings.Contains(host, ":") {
		return true
	}

	if host == "" {
		return false
	}

	for index := range len(host) {
		if character := host[index]; (character < '0' || character > '9') && character != '.' {
			return false
		}
	}

	return true
}

func canonicalDNSHost(host string) (string, bool) {
	host = strings.ToLower(strings.TrimSuffix(host, "."))
	if host == "" || len(host) > 253 {
		return "", false
	}

	for label := range strings.SplitSeq(host, ".") {
		if len(label) == 0 || len(label) > 63 || label[0] == '-' || label[len(label)-1] == '-' {
			return "", false
		}

		for _, character := range label {
			if (character < 'a' || character > 'z') && (character < '0' || character > '9') && character != '-' {
				return "", false
			}
		}
	}

	return host, true
}
