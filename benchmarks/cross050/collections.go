package main

import "fmt"

func run() {
	var lb []int64
	for i := 0; i < 1000000; i++ {
		lb = append(lb, int64(i%1000))
	}
	var s1 int64
	i := 0
	for i < len(lb) {
		s1 += lb[i]
		i++
	}
	var s2 int64
	for k := 0; k < 500000; k++ {
		s2 += lb[len(lb)-1]
		lb = lb[:len(lb)-1]
	}
	fmt.Println(s1, s2, len(lb))
}

func main() { run() }
