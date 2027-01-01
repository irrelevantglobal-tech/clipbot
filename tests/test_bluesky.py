import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ident  # noqa: E402,F401
from clipbot import bluesky as b, common, x  # noqa: E402

IT = {"id": "vod:1:2", "n": 2, "vod": "1", "run_id": 1, "title": "A Clip", "at": "2027-01-01T16:00:00Z",
      "x_text": "not the porsche dude 😭 would you?", "tiktok_caption": "hook\n\n#gta6 #fyp #vicecity"}
S = {"did": "did:plc:a", "token": "t", "host": "https://pds.example"}


class Text(unittest.TestCase):
    def test_x_copy_plus_tags_within_limit(self):
        t = b.text_for(IT)
        self.assertTrue(t.startswith("not the porsche dude"))
        self.assertIn("#vicecity", t)
        self.assertNotIn("#fyp", t)
        self.assertEqual(t, b.text_for(IT))
        self.assertLessEqual(len(b.text_for({**IT, "x_text": "W" * 900})), b.LIMIT)

    def test_live_link_once(self):
        with mock.patch.object(common, "live_url", lambda: "kick.test/me"):
            t = b.text_for({**IT, "x_text": "Well that escalated quickly \U0001F480 kick.test/me #GTA6"})
        self.assertEqual(t.count("kick.test/me"), 1)
        self.assertTrue(t.startswith("Well that escalated quickly \U0001F480 #GTA6\n\nLive on "), t)
        self.assertEqual([f["features"][0].get("uri") for f in b.facets(t)][0], "https://kick.test/me")

    def test_tags_not_doubled(self):
        t = b.text_for({k: v for k, v in IT.items() if k != "x_text"})
        self.assertEqual(t.lower().count("#gta6"), 1)

    def test_facets_are_byte_ranges(self):
        t = b.text_for(IT)
        raw, fs = t.encode(), b.facets(t)
        self.assertTrue(any(f["features"][0]["$type"].endswith("#link") for f in fs) or "https://" not in t)
        for f in fs:
            got, feat = raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode(), f["features"][0]
            self.assertEqual(got, feat.get("uri") or "#" + feat["tag"])

    def test_rkey_is_a_fixed_valid_tid(self):
        k = b.rkey(IT)
        self.assertRegex(k, r"^[234567abcdefghij][2-7a-z]{12}$")
        self.assertEqual(k, b.rkey(dict(IT)))
        self.assertNotEqual(k, b.rkey({**IT, "id": "vod:1:3"}))


