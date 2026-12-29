package main

import (
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
)

func makeDoc() string {
	var sb strings.Builder
	sb.WriteString("[")
	for i := 0; i < 30000; i++ {
		if i > 0 {
			sb.WriteString(",")
		}
		sb.WriteString("{\"id\":" + strconv.Itoa(i) + ",\"v\":" + strconv.Itoa(i%1000) + ",\"tag\":\"t" + strconv.Itoa(i) + "\"}")
	}
	sb.WriteString("]")
	return sb.String()
}

func run() {
	doc := makeDoc()
	var total int64
	for rep := 0; rep < 3; rep++ {
		var items []map[string]interface{}
		if err := json.Unmarshal([]byte(doc), &items); err != nil {
			panic(err)
		}
		for _, it := range items {
			total += int64(it["v"].(float64))
		}
	}
	fmt.Println(len(doc), total)
}

func main() { run() }
