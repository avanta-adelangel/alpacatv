#!/usr/bin/env python3
"""Turn a Kodi source tree into AlpacaTV.   apply.py KODI_DIR [BUILD_NUMBER]

Kodi itself is not in this repo: the build fetches KODI_TAG and runs this on it. Changes, all of them:
 - name, app id, icons, TV banner, splash (branding/out, made by branding/make.py)
 - Pyrus and its helpers inside the app, Pyrus as the default skin (newest release of PYRUS)
 - the Jellyfin add-on (newest release) and the Python modules it needs
 - two fixes in that add-on, see fix_jellyfin(): playing a video during the first load could freeze the app
 - PYRUS and Jellyfin's as trusted repositories: add-ons that ship in the app only take updates from trusted ones
 - SEED: at start the app copies these add-ons to where installed ones live
 - the Jellyfin add-on is off in a new installation: Pyrus asks for the invite code and sign-in, then turns it on
 - private access to Jellyfin: the program in relay/ (built into relay/out by the workflow) and AlpacaAccess.java, which runs it
Every edit must match exactly once, so a new Kodi version that moved something stops the build here.
"""
import gzip, io, os, re, shutil, sys, urllib.request, zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
JELLYFIN_ROOT = "https://repo.jellyfin.org/releases/client/kodi"  # sends only apps named "Kodi" on to /py3, others get a 404
JELLYFIN = JELLYFIN_ROOT + "/py3"
JELLYFIN_REPO = "https://repo.jellyfin.org/files/client/kodi/repository.jellyfin.kodi.zip"
OFFICIAL = "https://mirrors.kodi.tv/addons/omega"
PYRUS = "https://raw.githubusercontent.com/avanta-adelangel/pyrus/main"
ADDONS = [(PYRUS, "skin.applify"), (PYRUS, "plugin.video.alpaca"), (PYRUS, "screensaver.alpaca"), (PYRUS, "repository.alpaca"),
          (JELLYFIN, "plugin.video.jellyfin")]  # what they need comes from OFFICIAL, Jellyfin's repository add-on from JELLYFIN_REPO
VERSION = {"APP_NAME": "AlpacaTV", "APP_PACKAGE": "com.delsaeng.alpacatv"}


def edit(path, old, new):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if text.count(old) != 1:
        sys.exit("%s: expected once, found %d times: %r" % (path, text.count(old), old))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new))


SEED = """/* AlpacaTV: Pyrus and the Jellyfin add-on look for files under special://home/addons, where installed (and
 * updated) add-ons live, not in the app's own special://xbmc/addons. So the ones that ship in the app are copied
 * there, again whenever the app brings a newer version. addon.xml goes last: a copy cut short has none, so it
 * is not taken for an add-on and is made again at the next start. */
static bool CopyAddonFolder(const std::string& from, const std::string& to)
{
  CFileItemList items;
  if (!XFILE::CDirectory::GetDirectory(from, items, "", XFILE::DIR_FLAG_NO_FILE_DIRS) ||
      !XFILE::CDirectory::Create(to))
    return false;
  for (const auto& item : items)
  {
    std::string source = item->GetPath();
    URIUtils::RemoveSlashAtEnd(source);
    const std::string name = URIUtils::GetFileName(source);
    if (item->m_bIsFolder)
    {
      if (!CopyAddonFolder(source + "/", to + name + "/"))
        return false;
    }
    else if (name != "addon.xml" && !XFILE::CFile::Copy(source, to + name))
      return false;
  }
  return true;
}

static void SeedBundledAddons()
{
  XFILE::CDirectory::Create("special://home/addons/");
  for (const char* id : {@IDS@})
  {
    const std::string from = std::string("special://xbmc/addons/") + id + "/";
    const std::string to = std::string("special://home/addons/") + id + "/";
    const AddonInfoPtr bundled = CAddonInfoBuilder::Generate(from);
    if (!bundled)
      continue;
    if (CFileUtils::Exists(to + "addon.xml", false))
    {
      const AddonInfoPtr installed = CAddonInfoBuilder::Generate(to);
      if (installed && installed->Version() >= bundled->Version())
        continue;
    }
    if (XFILE::CDirectory::Exists(to, false))
      XFILE::CDirectory::RemoveRecursive(to);
    const bool ok = CopyAddonFolder(from, to) && XFILE::CFile::Copy(from + "addon.xml", to + "addon.xml");
    CLog::Log(ok ? LOGINFO : LOGERROR, "AlpacaTV: {} {} {}", ok ? "installed" : "could not install", id,
              bundled->Version().asString());
  }
}

"""


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as resp:
        return resp.read()


