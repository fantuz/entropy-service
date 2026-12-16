package metrics

import "testing"

func TestServingTotalsSeparatePayloadAndGeneratorBytes(t *testing.T) {
	want := ServingSnapshot()

	AddHTTPRequests(2)
	AddWSSession()
	AddWSPayloads(3)
	AddTCPConnection()
	AddHTTPBodyBytes(128)
	AddWSPayloadBytes(192)
	AddBytesGenerated(448)

	want.HTTPRequests += 2
	want.WSSessions++
	want.WSMessages += 3
	want.TCPConnections++
	want.HTTPBodyBytes += 128
	want.WSPayloadBytes += 192

	want.GeneratedBytes += 448
	if got := ServingSnapshot(); got != want {
		t.Fatalf("serving totals = %+v, want %+v", got, want)
	}
}
