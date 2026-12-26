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
assert y.episode_key(v("GTA 6 Part 12 - A Bad Night", dur="PT1H5M")) == ("ep12", "12")
assert y.episode_key(v("GTA 6 Part 12 - Short cut", dur="PT50S")) is None
assert y.episode_key(v("A Bad Night | GTA 6 First Playthrough Ep 12 | GigglesGhost", dur="PT1H5M")) == ("ep12", "12")
assert y.episode_key(v("A Bad Night | GTA 6 Ep 7", dur="PT1H5M")) == ("ep7", "7")
assert y.episode_key(v("A Bad Night | GTA 6 First Playthrough Ep 12 | GigglesGhost", dur="PT40S")) is None
assert y.episode_key(v("Boarding a Moving Plane | GTA 6 | GigglesGhost", dur="PT1H5M")) is None
assert y.episode_key(v("[2026-11-18] GTA 6 LAUNCH MARATHON DAY 1", dur="PT5H")) is None
os.environ.pop("YT_EP_COMMENT", None); assert y.episode_text("3") == ""
os.environ["YT_EP_COMMENT"] = "no number"; assert y.episode_text("3") == ""
os.environ["YT_EP_COMMENT"] = "Thanks for Part {n}!\r\nline 2\n"; assert y.episode_text("3") == "Thanks for Part 3!\nline 2"
# episodes come from their playlist (the uploads list leaves some out); no playlist = an error, never a silent zero
real = y.api
y.api = lambda path, **q: {"playlists": {"items": [{"id": "P", "snippet": {"title": "GTA 6 Full Playthrough | X"}}]},
                           "playlistItems": {"items": [{"contentDetails": {"videoId": "a"}}]}, "videos": {"items": [{"id": q.get("id")}]}}[path]
assert y.episode_videos() == [{"id": "a"}]
y.api = lambda path, **q: {"items": []}
try:
    y.episode_videos()
    raise SystemExit("missing playlist was not reported")
except RuntimeError:
    pass
y.api = real
print("ok")
