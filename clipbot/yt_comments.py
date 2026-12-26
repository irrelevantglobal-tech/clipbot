"""Our own first comment on every ClipBot Short once it is public on YouTube.

    python -m clipbot.yt_comments        (YTC_DRY=1: everything except posting)

Owner 2026-10-31: "make it so on the automatic shorts ... it makes its own pinned comment on each auto upload,
something to do with the video and then come check out the streams + the link". A comment can only go on a
PUBLIC video (scheduled Shorts refuse it), so this runs just after every slot (instagram.yml). The YouTube API
has no pin, so the comment is posted unpinned.

Login: its own refresh token (YT_COMMENT_REFRESH_TOKEN, youtube.force-ssl, minted by yt_comment_login.py on
the owner's laptop) on the same OAuth client as the uploads; the upload token is left alone.
Idempotent: YouTube's own comment list is checked for a comment by the channel before posting.
Stdlib only, so the workflow runs it without installing anything.
"""
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta

from . import common, legacy

WINDOW = timedelta(hours=12)       # only Shorts that went public this recently (covers late cron runs)
LINK = f"https://{common.live_url()}" if common.live_url() else common.live_text()   # Leon: Kick (owner 18 Nov)
# Owner 2026-12-14: "all the gta 6 episodes [need] pinned comments with all my socials". The approved text lives in the
# YT_EP_COMMENT secret (this repo is public: no handles here), with {n} for the Part number so no two are identical.
# Episodes go public one a day for weeks, so they get a wider window; publishedAt moves to the go-live time.
EP_WINDOW = timedelta(hours=72)
EP_PLAYLIST_TITLE = "GTA 6 Full Playthrough"
EP_TITLE = re.compile(r"^GTA 6 Part (\d+)\b|\| GTA 6 (?:First Playthrough )?Ep (\d+)\b", re.I)   # old + 12-26 hook-first titles
_tok = {}


def token():
    if "t" not in _tok or _tok["exp"] < time.time() + 120:
        q = urllib.parse.urlencode({"client_id": common.env("YT_CLIENT_ID"), "client_secret": common.env("YT_CLIENT_SECRET"),
                                    "refresh_token": common.env("YT_COMMENT_REFRESH_TOKEN"), "grant_type": "refresh_token"}).encode()
        r = common.http("https://oauth2.googleapis.com/token", q)
        _tok["t"], _tok["exp"] = r["access_token"], time.time() + r.get("expires_in", 3600)
    return _tok["t"]


def api(path, body=None, **params):
    url = "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(params)
    h = {"Authorization": "Bearer " + token()}
    if body is None:
        return common.http(url, headers=h)
    return common.http(url, json.dumps(body).encode(), headers={**h, "Content-Type": "application/json"}, retries=1)


def clip_title(t):
    t = re.sub(r"\s*\|\s*" + re.escape(common.BRAND) + r"\s*$", "", legacy.fix(t or ""), flags=re.I)
    return re.sub(r"#\S+", "", t).strip()


def seconds(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (86400, 3600, 60, 1))) if m else 0


def short_key(v):
    """(clip id, title for the comment) of one of our Shorts, else None. ClipBot's uploads carry a clipbot:<id> line in the
    description; the laptop Studio's (since 20 Nov) carry only a hidden cb<12 hex> tag, so they never got a comment."""
    sn = v["snippet"]
    m = re.search(r"^clipbot:(\S+)$", sn.get("description", ""), re.M)
    if m:
        return m.group(1), clip_title(sn["title"])
    tag = next((t for t in sn.get("tags", []) if re.fullmatch(r"cb[0-9a-f]{12}", t)), None)
    if tag and 0 < seconds(v.get("contentDetails", {}).get("duration")) <= 180:   # Studio tags its episodes too
        return tag, clip_title(sn["title"]).split(" | ")[0].strip()               # "Hook | Game | Brand" -> "Hook"
    return None


def episode_key(v):
    """("ep<Part>", Part) for a long GTA 6 episode, else None. Shorts and full-stream uploads are not episodes."""
    m = EP_TITLE.search(v["snippet"].get("title", ""))
    if m and seconds(v.get("contentDetails", {}).get("duration")) > 180:
        n = m.group(1) or m.group(2)
        return "ep" + n, n
    return None


def episode_text(part):
    t = (os.environ.get("YT_EP_COMMENT") or "").replace("\r\n", "\n").strip()
    return t.replace("{n}", part) if "{n}" in t else ""


