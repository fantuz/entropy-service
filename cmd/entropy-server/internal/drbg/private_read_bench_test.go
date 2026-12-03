package drbg

import (
	"fmt"
	"slices"
	"sync"
	"testing"
	"time"
)

// BenchmarkPrivateReadParallel measures how independent private generators
// scale across cores under one serving root with the stop policy configured,
// as the server runs them. Compare the same frame size across -cpu values:
//
//	go test ./cmd/entropy-server/internal/drbg -run '^$' -bench PrivateReadParallel -cpu=1,2,4,8
//
// Small frames expose the per-read cost of the freshness check; large frames
// are dominated by keystream generation.
func BenchmarkPrivateReadParallel(b *testing.B) {
	for _, algorithm := range []Algorithm{AES256CTR, ChaCha20} {
		for _, size := range []int{64, 4 << 10, 1 << 20} {
			b.Run(fmt.Sprintf("%s/%dB", algorithm, size), func(b *testing.B) {
				root := benchmarkServingRoot(b, algorithm)

				b.SetBytes(int64(size))
				b.ReportAllocs()
				b.ResetTimer()

				b.RunParallel(func(pb *testing.PB) {
					connection := NewConnectionReader(root)
					defer connection.Close()

					frame := make([]byte, size)

					for pb.Next() {
						if _, err := connection.Read(frame); err != nil {
							b.Error(err)

							return
						}
					}
				})
			})
		}
	}
}

// BenchmarkReseedLatencyDuringPrivateReads times a root reseed while private
// generators continuously produce full-size 32 MiB samples. Unlike the RDRAND
// variant it needs no CPU feature, so it runs on every platform.
func BenchmarkReseedLatencyDuringPrivateReads(b *testing.B) {
	for _, algorithm := range []Algorithm{AES256CTR, ChaCha20} {
		for _, readers := range []int{0, 1, 4} {
			b.Run(fmt.Sprintf("%s/%d-readers", algorithm, readers), func(b *testing.B) {
				root := benchmarkServingRoot(b, algorithm)
				stop := make(chan struct{})

				var workers sync.WaitGroup

				for range readers {
					workers.Go(func() {
						connection := NewConnectionReader(root)
						defer connection.Close()

						sample := make([]byte, 32<<20)

						for {
							select {
							case <-stop:
								return
							default:
							}

							if _, err := connection.Read(sample); err != nil {
								b.Error(err)

								return
							}
						}
					})
				}

				var seed [256]byte

				latencies := make([]time.Duration, min(b.N, 4096))
				b.ResetTimer()

				for i := range b.N {
					// Let the readers get back into a sample before each reseed.
					time.Sleep(time.Millisecond)

					start := time.Now()
					err := root.Reseed(seed[:])
					latencies[i%len(latencies)] = time.Since(start)

					if err != nil {
						b.Fatal(err)
					}
				}

				b.StopTimer()
				close(stop)
				workers.Wait()
				slices.Sort(latencies)

				for _, p := range []int{50, 99, 100} {
					at := (p*len(latencies)+99)/100 - 1
					b.ReportMetric(float64(latencies[at])/float64(time.Millisecond), fmt.Sprintf("p%d-ms", p))
				}
			})
		}
	}
}

func benchmarkServingRoot(b *testing.B, algorithm Algorithm) *DRBG {
	b.Helper()

	var seed [64]byte

	root, err := NewDRBGWithAlgorithm(seed[:], algorithm)
	if err != nil {
		b.Fatal(err)
	}

	b.Cleanup(func() { _ = root.Close() })

	if err := root.ConfigureReseedPolicy(ReseedStop, time.Hour); err != nil {
		b.Fatal(err)
	}

	return &root
}
