package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"log"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"time"

	"tailscale.com/ipn"
	"tailscale.com/net/netmon"
	"tailscale.com/tsnet"
)

// Inside AlpacaTV. AlpacaAccess.java starts this program, starts it again when it ends, and writes one line of JSON
// to its input whenever the device's network changes: Android 11 and newer don't let programs look that up themselves.
// The input closes when the app is gone, and then this ends too.
//
// The skin does the talking to people, through two files in the shared folder:
//
//	key          put there by the skin: a one-time key. Moved out of the shared folder at once.
//	status.json  {"state": ...}: none (no key yet), connecting, connected, refused (key not accepted), removed (needs a new key)
//
// The device's identity stays in dir, the app's private storage.

type network struct {
	Default    string // interface with the internet connection
	Gateway    string
	Interfaces []struct {
		Name     string
		Index    int
		MTU      int
		Loopback bool
		P2P      bool
		Addrs    []string // "192.168.1.5/24"
	}
}

func (n *network) list() ([]netmon.Interface, error) {
	if n == nil {
		return nil, errors.New("network not known yet")
	}
	var out []netmon.Interface
	for _, i := range n.Interfaces {
		flags := net.FlagUp | net.FlagRunning
		if i.Loopback {
			flags |= net.FlagLoopback
		} else {
			flags |= net.FlagMulticast
		}
		if i.P2P {
			flags |= net.FlagPointToPoint
		}
		addrs := []net.Addr{} // not nil: nil means "ask the system"
		for _, a := range i.Addrs {
			if ip, ipnet, err := net.ParseCIDR(a); err == nil {
				addrs = append(addrs, &net.IPNet{IP: ip, Mask: ipnet.Mask})
			}
		}
		out = append(out, netmon.Interface{Interface: &net.Interface{Index: i.Index, MTU: i.MTU, Name: i.Name, Flags: flags}, AltAddrs: addrs})
	}
	return out, nil
}

func runApp(shared, dir, name, local, to string, verbose bool) {
	var (
		current atomic.Pointer[network]
		server  atomic.Pointer[tsnet.Server] // once started
		first   = make(chan struct{})
		status  = filepath.Join(shared, "status.json")
		drop    = filepath.Join(shared, "key")
		key     = filepath.Join(dir, "key")
		joined  = filepath.Join(dir, "joined") // exists once this device was let in
	)
	must := func(err error) {
		if err != nil {
			log.Fatal(err)
		}
	}
	must(os.MkdirAll(dir, 0o700))
	must(os.MkdirAll(shared, 0o700))
	say := func(state string) {
		log.Print("state: ", state)
		b, _ := json.Marshal(map[string]string{"state": state})
		if err := os.WriteFile(status+".new", b, 0o600); err == nil {
			os.Rename(status+".new", status)
		}
	}
	netmon.RegisterInterfaceGetter(func() ([]netmon.Interface, error) { return current.Load().list() })
	go func() {
		in := bufio.NewScanner(os.Stdin)
		in.Buffer(nil, 1<<20)
		for in.Scan() {
			n := new(network)
			if err := json.Unmarshal(in.Bytes(), n); err != nil {
				log.Print("network: ", err)
				continue
			}
			defaultRoute(n.Default, n.Gateway)
			if current.Swap(n) == nil {
				close(first)
			}
			if s := server.Load(); s != nil {
				s.Sys().NetMon.Get().InjectEvent()
			}
		}
		os.Exit(0) // the app is gone
	}()
	<-first

	// takeKey moves a key from the shared folder to the private one.
	takeKey := func() bool {
		b, err := os.ReadFile(drop)
		if err != nil || len(strings.TrimSpace(string(b))) == 0 {
			return false
		}
		if err := os.WriteFile(key, b, 0o600); err != nil {
			log.Print(err)
			return false
		}
		os.Remove(drop)
		return true
	}
	exists := func(path string) bool { _, err := os.Stat(path); return err == nil }
	waitForKey := func() {
		for !takeKey() {
			time.Sleep(2 * time.Second)
		}
	}
	if !exists(joined) && !takeKey() && !exists(key) {
		say("none")
		waitForKey()
	}

	// Listen before being connected: the Jellyfin add-on tries early, and waits a little instead of failing.
	ln, err := net.Listen("tcp", local)
	must(err)
	say("connecting")
	s := &tsnet.Server{Hostname: name, Dir: filepath.Join(dir, "state"), UserLogf: func(string, ...any) {}} // it would log a sign-in link
	if verbose {
		s.Logf = log.Printf
	}
	if b, err := os.ReadFile(key); err == nil {
		s.AuthKey = strings.TrimSpace(string(b))
	}
	must(s.Start())
	server.Store(s)
	ready := make(chan struct{})
	go func() {
		for {
			c, err := ln.Accept()
			must(err)
			go func() {
				select {
				case <-ready:
					forward(c, s.Dial, to)
				case <-time.After(20 * time.Second):
					c.Close()
				}
			}()
		}
	}()
	for start := time.Now(); ; {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		_, err := s.Up(ctx)
		cancel()
		if err == nil {
			log.Printf("connected after %.1fs", time.Since(start).Seconds())
			break
		}
		// "refused" and "removed" are answers from Tailscale; everything else (no internet, ...) is tried again.
		if state := answer(s, err); state != "" {
			os.Remove(key)
			say(state)
			waitForKey()
			log.Fatal("new key: starting again")
		}
		log.Print("not connected yet: ", err)
	}
	must(os.WriteFile(joined, nil, 0o600))
	os.Remove(key)
	close(ready)
	say("connected")
	go logPath(s)

	lc, err := s.LocalClient()
	must(err)
	for ; ; time.Sleep(10 * time.Second) {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		st, err := lc.StatusWithoutPeers(ctx)
		cancel()
		if err == nil && st.BackendState == ipn.NeedsLogin.String() {
			say("removed")
			waitForKey()
			log.Fatal("new key: starting again")
		}
	}
}

// answer tells whether Tailscale turned this device away, or "" if it could not be asked.
func answer(s *tsnet.Server, err error) string {
	if strings.Contains(err.Error(), "invalid key") {
		return "refused"
	}
	lc, lerr := s.LocalClient()
	if lerr != nil {
		return ""
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	st, lerr := lc.StatusWithoutPeers(ctx)
	if lerr != nil || st.BackendState != ipn.NeedsLogin.String() || st.AuthURL == "" { // the link only comes from the server
		return ""
	}
	return "removed"
}
