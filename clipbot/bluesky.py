"""Post approved Shorts to Bluesky once their YouTube slot has passed.

    python -m clipbot.bluesky           (BSKY_DRY=1: log in and build the post, upload and post nothing)

Owner 2027-01-01: "set bluesky up into the pipeline for clips like where we post clips on youtube, tiktok, reels and x".
Bluesky's API is free, so there is no middleman. One Discord approval covers every lane.

Work list: the worker's /clipbot/bsqueue (every Short publish.py or Studio scheduled on YouTube).
Login: BSKY_HANDLE + BSKY_APP_PASSWORD (Actions secrets, written by bluesky_login.py on the owner's laptop). An app
password can post but cannot change the account's login. The account's email must be verified or video is refused.
Idempotent twice over: our own recent posts are read first (unreadable = nothing posted), and the record key is a
fixed function of the clip, so a second create for the same clip is refused by Bluesky itself.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta

from . import common, instagram, legacy, publish, realname, x

PDS = "https://bsky.social"              # entryway; the account's own host comes back with the session
VIDEO = "https://video.bsky.app"
POST = "app.bsky.feed.post"
MAX_PER_RUN = 1
STALE = timedelta(days=3)
LIMIT = 300                              # graphemes; len() never undercounts them
MAX_BYTES = 95 * 1024 * 1024             # Bluesky takes 100 MB
B32 = "234567abcdefghijklmnopqrstuvwxyz"


class LoginNeeded(Exception):
    pass


def xrpc(host, method, token=None, params=None, body=None, **kw):
    url = f"{host}/xrpc/{method}" + ("?" + urllib.parse.urlencode(params) if params else "")
    return common.http(url, body, headers={"Authorization": "Bearer " + token} if token else None, **kw)


def login(handle, password):
    try:
        s = xrpc(PDS, "com.atproto.server.createSession", body={"identifier": handle, "password": password}, retries=2)
    except RuntimeError as e:
        if "-> 401" in str(e) or "-> 400" in str(e):
            raise LoginNeeded("Bluesky refused the app password")
        raise
    if s.get("emailConfirmed") is False:
        raise LoginNeeded("the Bluesky email is not verified yet, and Bluesky refuses video until it is")
    svc = [v["serviceEndpoint"] for v in (s.get("didDoc") or {}).get("service", []) if v.get("id", "").endswith("#atproto_pds")]
    return {"did": s["did"], "token": s["accessJwt"], "host": (svc[0] if svc else PDS).rstrip("/")}


def recent_posts(s, n=100):
    r = xrpc(s["host"], "com.atproto.repo.listRecords", s["token"], {"repo": s["did"], "collection": POST, "limit": n})
    return [{"uri": p["uri"], "text": p["value"].get("text", ""), "at": p["value"].get("createdAt")} for p in r["records"]]


def text_for(it):
    """The X copy (hook + Kick link), plus up to 3 tags: Bluesky's gaming feeds are built on tags."""
    live = common.live_url()
    if live and it.get("x_text"):         # some captions carry the bare address already; x_text() adds the proper link line
        it = {**it, "x_text": re.sub(r"\s*(?:https?://)?" + re.escape(live) + r"/?(?=\s|$)", "", it["x_text"], flags=re.I)}
    base = x.x_text(it)
    have = {t.lower() for t in re.findall(r"#\w+", base)}
    tags = [t for t in x.tags_for(it) if t.lower() not in have] if not have else []
    while tags and len(base) + 2 + len(" ".join(tags)) > LIMIT:
        tags.pop(0)
    return (base + ("\n\n" + " ".join(tags) if tags else ""))[:LIMIT].strip()


def facets(text):
    """Bluesky links nothing by itself: every link and tag is marked by its UTF-8 byte range."""
    out = []
    at = lambda i: len(text[:i].encode("utf-8"))
    for m in re.finditer(r"https?://[^\s]+", text):
        out.append({"index": {"byteStart": at(m.start()), "byteEnd": at(m.end())},
                    "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m[0]}]})
    for m in re.finditer(r"(?<!\S)#(\w+)", text):
        out.append({"index": {"byteStart": at(m.start()), "byteEnd": at(m.end())},
                    "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": m[1]}]})
    return out


