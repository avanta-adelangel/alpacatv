# AlpacaTV

[Kodi](https://github.com/xbmc/xbmc) with its own name and icon and the [Pyrus (alpaca)](https://github.com/avanta-adelangel/pyrus) skin and the [Jellyfin](https://github.com/jellyfin/jellyfin-kodi) add-on built in,
for family and friends. Not affiliated with Team Kodi. GPL-2.0, like Kodi.

This repo holds only the changes: `apply.py` lists and makes all of them, on the Kodi version named in `.github/workflows/build.yml`.
Builds (Actions > build > Artifacts): `arm` for most Google TV devices, `arm64` for the rest.
They carry a throwaway signature and won't update an installed app; `sign.sh BUILD` makes the real ones, on the machine that has the key.

Private access: `relay/` lets the app reach Jellyfin at home through [Tailscale](https://github.com/tailscale/tailscale) (BSD-3-Clause), for this app only: no VPN on the device,
no open port at home. `relay/app.go` is the app's side, `relay/home/` the service at home, `relay/policy.hujson` the access rules. It does nothing until the device gets a one-time key.
`invite.py NAME` turns such a key into a short code for someone's TV.

New icon: replace `branding/icon-source.png`, then `python3 branding/make.py branding/out` (needs ImageMagick).
