"""Which uploads get our first comment (no network). py tests/test_yt_comments.py"""
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import _ident  # noqa: E402,F401
from clipbot import common, yt_comments as y  # noqa: E402


def v(title, dur="PT20S", tags=(), desc=""):
    return {"snippet": {"title": f"{title} | {common.BRAND}", "tags": list(tags), "description": desc}, "contentDetails": {"duration": dur}}


TAG = "cb0123456789ab"
assert y.short_key(v("Dark Alley | GTA 6", tags=["GTA6", TAG])) == (TAG, "Dark Alley")
assert y.short_key(v("Old One", desc="hi\nclipbot:abc-1\n")) == ("abc-1", "Old One")
assert y.short_key(v("Episode | GTA 6 Part 1", dur="PT25M3S", tags=[TAG])) is None
assert y.short_key(v("Hand upload", tags=["cbradio"])) is None
assert y.seconds("PT1M5S") == 65 and y.seconds("P1DT1S") == 86401 and y.seconds("") == 0
print("ok")