def index(repo):
    data = fetch(repo + "/addons.xml.gz") if repo == OFFICIAL else fetch(repo + "/addons.xml")
    root = ET.fromstring(gzip.decompress(data) if repo == OFFICIAL else data)
    newest = {}
    for a in root.iter("addon"):  # Jellyfin's lists every old version too
        have = newest.get(a.get("id"))
        if have is None or numbers(a) > numbers(have):
            newest[a.get("id")] = a
    return newest


def numbers(addon):
    return [int(n) for n in re.findall(r"\d+", re.split(r"[+~]", addon.get("version"))[0])]


def collect(kodi):
    """[(repository, id, version)]: ADDONS and everything they require that Kodi does not have itself."""
    with open(os.path.join(kodi, "system", "addon-manifest.xml"), encoding="utf-8") as fh:
        have = set(re.findall(r"<addon[^>]*>([^<]+)</addon>", fh.read()))
    indexes = {repo: index(repo) for repo in (PYRUS, JELLYFIN, OFFICIAL)}
    todo, done = list(ADDONS), {}
    while todo:
        repo, addon = todo.pop(0)
        if addon in done:
            continue
        info = indexes[repo].get(addon)
        if info is None:
            sys.exit("%s is not in %s" % (addon, repo))
        done[addon] = (repo, addon, info.get("version"))
        for need in info.findall("requires/import"):
            name = need.get("addon")
            if need.get("optional") != "true" and name not in have and name not in [a for _, a in ADDONS]:
                todo.append((OFFICIAL, name))
    return list(done.values())


