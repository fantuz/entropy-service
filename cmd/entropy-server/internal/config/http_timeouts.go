package config

import (
	"errors"
	"flag"
	"time"
)

// HTTPTimeouts holds the transport defaults shared by both listeners and the
// separate transfer bounds for the two raw sample routes.
type HTTPTimeouts struct {
	Read       time.Duration
	ReadHeader time.Duration
	Write      time.Duration
	Idle       time.Duration
	SampleIdle time.Duration
	SampleMax  time.Duration
}

func DefaultHTTPTimeouts() HTTPTimeouts {
	return HTTPTimeouts{
		Read: 10 * time.Second, ReadHeader: 10 * time.Second, Write: 10 * time.Second,
		Idle: 60 * time.Second, SampleIdle: 10 * time.Second, SampleMax: 2 * time.Minute,
	}
}

func (c HTTPTimeouts) WithDefaults() HTTPTimeouts {
	defaults := DefaultHTTPTimeouts()
	if c == (HTTPTimeouts{}) {
		return defaults
	}

	return c
}

func registerHTTPTimeoutFlags(flags *flag.FlagSet, c *HTTPTimeouts) {
	d := DefaultHTTPTimeouts()
	flags.DurationVar(&c.Read, "http-read-timeout", d.Read, "HTTP/S request read deadline (1ms..10m)")
	flags.DurationVar(&c.ReadHeader, "http-read-header-timeout", d.ReadHeader, "HTTP/S request header deadline (1ms..10m)")
	flags.DurationVar(&c.Write, "http-write-timeout", d.Write, "HTTP/S ordinary response write deadline (1ms..10m)")
	flags.DurationVar(&c.Idle, "http-idle-timeout", d.Idle, "HTTP/S keep-alive idle timeout (1ms..10m)")
	flags.DurationVar(&c.SampleIdle, "http-sample-idle-timeout", d.SampleIdle, "HTTP/S raw sample write progress timeout (1ms..10m)")
	flags.DurationVar(&c.SampleMax, "http-sample-max-timeout", d.SampleMax, "HTTP/S raw sample absolute transfer deadline (1ms..10m)")
}

func (c HTTPTimeouts) validate() error {
	for _, d := range []time.Duration{c.Read, c.ReadHeader, c.Write, c.Idle, c.SampleIdle, c.SampleMax} {
		if d < time.Millisecond || d > 10*time.Minute {
			return errors.New("HTTP timeouts must be between 1ms and 10m")
		}
	}

	if c.ReadHeader > c.Read || c.SampleIdle > c.SampleMax {
		return errors.New("http-read-header-timeout must not exceed http-read-timeout; http-sample-idle-timeout must not exceed http-sample-max-timeout")
	}

	return nil
}
