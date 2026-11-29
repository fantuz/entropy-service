//go:build !linux

package main

import "io"

func kernelSeedStats(io.ReadCloser) string { return "" }