def playlist_ids(pl, pages):
    ids, tok = [], None
    for _ in range(pages):
        r = api("playlistItems", part="contentDetails", playlistId=pl, maxResults=50, **({"pageToken": tok} if tok else {}))
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        tok = r.get("nextPageToken")
        if not tok:
            break
    return ids


def details(ids):
    ids, out = list(dict.fromkeys(ids)), []
    for k in range(0, len(ids), 50):
        out += api("videos", part="snippet,status,contentDetails", id=",".join(ids[k:k + 50])).get("items", [])
    return out


def recent(pages=2):
    """Newest 100 uploads: a bulk upload of 30 scheduled Shorts pushed the one that just went public out of the newest 25."""
    return details(playlist_ids("UU" + common.CHANNEL_ID[2:], pages))


def episode_videos():
    """The episodes, from their own playlist: the uploads list silently leaves videos out (15 Dec: 23 of 89 scheduled
    Parts, the next one due included). Raises if the playlist is not there, so a rename is reported, not skipped."""
    tok = None
    for _ in range(10):
        r = api("playlists", part="snippet", mine="true", maxResults=50, **({"pageToken": tok} if tok else {}))
        for p in r.get("items", []):
            if p["snippet"]["title"].startswith(EP_PLAYLIST_TITLE):
                return details(playlist_ids(p["id"], 10))
        tok = r.get("nextPageToken")
        if not tok:
            break
    raise RuntimeError(f"no playlist called '{EP_PLAYLIST_TITLE}...': episode comments not checked")


def ours_already(vid):
    r = api("commentThreads", part="snippet", videoId=vid, maxResults=50, order="time")
    return any(c["snippet"]["topLevelComment"]["snippet"].get("authorChannelId", {}).get("value") == common.CHANNEL_ID
               for c in r.get("items", []))


def main():
    dry = os.environ.get("YTC_DRY") == "1"
    if not os.environ.get("YT_COMMENT_REFRESH_TOKEN"):
        print("no YouTube comment login saved yet (run py -m clipbot.yt_comment_login on the owner's laptop)")
        return
    me = api("channels", part="id", mine="true").get("items", [])
    if not me or me[0]["id"] != common.CHANNEL_ID:
        raise SystemExit(f"WRONG CHANNEL on the comment token ({me[0]['id'] if me else 'none'}), expected {common.CHANNEL_ID}. Nothing posted.")
    vids = recent()
    now = datetime.now(common.UTC)
    due = []
    for v in vids:
        k = short_key(v)
        live = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
        if k and v["status"].get("privacyStatus") == "public" and now - live <= WINDOW:
            due.append((v, *k, False))
    shorts = len(due)
    ep_on, eps, failed = bool(episode_text("1")), [], []
    if ep_on:
        try:
            eps = episode_videos()
        except Exception as e:      # the Shorts still get theirs
            print(f"episodes: FAILED {str(e)[:300]}")
            failed.append(f"episodes: {str(e)[:150]}")
    for v in eps:
        k = episode_key(v)
        live = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
        if k and v["status"].get("privacyStatus") == "public" and now - live <= EP_WINDOW:
            due.append((v, *k, True))
    print(f"{len(vids)} recent uploads, {shorts} of our Shorts public in the last {WINDOW.seconds // 3600} h, "
          + (f"{len(eps)} in the episode playlist, {len(due) - shorts} GTA 6 episodes public in the last {EP_WINDOW.days * 24} h" if ep_on else "episodes off (no YT_EP_COMMENT)"))
    for v, key, title, ep in due:
        vid = v["id"]
        try:
            if ours_already(vid):
                print(f"{vid}: already has our comment")
                continue
            text = episode_text(title) if ep else common.promo_comment(title, key, link=LINK)
            legacy.check(text, where=key)
            if dry:
                print(f"{vid}: DRY, not posted: {json.dumps(text, ensure_ascii=False)}")
                continue
            r = api("commentThreads", {"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": text}}}}, part="snippet")
            print(f"{vid}: comment {r.get('id')}")
        except Exception as e:
            print(f"{vid}: FAILED {str(e)[:300]}")
            failed.append(f"{vid}: {str(e)[:150]}")
    if failed:
        try:
            common.worker("/clipbot/failed", {"id": "YouTube comments", "error": "; ".join(failed)[:300]})
        except Exception:
            pass
        raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main())
