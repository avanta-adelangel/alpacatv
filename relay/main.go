// relay: AlpacaTV's private way to Jellyfin, without a VPN on the device.
//
//	relay -gateway -name jellyfin -to 127.0.0.1:8096   at home: tailnet port 8096 -> Jellyfin, nothing else
//	relay -app DIR -name tv -to jellyfin:8096          inside AlpacaTV, started by AlpacaAccess.java (see app.go)
//	relay -name tv -to jellyfin:8096                   on a device by hand: 127.0.0.1:18096 -> tailnet -> home
//
// The one-time key comes from the file in -key and is only needed the first time; the device's identity lives in -dir.
package main

import (
	"context"
	"flag"
	"io"
	"log"
	"net"
	"os"
	"strings"
	"time"

	"tailscale.com/envknob"
	"tailscale.com/tsnet"
)

func main() {
	gateway := flag.Bool("gateway", false, "accept from the tailnet and forward to -to on the local network")
	name := flag.String("name", "", "device name in the tailnet")
	to := flag.String("to", "", "host:port to forward to")
	local := flag.String("listen", "127.0.0.1:18096", "local address (device side)")
	dir := flag.String("dir", "relay-state", "where the device's identity is kept")
	key := flag.String("key", "", "file with a one-time auth key (first start only)")
	dns := flag.String("dns", "", "DNS server, for systems without /etc/resolv.conf (Android)")
	port := flag.Uint("port", 0, "fixed UDP port for the encrypted traffic, for a firewall rule (0 = any)")
	verbose := flag.Bool("verbose", false, "log what Tailscale does")
	app := flag.String("app", "", "run inside AlpacaTV; the folder shared with the skin")
	flag.Parse()
	if *name == "" || *to == "" {
		log.Fatal("-name and -to are needed")
	}
	if host, _, err := net.SplitHostPort(*local); err != nil || !net.ParseIP(host).IsLoopback() {
		log.Fatal("-listen must be a loopback address: anything else would share Jellyfin with the whole network")
	}
	envknob.SetNoLogsNoSupport() // no log upload to Tailscale
	if *app != "" {
		runApp(*app, *dir, *name, *local, *to, *verbose)
		return
	}
	if *dns != "" {
		net.DefaultResolver = &net.Resolver{PreferGo: true, Dial: func(ctx context.Context, network, _ string) (net.Conn, error) {
			return (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, network, net.JoinHostPort(*dns, "53"))
		}}
	}
	if err := os.MkdirAll(*dir, 0o700); err != nil {
		log.Fatal(err)
	}
	s := &tsnet.Server{Hostname: *name, Dir: *dir, UserLogf: log.Printf, Port: uint16(*port)}
	if *verbose {
		s.Logf = log.Printf
	}
	if *key != "" {
		b, err := os.ReadFile(*key)
		if err != nil {
			log.Fatal(err)
		}
		s.AuthKey = strings.TrimSpace(string(b))
	}
	defer s.Close()
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	start := time.Now()
	st, err := s.Up(ctx)
	if err != nil {
		log.Fatal("not connected: ", err)
	}
	log.Printf("connected after %.1fs as %v, tags %v", time.Since(start).Seconds(), st.TailscaleIPs, st.Self.Tags)

	var ln net.Listener
	dial := s.Dial
	if *gateway {
		_, port, err := net.SplitHostPort(*to)
		if err != nil {
			log.Fatal(err)
		}
		ln, err = s.Listen("tcp", ":"+port)
		if err != nil {
			log.Fatal(err)
		}
		dial = (&net.Dialer{Timeout: 10 * time.Second}).DialContext
	} else {
		var err error
		if ln, err = net.Listen("tcp", *local); err != nil {
			log.Fatal(err)
		}
	}
	log.Printf("forwarding %v -> %s", ln.Addr(), *to)
	go logPath(s)
	for {
		c, err := ln.Accept()
		if err != nil {
			log.Fatal(err)
		}
		go forward(c, dial, *to)
	}
}

func forward(c net.Conn, dial func(context.Context, string, string) (net.Conn, error), to string) {
	defer c.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	up, err := dial(ctx, "tcp", to)
	if err != nil {
		log.Print("dial: ", err)
		return
	}
	defer up.Close()
	done := make(chan struct{}, 2)
	pipe := func(dst, src net.Conn) {
		io.Copy(dst, src)
		if h, ok := dst.(interface{ CloseWrite() error }); ok {
			h.CloseWrite()
		}
		done <- struct{}{}
	}
	go pipe(up, c)
	go pipe(c, up)
	<-done
	<-done
}

// logPath reports when the way to a peer changes: direct, or through one of Tailscale's relay servers (slower).
func logPath(s *tsnet.Server) {
	lc, err := s.LocalClient()
	if err != nil {
		return
	}
	last := map[string]string{}
	for ; ; time.Sleep(3 * time.Second) {
		st, err := lc.Status(context.Background())
		if err != nil {
			continue
		}
		for _, p := range st.Peer {
			way := "idle"
			if p.CurAddr != "" {
				way = "direct"
			} else if p.Active {
				way = "through Tailscale's server " + p.Relay
			}
			if last[p.HostName] != way {
				last[p.HostName] = way
				log.Printf("path to %s: %s", p.HostName, way)
			}
		}
	}
}
