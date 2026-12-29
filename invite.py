#!/usr/bin/env python3
"""Invite someone to AlpacaTV.   invite.py NAME [--user JELLYFIN_NAME]     invite.py --list     invite.py --cancel NAME

First, in Tailscale (AlpacaTV's network): Settings > Keys > Generate auth key, tag "tag:alpacatv", Reusable off, Ephemeral off,
expiry 7 days. Copy it, then run this: it takes the key from the clipboard and prints a code for that person's TV.

The key is encrypted with the code and put on the "invites" branch of this public repo; nothing at home is open for it. Who
finds the file needs the code (10 random characters, about 50 bits, each guess costs 300,000 rounds); the key in it works
once and at most 7 days, and only opens the way to Jellyfin's sign-in page. plugin.video.alpaca/access.py in Pyrus reads it.
Codes are not kept. ~/.config/alpacatv/invites.json has the names and files, so that old ones can be taken down.
"""
import argparse, base64, hashlib, hmac, json, os, re, secrets, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
BOOK = os.path.expanduser("~/.config/alpacatv/invites.json")
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # as in access.py
DAYS = 7


def lock(code, invite):
    """-> (file name, content). One code, one invite: the key stream must never be used twice."""
    master = hashlib.pbkdf2_hmac("sha256", code.encode(), b"alpacatv invite 1", 300000)

    def stream(purpose, n):
        return b"".join(hmac.new(master, b"%s %d" % (purpose, i), "sha256").digest() for i in range(n // 32 + 1))[:n]
    plain = json.dumps(invite).encode().ljust(256)
    assert len(plain) == 256
    cipher = bytes(a ^ b for a, b in zip(plain, stream(b"cipher", 256)))
    mac = hmac.new(stream(b"mac", 32), cipher, "sha256").digest()
    return stream(b"name", 10).hex(), base64.b64encode(cipher + mac).decode()


def git(*args, data=None):
    env = dict(os.environ, GIT_SSH_COMMAND="ssh -o BatchMode=yes", **{"GIT_%s_%s" % (who, what): value for who in ("AUTHOR", "COMMITTER")
               for what, value in (("NAME", "alpaca"), ("EMAIL", "alpaca@pyrus.invalid"))})
    return subprocess.run(["git", "-C", HERE, *args], input=data, capture_output=True, text=True, check=True, env=env).stdout.strip()


def publish(book):
    """The branch is one commit without history: exactly the invites still open."""
    tree = "".join("100644 blob %s\t%s\n" % (git("hash-object", "-w", "--stdin", data=i["content"]), i["file"])
                   for i in sorted(book, key=lambda i: i["file"]))
    git("push", "-q", "--force", "origin", "%s:refs/heads/invites" % git("commit-tree", git("mktree", data=tree), "-m", "open invites"))
    with os.fdopen(os.open(BOOK + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        json.dump(book, fh, indent=1)
    os.replace(BOOK + ".new", BOOK)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="?")
    ap.add_argument("--user", help="their Jellyfin name, filled in on the TV (default: NAME)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--cancel", metavar="NAME")
    args = ap.parse_args()
    book = json.load(open(BOOK)) if os.path.exists(BOOK) else []
    open_ = [i for i in book if time.time() - i["made"] < DAYS * 86400]
    if args.list:
        for i in open_:
            print(i["name"], time.strftime("made %Y-%m-%d %H:%M", time.localtime(i["made"])))
        return
    if args.cancel:
        left = [i for i in open_ if i["name"] != args.cancel]
        publish(left)
        print("%d taken down. If the code was already used: remove the TV in Tailscale." % (len(open_) - len(left)))
        return
    if not args.name:
        ap.error("who is it for?")
    key = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"tskey-auth-[A-Za-z0-9]+-[A-Za-z0-9]+", key):
        sys.exit("The clipboard doesn't hold a Tailscale key (tskey-auth-...).")
    mark = hashlib.sha256(key.encode()).hexdigest()[:16]
    if any(i.get("mark") == mark for i in book):
        sys.exit("This key is already in another invite. Make a new one.")
    code = "".join(secrets.choice(ALPHABET) for _ in range(10))
    file, content = lock(code, {"key": key, "user": args.user or args.name})
    publish(open_ + [{"name": args.name, "made": int(time.time()), "file": file, "content": content, "mark": mark}])
    subprocess.run(["pbcopy"], input="", text=True)
    print("Code for %s: %s-%s   (works once, for %d days at most; not shown again)" % (args.name, code[:5], code[5:], DAYS))


if __name__ == "__main__":
    main()
