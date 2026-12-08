package hosttrust

import (
	"reflect"
	"strings"
	"testing"
)

func TestParseExactHosts(t *testing.T) {
	hosts, err := ParseExactHosts(" Example.Test.,example.test,::ffff:192.0.2.10,2001:DB8::1 ", "trusted-hosts")
	if err != nil || !reflect.DeepEqual(hosts, []string{"example.test", "192.0.2.10", "2001:db8::1"}) {
		t.Fatalf("host normalization: %v %v", hosts, err)
	}

	empty, err := ParseExactHosts("", "trusted-hosts")
	if err != nil || empty != nil {
		t.Fatalf("empty host list = %v, %v", empty, err)
	}

	for _, value := range []string{
		"*", "*.example.test", "http://example.test", "example.test:8080", "[::1]:8080",
		"example.test,", "a..test", "-bad.test", "bad-.test", "user@host", "host/path",
		"[::1%lo]", "tést.example", "2130706433", "127.1", strings.Repeat("a", 64) + ".test",
	} {
		if _, err := ParseExactHosts(value, "trusted-hosts"); err == nil {
			t.Errorf("accepted unsafe host configuration %q", value)
		}
	}

	tooMany := strings.Repeat("a,", 32) + "last"
	if _, err := ParseExactHosts(tooMany, "trusted-hosts"); err == nil || err.Error() != "trusted-hosts accepts at most 32 exact hosts" {
		t.Fatalf("wrong host-count validation: %v", err)
	}

	if _, err := ParseExactHosts("example.test:443", "trusted-hosts"); err == nil || err.Error() != "trusted-hosts requires exact DNS names or bare IPs, without URLs, ports, zones or wildcards" {
		t.Fatalf("wrong unsafe-host validation: %v", err)
	}
}

func TestTrustedHost(t *testing.T) {
	extra, err := ParseExactHosts("service.example,service-v6.example", "trusted-hosts")
	if err != nil {
		t.Fatal(err)
	}

	for _, authority := range []string{
		"localhost", "LOCALHOST.:8080", "127.0.0.1:8080", "192.0.2.10", "[::1]:8443",
		"[2001:db8::1]", "[::ffff:192.0.2.10]:8080", "service.example:8080", "SERVICE-V6.EXAMPLE.",
	} {
		if !TrustedHost(authority, extra) {
			t.Errorf("rejected trusted authority %q", authority)
		}
	}

	for _, authority := range []string{
		"", "rebound.invalid:8080", "localhost.evil.test", "localhost@evil.test", "evil.test@localhost",
		"127.0.0.1.evil.test", "localhost:0", "localhost:65536", "localhost:", "localhost:abc",
		"localhost/path", "localhost?query", "localhost#fragment", "localhost\r\nHost: evil", " localhost",
		"::1", "[::1%25lo]:8080", "http://localhost", "%6cocalhost", "2130706433", "127.1",
	} {
		if TrustedHost(authority, extra) {
			t.Errorf("accepted untrusted/malformed authority %q", authority)
		}
	}
}

func TestTrustedLocalHost(t *testing.T) {
	extra, err := ParseExactHosts("lab.example,192.0.2.10,2001:db8::1", "lab-allowed-hosts")
	if err != nil {
		t.Fatal(err)
	}

	for _, authority := range []string{
		"localhost", "127.0.0.2:8080", "[::1]", "[::ffff:127.0.0.1]:8443",
		"lab.example:8080", "192.0.2.10", "[2001:db8::1]:8080",
	} {
		if !TrustedLocalHost(authority, extra) {
			t.Errorf("rejected trusted local authority %q", authority)
		}
	}

	for _, authority := range []string{"192.0.2.11", "[2001:db8::2]", "remote.example", "127.1", "2130706433"} {
		if TrustedLocalHost(authority, extra) {
			t.Errorf("accepted untrusted local authority %q", authority)
		}
	}
}
