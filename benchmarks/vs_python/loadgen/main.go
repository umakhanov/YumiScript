// Small HTTP load generator for the YumiScript benchmarks: N keep-alive connections for a fixed time against one URL.
// Prints one JSON line: requests, errors, rps and latency percentiles. Standard library only.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

func main() {
	port := flag.Int("port", 8123, "port on 127.0.0.1")
	method := flag.String("method", "GET", "HTTP method")
	path := flag.String("path", "/", "request path")
	body := flag.String("body", "", "request body (JSON)")
	conns := flag.Int("c", 32, "connections")
	secs := flag.Float64("t", 5, "seconds")
	flag.Parse()

	host := fmt.Sprintf("127.0.0.1:%d", *port)
	var req bytes.Buffer
	fmt.Fprintf(&req, "%s %s HTTP/1.1\r\nHost: %s\r\nConnection: keep-alive\r\n", *method, *path, host)
	if *body != "" {
		fmt.Fprintf(&req, "Content-Type: application/json\r\nContent-Length: %d\r\n", len(*body))
	}
	req.WriteString("\r\n")
	req.WriteString(*body)
	raw := req.Bytes()

	deadline := time.Now().Add(time.Duration(*secs * float64(time.Second)))
	var mu sync.Mutex
	var all []float64
	errors, opened := 0, 0
	var wg sync.WaitGroup
	for i := 0; i < *conns; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			var lat []float64
			var conn net.Conn
			var rd *bufio.Reader
			bad, dials := 0, 0
			for time.Now().Before(deadline) {
				start := time.Now()
				if conn == nil {
					c, err := net.DialTimeout("tcp", host, 3*time.Second)
					if err != nil {
						bad++
						time.Sleep(5 * time.Millisecond)
						continue
					}
					conn, rd = c, bufio.NewReaderSize(c, 16384)
					dials++
				}
				conn.SetDeadline(time.Now().Add(10 * time.Second))
				if _, err := conn.Write(raw); err != nil {
					bad++
					conn.Close()
					conn = nil
					continue
				}
				status, length, closing, err := readHead(rd)
				if err == nil && length > 0 {
					_, err = io.CopyN(io.Discard, rd, int64(length))
				} else if err == nil && closing {
					io.Copy(io.Discard, rd) // no length: the body ends when the server closes
				}
				if err != nil {
					bad++
					conn.Close()
					conn = nil
					continue
				}
				if status != 200 && status != 201 {
					bad++
				}
				lat = append(lat, float64(time.Since(start))/float64(time.Millisecond))
				if closing {
					conn.Close()
					conn = nil
				}
			}
			if conn != nil {
				conn.Close()
			}
			mu.Lock()
			all = append(all, lat...)
			errors += bad
			opened += dials
			mu.Unlock()
		}()
	}
	wg.Wait()
	sort.Float64s(all)
	pick := func(q float64) float64 {
		if len(all) == 0 {
			return 0
		}
		i := int(float64(len(all)) * q)
		if i >= len(all) {
			i = len(all) - 1
		}
		return all[i]
	}
	out := map[string]any{"requests": len(all), "errors": errors, "connections_opened": opened,
		"rps": float64(len(all)) / *secs, "p50_ms": pick(.5), "p95_ms": pick(.95), "p99_ms": pick(.99)}
	json.NewEncoder(os.Stdout).Encode(out)
}

func readHead(rd *bufio.Reader) (status, length int, closing bool, err error) {
	line, err := rd.ReadString('\n')
	if err != nil {
		return
	}
	parts := strings.SplitN(line, " ", 3)
	if len(parts) < 2 {
		err = io.ErrUnexpectedEOF
		return
	}
	status, _ = strconv.Atoi(parts[1])
	if strings.HasPrefix(parts[0], "HTTP/1.0") {
		closing = true
	}
	for {
		line, err = rd.ReadString('\n')
		if err != nil {
			return
		}
		line = strings.TrimSpace(line)
		if line == "" {
			return
		}
		low := strings.ToLower(line)
		if strings.HasPrefix(low, "content-length:") {
			length, _ = strconv.Atoi(strings.TrimSpace(line[len("content-length:"):]))
		}
		if strings.HasPrefix(low, "connection:") && strings.Contains(low, "close") {
			closing = true
		}
	}
}
