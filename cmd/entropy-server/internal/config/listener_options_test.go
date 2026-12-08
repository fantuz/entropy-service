package config

import (
	"io"
	"reflect"
	"strings"
	"testing"
)

func TestListenerSecurityOptionDefaultsAndOverrides(t *testing.T) {
	cfg, err := parseConfig(nil, io.Discard)
	if err != nil {
		t.Fatal(err)
	}

	if cfg.PrivateHTTPAddr != "127.0.0.1:6061" {
		t.Fatalf("private HTTP default = %q, want 127.0.0.1:6061", cfg.PrivateHTTPAddr)
	}

	if cfg.EnableLab {
		t.Fatal("LAB must be opt-in by default")
	}

	if cfg.TrustedHosts != nil {
		t.Fatalf("trusted hosts default = %v, want nil", cfg.TrustedHosts)
	}

	if cfg.PublicMaxConnections != 512 || cfg.PrivateMaxConnections != 64 || cfg.DebugMaxConnections != 8 {
		t.Fatalf("listener connection defaults changed: public=%d private=%d debug=%d",
			cfg.PublicMaxConnections, cfg.PrivateMaxConnections, cfg.DebugMaxConnections)
	}

	cfg, err = parseConfig([]string{
		"-private-http=127.0.0.2:7001",
		"-trusted-hosts= OPS.EXAMPLE.TEST.,ops.example.test,::ffff:192.0.2.10 ",
		"-public-max-connections=100",
		"-private-max-connections=20",
		"-debug-max-connections=2",
	}, io.Discard)
	if err != nil {
		t.Fatal(err)
	}

	if cfg.PrivateHTTPAddr != "127.0.0.2:7001" {
		t.Fatalf("private HTTP override = %q", cfg.PrivateHTTPAddr)
	}

	if !reflect.DeepEqual(cfg.TrustedHosts, []string{"ops.example.test", "192.0.2.10"}) {
		t.Fatalf("trusted hosts were not normalized: %v", cfg.TrustedHosts)
	}

	if cfg.PublicMaxConnections != 100 || cfg.PrivateMaxConnections != 20 || cfg.DebugMaxConnections != 2 {
		t.Fatalf("listener connection overrides ignored: public=%d private=%d debug=%d",
			cfg.PublicMaxConnections, cfg.PrivateMaxConnections, cfg.DebugMaxConnections)
	}
}

func TestEnableLabCompatibility(t *testing.T) {
	for _, tc := range []struct {
		name        string
		args        []string
		wantEnabled bool
		wantError   bool
	}{
		{name: "default disabled"},
		{name: "explicit true", args: []string{"-enable-lab=true"}, wantEnabled: true},
		{name: "explicit false", args: []string{"-enable-lab=false"}},
		{name: "legacy source implies enabled", args: []string{"-lab-sources=/tmp/lab.json"}, wantEnabled: true},
		{name: "explicit true with source", args: []string{"-enable-lab=true", "-lab-sources=/tmp/lab.json"}, wantEnabled: true},
		{name: "explicit true after source", args: []string{"-lab-sources=/tmp/lab.json", "-enable-lab=true"}, wantEnabled: true},
		{name: "explicit false conflicts", args: []string{"-enable-lab=false", "-lab-sources=/tmp/lab.json"}, wantError: true},
		{name: "explicit false after source conflicts", args: []string{"-lab-sources=/tmp/lab.json", "-enable-lab=false"}, wantError: true},
		{name: "empty legacy source stays disabled", args: []string{"-lab-sources="}},
		{name: "explicit false with empty source", args: []string{"-enable-lab=false", "-lab-sources="}},
		{name: "remote access requires opt in", args: []string{"-lab-allow-remote=true"}, wantError: true},
		{name: "trusted LAB Host requires opt in", args: []string{"-lab-allowed-hosts=lab.example.test"}, wantError: true},
		{name: "remote access with opt in", args: []string{"-enable-lab=true", "-lab-allow-remote=true"}, wantEnabled: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cfg, err := parseConfig(tc.args, io.Discard)
			if (err != nil) != tc.wantError {
				t.Fatalf("parseConfig(%v): cfg=%+v err=%v, wantError=%t", tc.args, cfg, err, tc.wantError)
			}

			if err == nil && cfg.EnableLab != tc.wantEnabled {
				t.Fatalf("parseConfig(%v): EnableLab=%t, want %t", tc.args, cfg.EnableLab, tc.wantEnabled)
			}
		})
	}
}

func TestListenerConnectionLimitsMustBePositive(t *testing.T) {
	for _, name := range []string{"public-max-connections", "private-max-connections", "debug-max-connections"} {
		for _, value := range []string{"0", "-1"} {
			_, err := parseConfig([]string{"-" + name + "=" + value}, io.Discard)
			if err == nil || !strings.Contains(err.Error(), name+" must be positive") {
				t.Errorf("%s=%s: expected positive-limit error, got %v", name, value, err)
			}
		}
	}
}

func TestTrustedHostsRejectUnsafeValuesAndValidateDirectCallers(t *testing.T) {
	for _, value := range []string{"*", "*.example.test", "http://example.test", "example.test:8080", "example.test,"} {
		if _, err := parseConfig([]string{"-trusted-hosts=" + value}, io.Discard); err == nil {
			t.Errorf("accepted unsafe trusted host configuration %q", value)
		}
	}

	cfg, err := parseConfig(nil, io.Discard)
	if err != nil {
		t.Fatal(err)
	}

	cfg.TrustedHosts = []string{" OPS.EXAMPLE.TEST. ", "ops.example.test", "::ffff:192.0.2.10"}
	if err := cfg.Validate(); err != nil {
		t.Fatal(err)
	}

	if !reflect.DeepEqual(cfg.TrustedHosts, []string{"ops.example.test", "192.0.2.10"}) {
		t.Fatalf("direct Validate did not normalize trusted hosts: %v", cfg.TrustedHosts)
	}

	cfg.TrustedHosts = []string{"*"}
	if err := cfg.Validate(); err == nil {
		t.Fatal("direct Validate accepted an unsafe trusted host")
	}
}
