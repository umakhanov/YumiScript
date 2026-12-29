package main

import "fmt"

func run() {
	x := 1.0
	acc := 0.0
	for i := 0; i < 2000000; i++ {
		// explicit float64 conversions keep the compiler from fusing multiply-add
		x = float64(x*1.0000001) + 0.5/float64(i+1)
		acc = acc + float64(x*0.000001)
	}
	fmt.Println(int64(x*1000000), int64(acc*1000000))
}

func main() { run() }
