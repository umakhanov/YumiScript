package main

import (
	"fmt"
	"strings"
)

func build() string {
	var sb strings.Builder
	for i := 0; i < 200000; i++ {
		sb.WriteByte(byte(97 + i%26))
	}
	return sb.String()
}

func checksum(s string) int64 {
	var h int64 = 7
	for i := 0; i < len(s); i++ {
		h = (h*31 + int64(s[i])) % 1000000007
	}
	return h
}

func run() {
	var total int64
	n := 0
	for rep := 0; rep < 5; rep++ {
		s := build()
		s = strings.ReplaceAll(s, "abc", "X")
		s = strings.ReplaceAll(s, "mno", "__")
		total = (total + checksum(s)) % 1000000007
		n = len(s)
	}
	fmt.Println(n, total)
}

func main() { run() }
