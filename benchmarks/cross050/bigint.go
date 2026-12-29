package main

import (
	"fmt"
	"math/big"
)

func fact(n int64) *big.Int {
	f := big.NewInt(1)
	for i := int64(2); i <= n; i++ {
		f.Mul(f, big.NewInt(i))
	}
	return f
}

func run() {
	s := ""
	for rep := 0; rep < 20; rep++ {
		s = fact(1000).String()
	}
	digitSum := 0
	for i := 0; i < len(s); i++ {
		digitSum += int(s[i]) - 48
	}
	fmt.Println(len(s), digitSum, s[:5], s[len(s)-5:])
}

func main() { run() }
