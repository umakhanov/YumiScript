package main

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

func run() {
	path := "/tmp/cross050_files.dat"
	var sb strings.Builder
	for i := 0; i < 100000; i++ {
		sb.WriteString("row " + strconv.Itoa(i) + " abcdefghijklmnopqrstuvwxyz0123456789ABCD\n")
	}
	text := sb.String()
	if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
		panic(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		panic(err)
	}
	back := string(data)
	lines := strings.Split(back, "\n")
	same := "false"
	if back == text {
		same = "true"
	}
	fmt.Println(len(back), len(lines), same)
}

func main() { run() }
