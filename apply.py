#!/usr/bin/env python3
"""Turn a Kodi source tree into AlpacaTV.   apply.py KODI_DIR [BUILD_NUMBER]

Kodi itself is not in this repo: the build fetches KODI_TAG and runs this on it. Changes, all of them:
 - name, app id, icons, TV banner, splash (branding/out, made by branding/make.py)
 - Pyrus and its helpers inside the app, Pyrus as the default skin (newest release of PYRUS)
 - PYRUS as a trusted repository: add-ons that ship in the app only take updates from trusted ones
Every edit must match exactly once, so a new Kodi version that moved something stops the build here.
"""
import io, os, re, shutil, sys, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PYRUS = "https://raw.githubusercontent.com/avanta-adelangel/pyrus/main"
ADDONS = ["skin.applify", "plugin.video.alpaca", "screensaver.alpaca", "repository.alpaca"]
VERSION = {"APP_NAME": "AlpacaTV", "APP_PACKAGE": "com.delsaeng.alpacatv"}


def edit(path, old, new):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if text.count(old) != 1:
        sys.exit("%s: expected once, found %d times: %r" % (path, text.count(old), old))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new))


def fetch(path):
    with urllib.request.urlopen("%s/%s" % (PYRUS, path), timeout=60) as resp:
        return resp.read()


def main():
    kodi, build = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 0
    at = lambda *p: os.path.join(kodi, *p)

    with open(at("version.txt"), encoding="utf-8") as fh:
        ver = dict(line.rstrip("\n").partition(" ")[::2] for line in fh)
    for key, value in VERSION.items():
        edit(at("version.txt"), "%s %s\n" % (key, ver[key]), "%s %s\n" % (key, value))
    # Android only installs over a lower version code: major.minor.<build>, three digits at most
    major, minor, _ = ver["VERSION_CODE"].split(".")
    if build > 999:
        sys.exit("build number %d does not fit in VERSION_CODE" % build)
    edit(at("version.txt"), "VERSION_CODE %s\n" % ver["VERSION_CODE"], "VERSION_CODE %s.%s.%d\n" % (major, minor, build))
    edit(at("version.txt"), "ADDON_REPOS %s\n" % ver["ADDON_REPOS"],
         "ADDON_REPOS %s,repository.alpaca|%s\n" % (ver["ADDON_REPOS"], PYRUS))

    shutil.copytree(os.path.join(HERE, "branding", "out"), kodi, dirs_exist_ok=True)

    versions = dict(re.findall(r'<addon\b[^>]*?\bid="([^"]+)"[^>]*?\bversion="([^"]+)"', fetch("addons.xml").decode()))
    bundled = at("tools", "android", "packaging", "alpaca-addons")
    shutil.rmtree(bundled, ignore_errors=True)
    for addon in ADDONS:
        with zipfile.ZipFile(io.BytesIO(fetch("%s/%s-%s.zip" % (addon, addon, versions[addon])))) as z:
            z.extractall(bundled)
        print("bundled %s %s" % (addon, versions[addon]))
    edit(at("system", "addon-manifest.xml"), "  <addon>skin.estuary</addon>\n",
         "  <addon>skin.estuary</addon>\n" + "".join("  <addon>%s</addon>\n" % a for a in ADDONS))
    edit(at("system", "settings", "settings.xml"), "<default>skin.estuary</default>", "<default>skin.applify</default>")
    # after Kodi's own copy step, which throws away skin pictures that are not packed in an .xbt
    edit(at("tools", "android", "packaging", "Makefile.in"), "\tcp -rfp assets/* ./xbmc/assets\n",
         "\tcp -rfp assets/* ./xbmc/assets\n\tcp -rfp $(CMAKE_SOURCE_DIR)/tools/android/packaging/alpaca-addons/* ./xbmc/assets/addons/\n")


if __name__ == "__main__":
    main()
