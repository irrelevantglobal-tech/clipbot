"""Owner's laptop: save a Bluesky APP password (copied to the clipboard) as Actions secrets.

    py -m clipbot.bluesky_login <handle>     (or double-click "Set Bluesky password from clipboard.cmd" on the Desktop)

Checked with Bluesky first, then handed to `gh secret set` on stdin. Never printed or written to disk. Only the
app-password shape is accepted, so the account's real password can never end up here by mistake.
"""
import re
import subprocess
import sys

from . import bluesky
from .x_login import REPO, clipboard


def main(argv):
    handle, pw = argv[0], clipboard()
    if not re.fullmatch(r"[a-z0-9]{4}(-[a-z0-9]{4}){3}", pw):
        print("RED: the clipboard does not hold an app password (it looks like xxxx-xxxx-xxxx-xxxx).\n"
              "In Bluesky: Settings > Privacy and security > App passwords > Add, copy it, then run this again.")
        return 1
    try:
        bluesky.login(handle, pw)
        warn = ""
    except bluesky.LoginNeeded as e:
        if "email" not in str(e):
            print(f"RED: {e}")
            return 1
        warn = "\nONE MORE THING: verify the email in Bluesky (Settings > Account). Clips cannot post until you do."
    except Exception as e:   # noqa: BLE001
        print(f"RED: could not check it with Bluesky ({str(e)[:160]})")
        return 1
    for name, val in (("BSKY_HANDLE", handle), ("BSKY_APP_PASSWORD", pw)):
        r = subprocess.run(["gh", "secret", "set", name, "-R", REPO], input=val, text=True, capture_output=True)
        if r.returncode:
            print(f"RED: it works, but GitHub would not save it ({(r.stderr or '').strip()[:200]}). Is `gh` logged in?")
            return 1
    print("GREEN: Bluesky is connected. Clips will post there too." + warn)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
