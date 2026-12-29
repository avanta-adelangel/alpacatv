//go:build !android

package main

func defaultRoute(iface, gateway string) {} // looked up by Tailscale itself
