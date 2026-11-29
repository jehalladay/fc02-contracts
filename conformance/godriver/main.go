// Conformance driver for the Go binding (FC02-D01 s.4 items 3-5).
//
// Reads a JSON array of {"id", "schema", "input"} cases on stdin, decodes each
// input through the committed Go binding and writes {"<id>": true|false} on
// stdout (true = the binding accepted the document). A schema with no decoder
// is a hard error, never a silent skip.
package main

import (
	"encoding/json"
	"fmt"
	"os"

	fc02 "github.com/jehalladay/fc02-contracts/bindings/go"
)

type testCase struct {
	ID     string          `json:"id"`
	Schema string          `json:"schema"`
	Input  json.RawMessage `json:"input"`
}

var decoders = map[string]func([]byte) error{
	"current-ref.schema.json":        func(b []byte) error { _, err := fc02.DecodeCurrentRef(b); return err },
	"entity-ref.schema.json":         func(b []byte) error { _, err := fc02.DecodeEntityRef(b); return err },
	"next-action-ref.schema.json":    func(b []byte) error { _, err := fc02.DecodeNextActionRef(b); return err },
	"semantic-owner-ref.schema.json": func(b []byte) error { _, err := fc02.DecodeSemanticOwnerRef(b); return err },
}

func main() {
	var cases []testCase
	if err := json.NewDecoder(os.Stdin).Decode(&cases); err != nil {
		fmt.Fprintln(os.Stderr, "godriver: bad request:", err)
		os.Exit(2)
	}
	verdicts := map[string]bool{}
	for _, c := range cases {
		dec, ok := decoders[c.Schema]
		if !ok {
			fmt.Fprintln(os.Stderr, "godriver: no decoder for schema", c.Schema)
			os.Exit(2)
		}
		verdicts[c.ID] = dec(c.Input) == nil
	}
	if err := json.NewEncoder(os.Stdout).Encode(verdicts); err != nil {
		fmt.Fprintln(os.Stderr, "godriver:", err)
		os.Exit(2)
	}
}