def fix_jellyfin(addon):
    """Faults that show when a video plays while the library is still loading."""
    # between two items the add-on handled Kodi's events with the video library locked: a "stop" among them waits for Kodi's
    # main thread, which waits for the video library
    edit(os.path.join(addon, "jellyfin_kodi", "helper", "wrapper.py"),
         "if xbmc.Monitor().waitForAbort(0.00001):", "if xbmc.Monitor().abortRequested():")
    # a load that is cut short left its progress on the screen
    edit(os.path.join(addon, "jellyfin_kodi", "helper", "wrapper.py"), """            result = func(self, dialog=dialog, *args, **kwargs)
            dialog.close()

            return result
""", """            try:
                return func(self, dialog=dialog, *args, **kwargs)
            finally:
                dialog.close()
""")
    # a load that is cut short never ended: its download threads kept waiting for their turn
    downloader = os.path.join(addon, "jellyfin_kodi", "downloader.py")
    edit(downloader, """                thread_buffer.acquire()
                return _get(url, params, server_id=server_id)
""", """                thread_buffer.acquire()
                if stopped.is_set():
                    return None
                return _get(url, params, server_id=server_id)
""")
    with open(downloader, encoding="utf-8") as fh:
        text = fh.read()
    start = text.index("            # process complete jobs\n")
    end = text.index("                thread_buffer.release()\n", start) + len("                thread_buffer.release()\n")
    loop = "".join("    " + line if line.strip() else line for line in text[start:end].splitlines(True))
    edit(downloader, text[start:end], "            try:\n" + loop + """            finally:
                stopped.set()
                for _ in query_params:
                    thread_buffer.release()
""")
    edit(downloader, "            thread_buffer = threading.Semaphore(dthreads)\n",
         "            thread_buffer = threading.Semaphore(dthreads)\n            stopped = threading.Event()\n")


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
         "ADDON_REPOS %s,repository.alpaca|%s,repository.jellyfin.kodi|%s\n" % (ver["ADDON_REPOS"], PYRUS, JELLYFIN))

    shutil.copytree(os.path.join(HERE, "branding", "out"), kodi, dirs_exist_ok=True)

    addons = collect(kodi)
    bundled = at("tools", "android", "packaging", "alpaca-addons")
    shutil.rmtree(bundled, ignore_errors=True)
    for repo, addon, version in addons:
        with zipfile.ZipFile(io.BytesIO(fetch("%s/%s/%s-%s.zip" % (repo, addon, addon, version)))) as z:
            z.extractall(bundled)
        if not os.path.exists(os.path.join(bundled, addon, "addon.xml")):
            sys.exit("%s: no addon.xml in its zip" % addon)
        print("bundled %s %s" % (addon, version))
    fix_jellyfin(os.path.join(bundled, "plugin.video.jellyfin"))
    with zipfile.ZipFile(io.BytesIO(fetch(JELLYFIN_REPO))) as z:
        z.extractall(bundled)
    repo_xml = os.path.join(bundled, "repository.jellyfin.kodi", "addon.xml")
    edit(repo_xml, ">%s/addons.xml<" % JELLYFIN_ROOT, ">%s/addons.xml<" % JELLYFIN)
    edit(repo_xml, ">%s/addons.xml.md5<" % JELLYFIN_ROOT, ">%s/addons.xml.md5<" % JELLYFIN)
    edit(repo_xml, ">%s</datadir>" % JELLYFIN_ROOT, ">%s</datadir>" % JELLYFIN)
    ids = [addon for _, addon, _ in addons] + ["repository.jellyfin.kodi"]
    edit(at("system", "addon-manifest.xml"), "  <addon>skin.estuary</addon>\n",
         "  <addon>skin.estuary</addon>\n" + "".join("  <addon%s>%s</addon>\n" % (' optional="true"' if a == "plugin.video.jellyfin" else "", a) for a in ids))
    # Kodi turns every built-in add-on on when it first sees it, and at every start unless it is optional
    edit(at("xbmc", "addons", "AddonDatabase.cpp"), "        enable = 1;\n", '        enable = id != "plugin.video.jellyfin";\n')
    edit(at("system", "settings", "settings.xml"), "<default>skin.estuary</default>", "<default>skin.applify</default>")
    # after Kodi's own copy step, which throws away skin pictures that are not packed in an .xbt
    edit(at("tools", "android", "packaging", "Makefile.in"), "\tcp -rfp assets/* ./xbmc/assets\n",
         "\tcp -rfp assets/* ./xbmc/assets\n\tcp -rfp $(CMAKE_SOURCE_DIR)/tools/android/packaging/alpaca-addons/* ./xbmc/assets/addons/\n")

    manager = at("xbmc", "addons", "AddonManager.cpp")
    edit(manager, "bool CAddonMgr::Init()\n{\n", SEED.replace("@IDS@", ", ".join('"%s"' % a for a in ids)) + "bool CAddonMgr::Init()\n{\n")
    edit(manager, "  FindAddons();\n\n  //Ensure required", "  SeedBundledAddons();\n  FindAddons();\n\n  //Ensure required")
    # Kodi's Android build names every Java file it takes, and fills in @APP_PACKAGE@
    shutil.copy(os.path.join(HERE, "relay", "android", "AlpacaAccess.java.in"), at("tools", "android", "packaging", "xbmc", "src"))
    edit(at("cmake", "scripts", "android", "Install.cmake"), "                  src/Main.java\n",
         "                  src/Main.java\n                  src/AlpacaAccess.java\n")
    edit(at("tools", "android", "packaging", "xbmc", "src", "Main.java.in"), "    super.onCreate(savedInstanceState);\n",
         "    super.onCreate(savedInstanceState);\n    AlpacaAccess.start(this);\n")
    # Android only lets an app run programs that were installed with it: as lib*.so, unpacked at install
    edit(at("tools", "android", "packaging", "Makefile.in"), "\t$(STRIP) --strip-unneeded xbmc/lib/$(CPU)/*.so\n",
         "\t$(STRIP) --strip-unneeded xbmc/lib/$(CPU)/*.so\n\tcp -fp %s/relay/out/$(CPU)/libalpacaaccess.so xbmc/lib/$(CPU)/\n" % HERE)
    edit(at("tools", "android", "packaging", "xbmc", "AndroidManifest.xml.in"), "        android:hasCode=\"true\"\n",
         "        android:hasCode=\"true\"\n        android:extractNativeLibs=\"true\"\n")

    edit(manager, '#include "filesystem/Directory.h"\n', '#include "filesystem/Directory.h"\n#include "filesystem/File.h"\n')


if __name__ == "__main__":
    main()