class Run(unittest.TestCase):
    def run_main(self, posts=(), env=None, pace=True, items=(IT,), now="2027-01-01T17:00:00+00:00", **over):
        calls = []

        def worker(path, payload=None, method=None):
            calls.append((path, payload))
            return {"items": list(items)} if path == "/clipbot/bsqueue" else {}

        def xrpc(host, method, token=None, params=None, body=None, **kw):
            calls.append((method, body))
            return {"uri": f"at://did:plc:a/{b.POST}/{(body or {}).get('rkey')}"}
        import datetime as dt

        class Now(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime.fromisoformat(now)
        p = {"login": mock.Mock(return_value=S), "recent_posts": mock.Mock(return_value=list(posts)), "xrpc": xrpc,
             "upload": mock.Mock(return_value={"ref": 1}), "upload_limits": mock.Mock(return_value={"canUpload": True}), "size_of": lambda q: {"width": 9, "height": 16}, "datetime": Now, **over}
        e = {"BSKY_HANDLE": "me.test", "BSKY_APP_PASSWORD": "x", "BSKY_DRY": "0", **(env or {})}
        code = 0
        with mock.patch.multiple(b, **p), mock.patch.object(common, "worker", worker), mock.patch.object(common, "copy_ok", lambda i: True), \
                mock.patch.object(common, "pace_ok", lambda lane: pace), mock.patch.object(b.publish, "video_file", lambda i, w: __file__), \
                mock.patch.object(b.realname, "gate", lambda *a: True), mock.patch.dict(os.environ, e), mock.patch.object(b.time, "sleep"):
            try:
                b.main()
            except SystemExit as ex:
                code = ex.code
        return code, calls

    def made(self, calls):
        return [c for c in calls if c[0] == "com.atproto.repo.createRecord"]

    def test_posts_one_and_reports_it(self):
        code, calls = self.run_main(items=(IT, {**IT, "id": "vod:1:3", "x_text": "another"}))
        self.assertEqual((code, len(self.made(calls))), (0, 1))
        rec = self.made(calls)[0][1]
        self.assertEqual(rec["rkey"], b.rkey(IT))
        self.assertEqual(rec["record"]["embed"]["$type"], "app.bsky.embed.video")
        done = [c[1] for c in calls if c[0] == "/clipbot/bsdone"]
        self.assertEqual(done[0]["url"], f"https://bsky.app/profile/me.test/post/{b.rkey(IT)}")

    def test_never_twice(self):
        for p in ({"uri": "at://a/b/" + b.rkey(IT), "text": "edited"}, {"uri": "at://a/b/zzz", "text": b.text_for(IT)}):
            code, calls = self.run_main(posts=[p])
            self.assertEqual(self.made(calls), [])
            self.assertTrue([c for c in calls if c[0] == "/clipbot/bsdone" and c[1]["dup"]])

    def test_dry_no_login_paced_future_and_stale_post_nothing(self):
        for kw in ({"env": {"BSKY_DRY": "1"}}, {"env": {"BSKY_APP_PASSWORD": ""}}, {"pace": False},
                   {"now": "2027-01-01T15:00:00+00:00"}, {"now": "2027-01-09T15:00:00+00:00"}):
            self.assertEqual(self.made(self.run_main(**kw)[1]), [], kw)

    def test_dry_checks_login_even_with_nothing_due(self):
        login = mock.Mock(return_value={"did": "did:plc:a", "token": "t", "host": "https://h.test"})
        self.run_main(env={"BSKY_DRY": "1"}, items=(), login=login)
        login.assert_called_once()
        login.reset_mock()
        self.run_main(items=(), login=login)
        login.assert_not_called()

    def test_unreadable_posts_and_bad_login_stop(self):
        for over in ({"recent_posts": mock.Mock(side_effect=RuntimeError("x -> 500"))}, {"login": mock.Mock(side_effect=b.LoginNeeded("no"))}):
            code, calls = self.run_main(**over)
            self.assertEqual((code, self.made(calls)), (1, []))
            self.assertTrue([c for c in calls if c[0] == "/clipbot/failed"])

    def test_failed_upload_keeps_item_queued(self):
        code, calls = self.run_main(upload=mock.Mock(side_effect=RuntimeError("busy")))
        self.assertEqual(code, 1)
        self.assertFalse([c for c in calls if c[0] == "/clipbot/bsdone"])


class Login(unittest.TestCase):
    def test_email_and_password(self):
        with mock.patch.object(common, "http", return_value={"did": "d", "accessJwt": "j", "emailConfirmed": False}):
            self.assertRaisesRegex(b.LoginNeeded, "email", b.login, "h", "p")
        with mock.patch.object(common, "http", side_effect=RuntimeError("POST x -> 401: no")):
            self.assertRaisesRegex(b.LoginNeeded, "password", b.login, "h", "p")

    def test_upload_waits_then_returns_blob_and_reuses_409(self):
        seq = [{"token": "a"}, {"canUpload": True}, {"token": "b"}, RuntimeError('POST u -> 409: {"jobId":"j1","error":"already_exists"}'),
               {"jobStatus": {"jobId": "j1", "state": "JOB_STATE_ENCODING"}}, {"jobStatus": {"jobId": "j1", "blob": {"ok": 1}}}]
        with mock.patch.object(common, "http", side_effect=seq), mock.patch.object(b.time, "sleep"):
            self.assertEqual(b.upload(S, __file__, "n.mp4"), {"ok": 1})


if __name__ == "__main__":
    unittest.main()
