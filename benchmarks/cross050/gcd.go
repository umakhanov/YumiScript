package main

import "fmt"

func gcd(a, b int64) int64 {
	for b != 0 {
		a, b = b, a%b
	}
	return a
}

func run() int64 {
	var total int64
	for a := int64(1); a <= 2000; a++ {
		for b := int64(1); b <= 2000; b++ {
			total += gcd(a, b)
		}
	}
	return total
}

func main() { fmt.Println(run()) }