def rkey(it):
    """A valid record key (TID) that is always the same for the same clip and slot."""
    h = int(hashlib.sha256(it["id"].encode()).hexdigest(), 16)
    sec = int(datetime.fromisoformat(it["at"].replace("Z", "+00:00")).timestamp())
    n = ((sec * 1_000_000 + h % 1_000_000) << 10) | (h >> 32) % 1024
    return "".join(B32[(n >> (5 * i)) & 31] for i in range(12, -1, -1))


def size_of(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout.strip().split(",")
        return {"width": int(r[0]), "height": int(r[1])}
    except Exception:   # noqa: BLE001 - only the player's shape before it loads
        return {"width": 1080, "height": 1920}


def service_token(s, aud, lxm):
    return xrpc(s["host"], "com.atproto.server.getServiceAuth", s["token"],
                {"aud": aud, "lxm": lxm, "exp": int(time.time()) + 1500})["token"]


def upload_limits(s):
    return xrpc(VIDEO, "app.bsky.video.getUploadLimits", service_token(s, "did:web:video.bsky.app", "app.bsky.video.getUploadLimits"))


def upload(s, path, name, tries=90, wait=5):
    lim = upload_limits(s)
    if not lim.get("canUpload"):
        raise RuntimeError(f"Bluesky will not take a video now: {lim.get('message') or lim.get('error') or 'no reason given'}"[:250])
    tok = service_token(s, "did:web:" + urllib.parse.urlparse(s["host"]).netloc, "com.atproto.repo.uploadBlob")
    with open(path, "rb") as f:
        data = f.read()
    try:
        r = common.http(f"{VIDEO}/xrpc/app.bsky.video.uploadVideo?" + urllib.parse.urlencode({"did": s["did"], "name": name}), data,
                        timeout=300, headers={"Authorization": "Bearer " + tok, "Content-Type": "video/mp4"})
    except RuntimeError as e:            # the same file again: Bluesky names the job it already has
        m = re.search(r'"jobId"\s*:\s*"([^"]+)"', str(e)) if "-> 409" in str(e) else None
        if not m:
            raise
        r = {"jobId": m[1]}
    job = r.get("jobStatus") or r
    for _ in range(tries):
        if job.get("blob"):
            return job["blob"]
        if job.get("state") == "JOB_STATE_FAILED":
            raise RuntimeError(f"Bluesky could not process the video: {job.get('message') or job.get('error') or '?'}"[:250])
        time.sleep(wait)
        job = xrpc(VIDEO, "app.bsky.video.getJobStatus", params={"jobId": job["jobId"]})["jobStatus"]
    raise RuntimeError("Bluesky is still processing the video; nothing was posted, the next run tries again")


def build(it, text, blob, shape):
    return {"$type": POST, "text": text, "facets": facets(text), "langs": ["en"],
            "createdAt": datetime.now(common.UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "embed": {"$type": "app.bsky.embed.video", "video": blob, "aspectRatio": shape,
                      "alt": publish.mask(legacy.fix(it.get("title") or "")).strip()[:300]}}


def link_of(handle, uri):
    return f"https://bsky.app/profile/{handle}/post/{uri.rsplit('/', 1)[-1]}"


def tell_done(body):
    for n in range(3):
        try:
            common.worker("/clipbot/bsdone", body)
            return True
        except Exception as e:   # noqa: BLE001
            print(f"{body['id']}: bsdone try {n + 1} failed: {str(e)[:200]}")
            time.sleep(5)
    return False


def main():
    dry = os.environ.get("BSKY_DRY") == "1"
    handle, password = os.environ.get("BSKY_HANDLE", ""), os.environ.get("BSKY_APP_PASSWORD", "")
    items = common.worker("/clipbot/bsqueue").get("items", [])
    now = datetime.now(common.UTC)
    at = lambda it: datetime.fromisoformat(it["at"].replace("Z", "+00:00"))
    due = sorted((it for it in items if at(it) <= now), key=at)
    print(f"{len(items)} waiting for Bluesky, {len(due)} past their slot")
    held = [it["id"] for it in due if not common.copy_ok(it)]
    if held:
        print(f"{len(held)} not posted: no new-standard copy yet ({', '.join(held)[:200]})")
    due = [it for it in due if common.copy_ok(it)]
    if not (handle and password):
        print("no Bluesky login saved yet (owner: copy an app password, then double-click 'Set Bluesky password from clipboard')")
        return
    if dry:                              # a dry run always proves the login and the video permission, even with nothing due
        s = login(handle, password)
        lim = upload_limits(s)
        print(f"login OK, {len(recent_posts(s))} posts on the account, video upload allowed: {bool(lim.get('canUpload'))}"
              + (f" ({lim.get('message') or lim.get('error')})" if not lim.get("canUpload") else ""))
    if not due or not common.pace_ok("bs"):
        return
    try:
        s = login(handle, password)
        posts = recent_posts(s)
    except (LoginNeeded, RuntimeError) as e:
        fix = " Copy a new app password in Bluesky, then double-click 'Set Bluesky password from clipboard'." if "password" in str(e) else ""
        common.worker("/clipbot/failed", {"id": "Bluesky", "error": f"{str(e)[:220]}. Nothing was posted to Bluesky.{fix}"})
        raise SystemExit(1)
    work = os.path.abspath("work")
    os.makedirs(work, exist_ok=True)
    posted = failed = 0
    dead = []
    for it in due:
        if posted >= MAX_PER_RUN:
            break
        try:
            if now - at(it) > STALE:
                print(f"{it['id']}: slot {it['at']} is over {STALE.days} days old, skipped")
                if not dry:
                    tell_done({"id": it["id"], "dup": True})
                continue
            text, key = text_for(it), rkey(it)
            legacy.check(text, where=it["id"])
            same = next((p for p in posts if p["uri"].endswith("/" + key)), None) or x.already(posts, text)
            if same:
                print(f"{it['id']}: already on Bluesky {link_of(handle, same['uri'])}")
                if not dry:
                    tell_done({"id": it["id"], "url": link_of(handle, same["uri"]), "dup": True})
                continue
            path = publish.video_file(it, work)
            if os.path.getsize(path) > MAX_BYTES:
                path = instagram.small_enough(path, work)
            if not realname.gate(path, it["id"], "bs"):
                continue
            if dry:
                print(f"{it['id']}: DRY, not posted. {os.path.getsize(path) >> 20} MB, text={json.dumps(text, ensure_ascii=False)}")
                continue
            rec = build(it, text, upload(s, path, key + ".mp4"), size_of(path))
            r = xrpc(s["host"], "com.atproto.repo.createRecord", s["token"], retries=0,
                     body={"repo": s["did"], "collection": POST, "rkey": key, "record": rec})
            posted += 1
            posts.insert(0, {"uri": r["uri"], "text": text})
            link = link_of(handle, r["uri"])
            print(f"{it['id']}: Bluesky post {link}")
            if not tell_done({"id": it["id"], "post_id": r["uri"], "url": link}):
                raise RuntimeError("posted to Bluesky but the worker was not told; the fixed record key stops a repost next run")
        except publish.SourceGone as e:
            print(f"{it['id']}: DEAD, its video no longer exists ({str(e)[:160]}); dropped from the Bluesky queue")
            dead.append(it["id"])
            if not dry:
                tell_done({"id": it["id"], "dup": True})
        except Exception as e:   # noqa: BLE001
            failed += 1
            print(f"{it['id']}: FAILED {str(e)[:300]}")
            try:
                common.worker("/clipbot/failed", {"id": f"Bluesky {it['id']}", "error": str(e)[:300]})
            except Exception:   # noqa: BLE001
                pass
            break                        # one alert a run, not one per queued clip
    if dead and not dry:
        try:
            common.worker("/clipbot/failed", {"id": "Bluesky", "error": f"{len(dead)} old Short(s) dropped from the Bluesky queue: their "
                                              f"video files expired on GitHub ({', '.join(dead)[:200]}). Nothing to do."})
        except Exception:   # noqa: BLE001
            pass
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main())
