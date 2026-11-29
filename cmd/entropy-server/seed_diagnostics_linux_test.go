//go:build linux

package main

import (
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestKernelSeedPoolStatsOnlyUseValidNumbers(t *testing.T) {
	dir := t.TempDir()
	write := func(name, value string) {
		t.Helper()

		if err := os.WriteFile(filepath.Join(dir, name), []byte(value), 0o600); err != nil {
			t.Fatal(err)
		}
	}

	if got := linuxSeedPoolStats(dir); got != kernelPoolUnavailable {
		t.Fatal(got)
	}

	write("entropy_avail", "0\n")
	write("poolsize", "256\n")
	write("boot_id", "private-identifier")

	if got := linuxSeedPoolStats(dir); got != " kernel_entropy_avail_bits=0 kernel_poolsize_bits=256" {
		t.Fatal(got)
	}

	write("entropy_avail", "FAULT\nsensitive")

	if got := linuxSeedPoolStats(dir); got != " kernel_poolsize_bits=256" {
		t.Fatal(got)
	}

	write("poolsize", strings.Repeat(" ", 30)+"42\n")

	if got := linuxSeedPoolStats(dir); got != kernelPoolUnavailable {
		t.Fatal(got)
	}
}

func TestKernelSeedDiagnosticsIdentifyTheOpenedSourceAndLimitProbes(t *testing.T) {
	// An arbitrary operator path can refer to the real kernel RNG.
	alias := filepath.Join(t.TempDir(), "source")
	if err := os.Symlink(DefaultCSPRNG, alias); err != nil {
		t.Fatal(err)
	}

	src, err := openCharacterEntropySource(alias)
	if err != nil {
		t.Fatal(err)
	}
	defer src.Close()

	d := seedDiagnostics{requested: alias, active: alias, opened: src}
	if got := d.failure("read root seed", io.ErrUnexpectedEOF, 64).Error(); !strings.Contains(got, " kernel_") {
		t.Fatal(got)
	}

	if got := d.failure("reseed entropy read failed", io.ErrUnexpectedEOF, 256).Error(); strings.Contains(got, " kernel_") {
		t.Fatal("redundant proc check on repeated error:", got)
	}

	d.lastProbe = time.Now().Add(-2 * time.Minute)
	if got := d.failure("reseed entropy read failed", io.EOF, 256).Error(); !strings.Contains(got, " kernel_") {
		t.Fatal(got)
	}

	other, err := os.Open("/dev/null")
	if err != nil {
		t.Fatal(err)
	}
	defer other.Close()

	d = seedDiagnostics{requested: DefaultCSPRNG, active: DefaultCSPRNG, opened: other}
	if got := d.failure("read root seed", io.EOF, 64).Error(); strings.Contains(got, " kernel_") {
		t.Fatal("reported kernel pool for a different character device:", got)
	}

	fallback, err := openOSSeedSource()
	if err != nil {
		t.Fatal(err)
	}
	defer fallback.Close()

	d = seedDiagnostics{requested: "/dev/custom", active: sourceOSFallback, opened: fallback}
	if got := d.failure("read root seed", io.EOF, 64).Error(); !strings.Contains(got, " fallback=true") || !strings.Contains(got, " kernel_") {
		t.Fatal(got)
	}
}
