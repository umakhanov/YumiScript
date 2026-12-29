// yhp-tls: TLS client pipe for YumiScript native programs (prototype of the "helper process" mechanism, docs/SYSLIB_MECHANISM.md).
//
//	yhp-tls [--plain] [--starttls postgres] [--ca FILE] [--sni NAME] [--timeout SECONDS] HOST PORT
//
// Resolves HOST (the static YumiScript ELF has no resolver), connects, does the TLS handshake (certificate and host name verified against the
// system roots or --ca; there is no way to switch verification off) and then relays bytes: standard input -> TLS stream, TLS stream -> standard
// output.  Protocol YHP1-TLS: the FIRST line on standard output is "OK <tls version> <cipher>" or "ERR <message>" (then exit status 2); after it
// the stream is opaque.  --starttls postgres: before the handshake the helper sends the PostgreSQL SSLRequest (8 bytes) on the plain connection and goes on only when the server answers
// 'S' (an 'N' or anything else is "ERR server does not support TLS" / "ERR unexpected answer to the SSL request"); it then relays the PostgreSQL protocol over TLS.  End of standard input half-closes the connection (close_notify + FIN); the helper exits as soon as the peer closes (the bytes it sent are written first).
package main

import (
	"crypto/tls"
	"crypto/x509"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"strings"
	"time"
)

func die(format string, a ...interface{}) {
	msg := strings.ReplaceAll(fmt.Sprintf(format, a...), "\n", " ")
	fmt.Printf("ERR %s\n", msg)
	os.Exit(2)
}

func main() {
	plain := flag.Bool("plain", false, "no TLS: relay plain TCP (name resolution only)")
	starttls := flag.String("starttls", "", "protocol that upgrades to TLS inside the connection (only: postgres)")
	ca := flag.String("ca", "", "PEM file with the trusted roots (default: system roots)")
	sni := flag.String("sni", "", "server name for verification and SNI (default HOST)")
	timeout := flag.Int("timeout", 15, "connect and handshake timeout in seconds")
	flag.Parse()
	if flag.NArg() != 2 {
		die("usage: yhp-tls [--plain] [--starttls postgres] [--ca FILE] [--sni NAME] [--timeout S] HOST PORT")
	}
	if *starttls != "" && (*starttls != "postgres" || *plain) {
		die("--starttls takes only the value postgres and cannot be combined with --plain")
	}
	host, port := flag.Arg(0), flag.Arg(1)
	d := net.Dialer{Timeout: time.Duration(*timeout) * time.Second}
	raw, err := d.Dial("tcp", net.JoinHostPort(host, port))
	if err != nil {
		die("connect: %v", err)
	}
	var conn io.ReadWriteCloser = raw
	var closeWrite func()
	if *plain {
		fmt.Printf("OK plain\n")
		closeWrite = func() { raw.(*net.TCPConn).CloseWrite() }
	} else {
		cfg := &tls.Config{ServerName: host, MinVersion: tls.VersionTLS12}
		if *sni != "" {
			cfg.ServerName = *sni
		}
		if *ca != "" {
			pem, err := os.ReadFile(*ca)
			if err != nil {
				die("ca: %v", err)
			}
			pool := x509.NewCertPool()
			if !pool.AppendCertsFromPEM(pem) {
				die("ca: no certificates in %s", *ca)
			}
			cfg.RootCAs = pool
		}
		if *starttls == "postgres" {
			raw.SetDeadline(time.Now().Add(time.Duration(*timeout) * time.Second))
			if _, err := raw.Write([]byte{0, 0, 0, 8, 4, 210, 22, 47}); err != nil {
				die("ssl request: %v", err)
			}
			answer := make([]byte, 1)
			if _, err := io.ReadFull(raw, answer); err != nil {
				die("ssl request: %v", err)
			}
			if answer[0] == 'N' {
				die("server does not support TLS")
			}
			if answer[0] != 'S' {
				die("unexpected answer to the SSL request")
			}
		}
		c := tls.Client(raw, cfg)
		raw.SetDeadline(time.Now().Add(time.Duration(*timeout) * time.Second))
		if err := c.Handshake(); err != nil {
			die("handshake: %v", err)
		}
		raw.SetDeadline(time.Time{})
		st := c.ConnectionState()
		fmt.Printf("OK %s %s\n", tls.VersionName(st.Version), tls.CipherSuiteName(st.CipherSuite))
		conn = c
		closeWrite = func() { c.CloseWrite() }
	}
	done := make(chan struct{})
	go func() {
		io.Copy(os.Stdout, conn)
		close(done)
		// the peer closed (or the stream broke): everything it sent has been written to stdout above, so end now instead of waiting for the
		// client to close standard input (a client that reads until the end of the stream would otherwise wait forever)
		conn.Close()
		os.Exit(0)
	}()
	io.Copy(conn, os.Stdin)
	closeWrite()
	<-done
	conn.Close()
}
