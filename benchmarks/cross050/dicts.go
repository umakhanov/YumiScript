package main

import (
	"fmt"
	"strconv"
)

func run() {
	m := make(map[string]int64)
	for i := 0; i < 200000; i++ {
		m[strconv.Itoa(i)] = int64(i) * 3
	}
	var total int64
	for i := 0; i < 200000; i++ {
		total += m[strconv.Itoa(i)]
	}
	fmt.Println(total, len(m))
}

func main() { run() }
