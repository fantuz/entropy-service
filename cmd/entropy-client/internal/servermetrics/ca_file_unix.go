//go:build unix

package servermetrics

import (
	"errors"
	"os"

	"golang.org/x/sys/unix"
)

// openRegularCAFile opens in nonblocking mode before inspecting the handle.
// This keeps FIFOs and device files from wedging configuration while still
// following symlinks whose targets are ordinary files.
func openRegularCAFile(path string) (*os.File, error) {
	fd, err := unix.Open(path, unix.O_RDONLY|unix.O_NONBLOCK|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}

	file := os.NewFile(uintptr(fd), path)
	if file == nil {
		_ = unix.Close(fd)
		return nil, errors.New("invalid CA file descriptor")
	}

	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		_ = file.Close()
		return nil, errors.New("CA file is not a regular file")
	}

	return file, nil
}
