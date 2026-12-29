#!/usr/bin/env python3
"""Every icon, TV banner and splash of the app, from icon-source.png. branding/make.py OUT (keeps Kodi's own paths and sizes)."""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = sys.argv[1]
SRC, FONT = HERE + "/icon-source.png", HERE + "/Roboto-Medium.ttf"
NAME = "AlpacaTV"
def im(*a): subprocess.run(["magick", *map(str, a)], check=True)
def out(p):
    p = os.path.join(OUT, p); os.makedirs(os.path.dirname(p), exist_ok=True); return p
# the source has white outside its rounded corners: cut 3 px inside the edge so no light rim is left
icon = out("work/icon.png")
im(SRC, "-alpha", "set", "(", "-size", "1254x1254", "xc:black", "-fill", "white", "-draw", "roundrectangle 3,3 1250,1250 222,222", ")",
   "-alpha", "off", "-compose", "CopyOpacity", "-composite", icon)
for n in (16, 32, 48, 80, 120, 256): im(icon, "-filter", "Lanczos", "-resize", "%dx%d" % (n, n), out("media/icon%dx%d.png" % (n, n)))
im(icon, "-resize", "512x512", out("media/icon512x512.png"))
def wide(w, h, path, pic, pt, *fmt):
    im("-size", "%dx%d" % (w, h), "radial-gradient:#123a78-#070b18", "(", icon, "-resize", "%dx%d" % (pic, pic), ")",
       "-gravity", "west", "-geometry", "+%d+0" % (h // 12), "-composite",
       "-font", FONT, "-pointsize", pt, "-fill", "white", "-gravity", "west", "-annotate", "+%d+0" % (pic + h // 6), NAME, *fmt, out(path))
wide(320, 180, "tools/android/packaging/media/drawable-xhdpi/banner.png", 136, 31)
wide(1280, 720, "work/banner-large.png", 544, 124)
im("-size", "1920x1080", "radial-gradient:#0d2550-#05070f", "(", icon, "-resize", "460x460", ")", "-gravity", "center", "-composite", "-quality", "92", out("media/splash.jpg"))
im("-size", "1920x1080", "radial-gradient:#0d2550-#05070f", "(", icon, "-resize", "460x460", ")", "-gravity", "center", "-composite", out("media/applaunch_screen.png"))
for d, n in (("ldpi", 36), ("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
    im(icon, "-filter", "Lanczos", "-resize", "%dx%d" % (n, n), out("tools/android/packaging/media/drawable-%s/ic_launcher.png" % d))
