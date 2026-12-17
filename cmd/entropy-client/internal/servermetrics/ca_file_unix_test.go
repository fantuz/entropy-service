//go:build unix

package servermetrics

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

func TestCAFileRejectsFIFOWithoutBlocking(t *testing.T) {
	path := filepath.Join(t.TempDir(), "ca.fifo")
	if err := unix.Mkfifo(path, 0o600); err != nil {
		t.Fatal(err)
	}

	result := make(chan error, 1)
	started := time.Now()

	go func() {
		_, err := readCAFile(path)
		result <- err
	}()

	select {
	case err := <-result:
		if err == nil {
			t.Fatal("FIFO was accepted as a CA file")
		}

		if elapsed := time.Since(started); elapsed >= 1500*time.Millisecond {
			t.Fatalf("FIFO rejection took %v, want less than 1.5s", elapsed)
		}
	case <-time.After(2 * time.Second):
		// Release a reader stuck in a regressed blocking open before failing.
		if fd, err := unix.Open(path, unix.O_WRONLY|unix.O_NONBLOCK|unix.O_CLOEXEC, 0); err == nil {
			_ = unix.Close(fd)

			select {
			case <-result:
			case <-time.After(time.Second):
			}
		}

		t.Fatal("opening a CA FIFO blocked")
	}
}

func TestCAFileRejectsDevice(t *testing.T) {
	if _, err := readCAFile(os.DevNull); err == nil {
		t.Fatal("device was accepted as a CA file")
	}
}
