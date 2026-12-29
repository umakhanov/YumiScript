package main

import "fmt"

func run() int64 {
	var s, i int64
	for i < 20000000 {
		s += i % 7
		i++
	}
	return s
}

func main() { fmt.Println(run()) }
