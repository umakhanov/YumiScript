package main

import (
	"fmt"
	"unicode"
)

func run() {
	text := "Привет, мир! 日本語のテキスト 123 😀 hello Ёё 你好世界 42 🎉 ok"
	letters, digits, chars := 0, 0, 0
	for rep := 0; rep < 20000; rep++ {
		for _, c := range text {
			chars++
			if unicode.IsLetter(c) {
				letters++
			} else if unicode.IsDigit(c) {
				digits++
			}
		}
	}
	fmt.Println(letters, digits, chars)
}

func main() { run() }
