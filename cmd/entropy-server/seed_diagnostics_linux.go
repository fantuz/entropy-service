//go:build linux

package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"

	"golang.org/x/sys/unix"
)

const kernelPoolUnavailable = " kernel_pool_stats=unavailable"

// Use the opened descriptor's device number so aliases and hardware fallbacks
// are reported accurately. Never treat an operator-supplied path as proc input.
func kernelSeedStats(source io.ReadCloser) string {
	if nonblocking, ok := source.(*nonblockingSeedSource); ok {
		source = nonblocking.ReadCloser
	}

	switch s := source.(type) {
	case getrandomSeedSource:
	case *os.File:
		info, err := s.Stat()
		if err != nil || info.Mode()&os.ModeCharDevice == 0 {
			return ""
		}

		stat, ok := info.Sys().(*syscall.Stat_t)
		if !ok || unix.Major(stat.Rdev) != 1 || (unix.Minor(stat.Rdev) != 8 && unix.Minor(stat.Rdev) != 9) {
			return ""
		}
	default:
		return ""
	}

	return linuxSeedPoolStats("/proc/sys/kernel/random")
}

func linuxSeedPoolStats(dir string) string {
	var detail strings.Builder

	for _, name := range []string{"entropy_avail", "poolsize"} {
		f, err := os.Open(filepath.Join(dir, name))
		if err != nil {
			continue
		}

		b, err := io.ReadAll(io.LimitReader(f, 32))
		_ = f.Close()

		if err != nil || len(b) == 32 {
			continue
		}

		n, err := strconv.ParseUint(strings.TrimSpace(string(b)), 10, 64)
		if err == nil {
			fmt.Fprintf(&detail, " kernel_%s_bits=%d", name, n)
		}
	}

	if detail.Len() == 0 {
		return kernelPoolUnavailable
	}

	return detail.String()
}
