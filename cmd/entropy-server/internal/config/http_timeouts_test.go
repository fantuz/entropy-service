package config

import (
	"io"
	"testing"
	"time"
)

func TestHTTPTimeoutOptions(t *testing.T) {
	c, err := ParseArguments(nil, io.Discard)
	if err != nil || c.HTTPTimeouts != DefaultHTTPTimeouts() {
		t.Fatalf("expected HTTP defaults, got %+v (%v)", c, err)
	}

	c, err = ParseArguments([]string{
		"-http-read-timeout=3s", "-http-read-header-timeout=2s", "-http-write-timeout=7s",
		"-http-idle-timeout=10s", "-http-sample-idle-timeout=4s", "-http-sample-max-timeout=45s",
	}, io.Discard)

	want := HTTPTimeouts{3 * time.Second, 2 * time.Second, 7 * time.Second, 10 * time.Second, 4 * time.Second, 45 * time.Second}
	if err != nil || c.HTTPTimeouts != want {
		t.Fatalf("expected configured HTTP timeouts, got %+v (%v)", c, err)
	}

	for _, arg := range []string{
		"-http-read-header-timeout=11s",
		"-http-sample-max-timeout=5s",
		"-http-sample-idle-timeout=0s",
		"-http-idle-timeout=999us",
		"-http-write-timeout=11m",
	} {
		if _, err := ParseArguments([]string{arg}, io.Discard); err == nil {
			t.Errorf("accepted invalid %s", arg)
		}
	}
}
