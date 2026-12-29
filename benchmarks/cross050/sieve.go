package main

import "fmt"

func run() int {
	n := 3000
	flags := make([]bool, n+1)
	for k := range flags {
		flags[k] = true
	}
	for i := 2; i*i <= n; i++ {
		if flags[i] {
			for j := i * i; j <= n; j += i {
				flags[j] = false
			}
		}
	}
	count := 0
	for m := 2; m <= n; m++ {
		if flags[m] {
			count++
		}
	}
	return count
}

func main() { fmt.Println(run()) }
