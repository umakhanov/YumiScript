package main

import (
	"fmt"
	"slices"
)

func run() {
	xs := make([]int64, 0, 200000)
	var x int64 = 12345
	for i := 0; i < 200000; i++ {
		x = (x*1103515245 + 12345) % 2147483648
		xs = append(xs, x)
	}
	slices.Sort(xs)
	var h int64 = 7
	for _, v := range xs {
		h = (h*31 + v) % 1000000007
	}
	fmt.Println(xs[0], xs[100000], xs[199999], h)
}

func main() { run() }
