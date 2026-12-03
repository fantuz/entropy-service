package main

import (
	"io"

	"github.com/fantuz/entropy-service/cmd/entropy-server/internal/drbg"
)

// requestGenerator returns the stream that one HTTP request draws from and
// the function that releases it. Call release on every path.
//
// When source is a serving generator, the request gets a private stream. It
// is seeded with 64 bytes from the root on its first read, so a request that
// fails validation or admission, or a HEAD, costs the root nothing. The
// request's own bytes are then generated without the root's mutex, however
// large the response or slow the client; the stream still checks the root's
// freshness gate before every chunk and re-derives its seed after a root
// reseed. No response body is a segment of the root's stream.
//
// Any other reader is returned unchanged: handlers accept an io.Reader so
// that tests can supply deterministic or failing fixtures.
func requestGenerator(source io.Reader) (io.Reader, func()) {
	root, serving := source.(*drbg.DRBG)
	if !serving {
		return source, func() {}
	}

	stream := drbg.NewConnectionReader(root)

	return stream, stream.Close
}
