package main

import (
	"bufio"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/url"

	"github.com/gorilla/websocket"
)

type byteFrameFormat string

const (
	byteFrameJSON    byteFrameFormat = "json"
	byteFrameCompact byteFrameFormat = "compact"
	byteFramePreview byteFrameFormat = "preview"
	byteFrameHash    byteFrameFormat = "hash"

	previewPrefixBytes = 256
	previewHeaderBytes = 4 + sha256.Size
)

func parseByteFrameFormat(query url.Values) (byteFrameFormat, error) {
	values, present := query["format"]
	if !present {
		return byteFrameJSON, nil
	}

	if len(values) == 1 {
		switch format := byteFrameFormat(values[0]); format {
		case byteFrameJSON, byteFrameCompact, byteFramePreview, byteFrameHash:
			return format, nil
		}
	}

	return "", errors.New("format must be supplied once as json, compact, preview or hash")
}

// JSON text is produced in small pieces. jsonScratchBytes is the encoder's own
// buffer; jsonWriteBufferBytes is the connection's WebSocket write buffer, at
// least half the scratch so that gorilla copies each flush into it and sends
// whole fragments. A write of more than twice the write buffer bypasses it and
// allocates twice per fragment. Both buffers live as long as the connection
// and are covered by wsJSONEncodeMemory.
const (
	jsonScratchBytes     = 16 << 10
	jsonWriteBufferBytes = 32 << 10
)

// byteFrameEncoder encodes the frames of one connection. It keeps the JSON
// scratch for the life of that connection, so a stream allocates nothing per
// frame that depends on the sample size. The scratch is never pooled or shared
// between connections.
type byteFrameEncoder struct {
	format byteFrameFormat
	json   *bufio.Writer
}

func newByteFrameEncoder(format byteFrameFormat) *byteFrameEncoder {
	encoder := &byteFrameEncoder{format: format}
	if format == byteFrameJSON {
		encoder.json = bufio.NewWriterSize(nil, jsonScratchBytes)
	}

	return encoder
}

// byteFrameUpgrader selects the WebSocket write buffer for a format: JSON
// streams batch their text in it, the other formats write each sample through.
func byteFrameUpgrader(format byteFrameFormat) *websocket.Upgrader {
	if format == byteFrameJSON {
		return &jsonFrameUpgrader
	}

	return &upgrader
}

var jsonFrameUpgrader = websocket.Upgrader{WriteBufferSize: jsonWriteBufferBytes}

func writeByteFrame(conn *websocket.Conn, data []byte, encoder *byteFrameEncoder) error {
	kind := websocket.TextMessage
	if encoder.format == byteFrameCompact || encoder.format == byteFramePreview {
		kind = websocket.BinaryMessage
	}

	return writeObservedPayload(conn, kind, func(w io.Writer) error {
		return encoder.encode(w, data)
	})
}

// encodeByteFrame encodes a single frame with scratch of its own.
func encodeByteFrame(w io.Writer, data []byte, format byteFrameFormat) error {
	return newByteFrameEncoder(format).encode(w, data)
}

func (e *byteFrameEncoder) encode(w io.Writer, data []byte) error {
	digest := sha256.Sum256(data)

	switch e.format {
	case byteFramePreview:
		// Preview v1: full sample length (big endian), its digest, then its prefix.
		var frame [previewHeaderBytes + previewPrefixBytes]byte
		binary.BigEndian.PutUint32(frame[:4], uint32(len(data)))
		copy(frame[4:previewHeaderBytes], digest[:])
		n := copy(frame[previewHeaderBytes:], data)
		_, err := w.Write(frame[:previewHeaderBytes+n])

		return err
	case byteFrameCompact:
		// Compact v1: one binary message containing the 32-byte SHA-256 digest
		// followed by the requested raw bytes. Separate writes avoid a large copy.
		if _, err := w.Write(digest[:]); err != nil {
			return err
		}

		_, err := w.Write(data)

		return err
	case byteFrameHash:
		// A colour display needs the digest, not two encodings of every byte.
		return json.NewEncoder(w).Encode(struct {
			Hash  string `json:"hash"`
			Bytes int    `json:"bytes"`
		}{Hash: hex.EncodeToString(digest[:]), Bytes: len(data)})
	case byteFrameJSON:
		e.json.Reset(w)
		defer e.json.Reset(nil) // Do not retain the message writer.

		return writeByteFrameJSON(e.json, data, digest)
	default:
		return errors.New("unsupported byte frame format")
	}
}

// Hex, standard Base64 and the digest contain no JSON metacharacters. Stream
// them into one text message with the same field order and trailing newline as
// json.Encoder. Each piece is encoded straight into the free part of the
// caller's buffer, so the frame allocates nothing. A frame smaller than the
// buffer is one write.
func writeByteFrameJSON(out *bufio.Writer, data []byte, digest [sha256.Size]byte) error {
	// bufio.Writer retains the first write error until Flush.
	_, _ = out.WriteString(`{"hex":"`)

	for rest := data; len(rest) > 0; {
		n, err := encodingRoom(out, len(rest), 1, 2)
		if err != nil {
			return err
		}

		_, _ = out.Write(hex.AppendEncode(out.AvailableBuffer(), rest[:n]))
		rest = rest[n:]
	}

	_, _ = out.WriteString(`","base64":"`)

	// Whole three-byte groups keep padding out of every piece but the last.
	for rest := data; len(rest) > 0; {
		n, err := encodingRoom(out, len(rest), 3, 4)
		if err != nil {
			return err
		}

		_, _ = out.Write(base64.StdEncoding.AppendEncode(out.AvailableBuffer(), rest[:n]))
		rest = rest[n:]
	}

	_, _ = out.WriteString(`","hash":"`)

	if out.Available() < hex.EncodedLen(len(digest)) {
		if err := out.Flush(); err != nil {
			return err
		}
	}

	_, _ = out.Write(hex.AppendEncode(out.AvailableBuffer(), digest[:]))
	_, _ = out.WriteString("\"}\n")

	return out.Flush()
}

// encodingRoom reports how many of the remaining source bytes can be encoded
// into the buffer's free space, where each group of source bytes becomes
// encoded bytes of text. It flushes first when not even one group fits. The
// last piece of a sample may end in a partial group.
func encodingRoom(buffer *bufio.Writer, remaining, group, encoded int) (int, error) {
	if buffer.Available() < encoded {
		if err := buffer.Flush(); err != nil {
			return 0, err
		}
	}

	return min(remaining, buffer.Available()/encoded*group), nil
}
