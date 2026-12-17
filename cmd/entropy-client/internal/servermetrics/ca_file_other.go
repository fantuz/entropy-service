//go:build !unix

package servermetrics

import (
	"errors"
	"os"
)

// Platforms without Unix nonblocking open get a conservative check on both
// sides of open. The first check avoids opening known special files; the
// second check protects against a path changing during the open.
func openRegularCAFile(path string) (*os.File, error) {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil, errors.New("CA file is not a regular file")
	}

	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}

	openedInfo, err := file.Stat()
	if err != nil || !openedInfo.Mode().IsRegular() || !os.SameFile(info, openedInfo) {
		_ = file.Close()
		return nil, errors.New("CA file is not a regular file")
	}

	return file, nil
}
