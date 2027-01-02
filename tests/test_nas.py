"""Tests never connect to the host NAS, TrueNAS, or a Docker socket."""

from concurrent.futures import ThreadPoolExecutor
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json
from xml.etree import ElementTree as ET
from fastapi.testclient import TestClient
from fastapi import HTTPException
import core as m
import copies
import main
import remote
import vault as v


class NAS(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for key in ["STATE", "DATA", "BACK"]:
            p = patch.object(m, key, root / key)
            p.start()
            self.addCleanup(p.stop)
        m.setup()
        self.pw = secrets.token_urlsafe(16)
        m.add_admin("admin", self.pw)
        v.create_share("admin", "team", "Команда", "orange", "Folder", 0)
        self.c = self.client()
        self.login(self.c)

    def client(self):
        c = TestClient(main.app, headers={"X-Mango": "1"})
        self.addCleanup(c.close)
        return c

    def login(self, c, name="admin"):
        r = c.post("/api/login", json=dict(name=name, password=self.pw))
        self.assertEqual(r.status_code, 200)

    def writer(self, mode):
        self.assertEqual(
            self.c.post(
                "/api/users",
                json=dict(
                    name="guest", password=self.pw, access={"team": mode}, create=True
                ),
            ).status_code,
            200,
        )
        c = self.client()
        self.login(c, "guest")
        return c

    def put(self, name, data=b"hello", conn=None):
        return (conn or self.c).put(
            "/api/upload/team", params={"path": name}, content=data
        )

    def status(self):
        return self.c.get("/api/status").json()

    def job(self, url):
        key = self.c.post("/api/" + url, json={}).json()["id"]
        copies.tick()
        return next(j for j in self.status()["jobs"] if j["id"] == key)

    def test_status_survives_offline_backup_volume(self):
        guest = self.writer("ro")
        with patch.object(m, "BACK", m.BACK / "unmounted"):
            response = self.c.get("/api/status")
            self.assertEqual(response.status_code, 200)
            status = response.json()
            self.assertGreater(status["volume"]["total"], 0)
            self.assertEqual(status["shares"][0]["slug"], "team")
            self.assertIsNone(status["backupVolume"])
            self.assertIsNone(status["sameDevice"])
            self.assertNotIn("backupVolume", guest.get("/api/status").json())
            self.assertEqual(self.c.get("/health").status_code, 503)

            # The volume can disappear after disk_usage but before stat.
            with patch.object(main, "status_disk", return_value=status["volume"]):
                self.assertIsNone(self.status()["backupVolume"])

        recovered = self.status()
        self.assertGreater(recovered["backupVolume"]["total"], 0)
        self.assertIs(recovered["sameDevice"], True)

    def test_status_still_reports_primary_volume_error(self):
        with patch.object(main, "status_disk", side_effect=PermissionError):
            self.assertEqual(self.c.get("/api/status").status_code, 507)

    def test_acl_and_revoke(self):
        g = self.writer("ro")
        self.assertNotIn("users", g.get("/api/status").json())
        self.assertEqual(self.put("doc", conn=g).status_code, 403)
        self.assertEqual(g.post("/api/backup/team", json={}).status_code, 403)
        self.assertEqual(self.put("doc").status_code, 200)
        self.assertEqual(g.get("/api/download/team?path=doc").content, b"hello")
        self.assertEqual(
            self.c.post(
                "/api/users", json=dict(name="guest", enabled=False, access={})
            ).status_code,
            200,
        )
        self.assertEqual(g.get("/api/status").status_code, 401)

    def test_sessions(self):
        self.assertEqual(self.client().get("/api/status").status_code, 401)
        self.assertEqual(
            self.c.post(
                "/api/logout", json={}, headers={"origin": "https://wrong.example"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.c.post(
                "/api/password",
                json={"old": self.pw, "password": secrets.token_hex(10)},
            ).status_code,
            200,
        )
        self.assertEqual(self.c.get("/api/status").status_code, 401)

    def test_trash_conflict(self):
        self.put("план.txt")
        url = "/api/files/team/remove"
        self.assertEqual(self.c.post(url, json=dict(path="план.txt")).status_code, 200)
        path = "/api/trash/" + self.status()["trash"][0]["id"]
        self.put("план.txt", b"new")
        self.assertEqual(self.c.post(path, json={}).status_code, 409)
        self.c.post(url, json=dict(path="план.txt"))
        self.assertEqual(self.c.post(path, json={}).status_code, 200)
        self.assertEqual((m.DATA / "team/план.txt").read_bytes(), b"hello")

    def test_paths(self):
        (m.DATA / "team/ref").symlink_to(m.STATE)
        for name in [
            "../state/b",
            "/etc",
            ".secret",
            "dir//name",
            "bad\\path",
            "ref/key",
            "n:ame",
            "..",
        ]:
            self.assertIn(self.put(name).status_code, [400, 403, 404])
        self.assertFalse((m.STATE / "key").exists())
        self.assertEqual(
            self.c.get("/api/download/team?path=ref/mango.db").status_code, 403
        )

    def test_limits(self):
        with patch.object(m, "LIMIT", 1):
            self.assertEqual(self.put("file").status_code, 413)
        self.assertFalse(list((m.DATA / ".incoming").iterdir()))
        self.assertEqual(self.put("file", b"").status_code, 200)
        self.assertEqual(self.put("file").status_code, 409)

    def test_concurrent_quota(self):
        self.c.post("/api/shares/team", json=dict(quota=5, daily=False))
        with ThreadPoolExecutor(2) as ex:
            outcomes = sorted(r.status_code for r in ex.map(self.put, ["aa", "bb"]))
        self.assertEqual(outcomes, [200, 507])
        self.assertEqual(self.status()["shares"][0]["used"], 5)

    def test_dav(self):
        g = self.writer("rw")
        key = g.post("/api/key/renew", json={}).json()["key"]
        c = self.client()
        self.assertEqual(c.request("PROPFIND", "/dav/").status_code, 401)
        c.auth = ("guest", key)
        url = "/dav/team/"
        self.assertEqual(c.request("MKCOL", url + "folder").status_code, 201)
        self.assertEqual(c.put(url + "folder/фото", content=b"xxx").status_code, 201)
        multi = c.request("PROPFIND", url + "folder/", headers={"Depth": "1"})
        self.assertEqual(multi.status_code, 207)
        self.assertEqual(len(ET.fromstring(multi.content)), 2)
        self.assertEqual(c.head(url + "folder/фото").headers["content-length"], "3")
        self.assertEqual(c.get(url + "folder/фото").content, b"xxx")
        self.assertEqual(c.delete(url + "folder/фото").status_code, 204)
        self.assertEqual(self.status()["trash"][0]["actor"], "guest")
        g.post("/api/key/revoke", json={})
        self.assertEqual(c.get(url + "folder").status_code, 401)

    def test_purge_guard_and_cache(self):
        g = self.writer("rw")
        self.assertEqual(self.status()["shares"][0]["used"], 0)
        self.put("check", conn=g)
        self.assertEqual(self.status()["shares"][0]["used"], 5)
        g.post("/api/files/team/remove", json={"path": "check"})
        self.assertEqual(self.status()["shares"][0]["used"], 0)
        key = self.status()["trash"][0]["id"]
        path = "/api/trash/" + key + "/purge"
        self.assertEqual(g.post(path, json={"path": "check"}).status_code, 403)
        self.assertEqual(self.c.post(path, json={"path": "other"}).status_code, 409)
        self.assertTrue((m.DATA / ".trash" / key).is_file())
        self.assertEqual(self.c.post(path, json={"path": "check"}).status_code, 200)
        self.assertFalse((m.DATA / ".trash" / key).exists())
        self.assertFalse(self.status()["trash"])

    def test_reserved_space(self):
        with patch.object(m, "RESERVE", 2**62):
            self.assertEqual(self.put("full").status_code, 507)
            self.assertEqual(self.job("backup/team")["state"], "failed")
        self.assertFalse((m.DATA / "team/full").exists())

    def test_copy(self):
        self.c.post("/api/files/team/mkdir", json={"path": "empty"})
        self.put("полёт.txt")
        job = self.job("backup/team")
        self.assertEqual(job["state"], "done")
        self.assertEqual(self.c.get("/api/archive/" + job["id"]).content[:2], b"PK")
        root = m.DATA / "team"
        (root / "полёт.txt").write_text("changed")
        res = self.job("copies/" + job["id"] + "/restore")
        self.assertEqual((root / res["detail"] / "полёт.txt").read_bytes(), b"hello")
        self.assertTrue((root / res["detail"] / "empty").is_dir())
        self.assertEqual((root / "полёт.txt").read_text(), "changed")

    def test_tamper(self):
        self.put("hello")
        job = self.job("backup/team")
        (m.BACK / job["file"]).write_bytes(b"corrupted")
        for action in ("verify", "restore"):
            self.assertEqual(
                self.job("copies/" + job["id"] + "/" + action)["state"], "failed"
            )
        self.assertEqual(len(list((m.DATA / "team").iterdir())), 1)

    def test_scheduler(self):
        with m.db(True) as c:
            c.execute("UPDATE shares SET daily=1,next=1")
        copies.tick()
        copies.tick()
        self.assertEqual(len(self.status()["jobs"]), 1)
        self.assertEqual(self.status()["jobs"][0]["automatic"], 1)
        self.assertEqual(self.c.post("/api/backup/team", json={}).status_code, 200)
        self.assertEqual(self.c.post("/api/backup/team", json={}).status_code, 409)
        with m.db(True) as c:
            c.execute("UPDATE jobs SET state='running' WHERE state='queued'")
        copies.recover()
        self.assertEqual(self.status()["jobs"][0]["state"], "failed")

    def test_remote(self):
        class Socket:
            def send(self, data):
                self.msg = json.loads(data)

            def recv(self, timeout):
                method = self.msg["method"]
                result = (
                    True
                    if method.startswith("auth.")
                    else [{"name": "vault", "secret": "hidden"}]
                )
                return json.dumps(dict(jsonrpc="2.0", id=self.msg["id"], result=result))

        ws = Socket()
        with (
            patch.dict(
                os.environ,
                TRUENAS_KEY="example",
                TRUENAS_HOST="nas.example.org",
                TRUENAS_MANAGE_APPS="myapp",
                TRUENAS_SNAPSHOT_DATASETS="pool/docs",
                TRUENAS_CA="",
            ),
            patch.object(remote, "connect") as conn,
        ):
            conn.return_value.__enter__.return_value = ws
            with self.assertRaises(HTTPException):
                remote.request("stop", "other")
            conn.assert_not_called()
            data = remote.request()
            self.assertEqual(
                conn.call_args.args[0], "wss://nas.example.org/api/current"
            )
            self.assertNotIn("hidden", str(data))
            self.assertEqual(data["pool.query"][0]["name"], "vault")
            for cmd in ("stop", "start"):
                remote.request(cmd, "myapp")
                self.assertEqual(ws.msg["method"], "app." + cmd)
            remote.request("snapshot", "pool/docs")
            self.assertFalse(ws.msg["params"][0]["recursive"])

    def test_phone_access_duplicates_and_collisions(self):
        import hashlib
        from base64 import b64decode

        photo = b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIW2P4//8/AwAI/AL+KDvDcAAAAABJRU5ErkJggg=="
        )
        url = "/api/photos/team"
        self.assertEqual(self.writer("ro").put(url, content=photo).status_code, 403)
        self.assertEqual(self.c.put(url, content=b"plain").status_code, 415)
        path = "Фото с телефона/" + hashlib.sha256(photo).hexdigest() + ".png"
        with ThreadPoolExecutor(max_workers=2) as pool:
            saved = list(
                pool.map(lambda _: self.c.put(url, content=photo).json(), range(2))
            )
        self.assertEqual(sorted(v["duplicate"] for v in saved), [False, True])
        self.assertEqual(saved[0]["path"], path)
        target = m.DATA / "team" / path
        self.assertEqual(target.read_bytes(), photo)
        target.write_bytes(b"x" * len(photo))
        self.assertEqual(self.c.put(url, content=photo).status_code, 409)
        target.unlink()
        self.assertFalse(self.c.put(url, content=photo).json()["duplicate"])
        self.assertFalse(list((m.DATA / ".incoming").iterdir()))

    def test_store_auth_replay(self):
        token = m.token()
        auth = {"Authorization": "Bearer " + token}
        req = {"app": "tools", "action": "install"}
        report = {"apps": {"tools": "missing"}}
        c = self.c
        guest = self.writer("rw")
        with patch.dict(os.environ, NAS_AGENT_TOKEN=token):
            self.assertNotIn("host", guest.get("/api/status").json())
            self.assertEqual(guest.post("/api/store", json=req).status_code, 403)
            self.assertEqual(c.post("/api/store", json=req).status_code, 503)
            self.assertEqual(c.post("/api/agent", json=report).status_code, 403)

            def sync(**d):
                return c.post("/api/agent", headers=auth, json={**report, **d}).json()

            self.assertEqual(sync(), {})
            self.assertEqual(
                c.post("/api/store", json={**req, "app": "anything"}).status_code, 400
            )
            self.assertEqual(c.post("/api/store", json=req).status_code, 200)
            self.assertEqual(c.post("/api/store", json=req).status_code, 409)
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = list(pool.map(lambda _: sync(), range(2)))
            self.assertEqual(jobs.count({}), 1)
            key = next(j["id"] for j in jobs if j)
            sync(done=key, ok=True)
            sync(done=key, ok=False)
            self.assertEqual(
                c.get("/api/status").json()["host"]["commands"][0]["state"], "done"
            )
            c.post("/api/store", json=req)
            with patch.object(m, "now", return_value=m.now() + 200):
                self.assertEqual(sync(), {})
                self.assertEqual(
                    c.get("/api/status").json()["host"]["commands"][0]["state"],
                    "expired",
                )

    def test_mango_id(self):
        import jwt
        import ecosystem
        from cryptography.hazmat.primitives.asymmetric import rsa
        from urllib.parse import parse_qs, urlsplit

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
        guest = self.writer("ro")
        client = TestClient(
            main.app, base_url="https://nas.example.org", follow_redirects=False
        )
        self.addCleanup(client.close)
        config = dict(
            MANGO_ISSUER="https://id.example.org/realms/test",
            MANGO_ORIGIN="https://nas.example.org",
            MANGO_CLIENT_ID="nas",
            MANGO_CLIENT_SECRET=m.token(),
        )
        d = {"name": "guest", "subject": "123"}
        with patch.dict(os.environ, config), patch.object(m, "SECURE", True):
            self.assertTrue(self.c.get("/api/identity").json()["enabled"])
            self.assertEqual(guest.post("/api/link", json=d).status_code, 403)
            self.assertEqual(
                self.c.post("/api/link", json={**d, "name": "admin"}).status_code, 400
            )
            self.assertEqual(self.c.post("/api/link", json=d).status_code, 200)
            for change, expected in [
                ({"sub": "other"}, 403),
                ({"nonce": "bad"}, 403),
                ({"aud": "other"}, 403),
                ({"iss": "other"}, 403),
                ({}, 303),
            ]:
                r = client.get("/auth/start")
                q = parse_qs(urlsplit(r.headers["location"]).query)
                self.assertEqual(q["code_challenge_method"], ["S256"])
                claims = dict(
                    iss=config["MANGO_ISSUER"],
                    iat=m.now(),
                    exp=m.now() + 60,
                    aud="nas",
                    sub="123",
                    nonce=q["nonce"][0],
                )
                token = jwt.encode(
                    {**claims, **change}, key, algorithm="RS256", headers={"kid": "abc"}
                )
                params = {"code": "abc", "state": q["state"][0]}
                with patch.object(
                    ecosystem,
                    "fetch",
                    side_effect=[
                        {"id_token": token},
                        {"keys": [{**public, "kid": "abc"}]},
                    ],
                ):
                    self.assertEqual(
                        client.get("/auth/callback", params=params).status_code,
                        expected,
                    )
                    self.assertEqual(
                        client.get("/auth/callback", params=params).status_code, 403
                    )
            self.assertEqual(client.get("/api/status").json()["user"]["name"], "guest")
            self.assertEqual(
                self.c.post("/api/link", json={**d, "subject": ""}).status_code, 200
            )
            self.assertEqual(client.get("/api/status").status_code, 401)

    def test_dav_revocation_before_write(self):
        key = self.c.post("/api/key/renew", json={}).json()["key"]
        commit = v.commit

        def revoked(*args):
            with m.db(True) as c:
                c.execute("UPDATE users SET dav=NULL WHERE name='admin'")
            return commit(*args)

        with patch.object(v, "commit", side_effect=revoked):
            r = self.client().put(
                "/dav/team/in-flight", auth=("admin", key), content=b"payload"
            )
        self.assertEqual(r.status_code, 401)
        self.assertFalse((m.DATA / "team/in-flight").exists())
        self.assertFalse(list((m.DATA / ".incoming").iterdir()))

    def test_session_revocation_during_photo(self):
        self.assertEqual(set(self.status()["user"]), {"name", "admin", "has_dav"})
        save = v.save_photo

        def revoked(*args):
            with m.db(True) as c:
                c.execute("DELETE FROM sessions")
            return save(*args)

        with patch.object(v, "save_photo", side_effect=revoked):
            r = self.c.put("/api/photos/team", content=b"\xff\xd8\xffimage")
        self.assertEqual(r.status_code, 401)
        self.assertFalse(list((m.DATA / "team").iterdir()))

    def test_due_copy_survives_quota_edit(self):
        with m.db(True) as c:
            c.execute("UPDATE shares SET daily=1,next=10 WHERE slug='team'")
        self.assertEqual(
            self.c.post(
                "/api/shares/team", json={"daily": True, "quota": 4096}
            ).status_code,
            200,
        )
        copies.tick()
        jobs = self.status()["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["state"], "done")
        self.assertEqual(jobs[0]["automatic"], 1)

    def test_restore_at_depth_limit(self):
        root = m.DATA / "team"
        rel = "d/" * 63 + "file.txt"
        (root / rel).parent.mkdir(parents=True)
        self.assertEqual(self.put(rel).status_code, 200)
        src = self.job("backup/team")
        self.assertEqual(src["state"], "done")
        restored = self.job("copies/" + src["id"] + "/restore")
        self.assertEqual(restored["state"], "done", restored["detail"])
        dest = restored["detail"] + "/" + rel
        self.assertEqual(
            self.c.get("/api/download/team", params={"path": dest}).content, b"hello"
        )
        self.assertEqual(self.status()["shares"][0]["files"], 2)
        self.assertEqual(self.job("backup/team")["state"], "done")

    def test_restore_temporary_files_after_restart(self):
        upload = m.DATA / ".incoming" / ("a" * 32)
        unrelated = m.DATA / ".incoming" / "user-file"
        for f in (upload, unrelated):
            f.write_bytes(b"work")
        src = self.job("backup/team")
        key = self.c.post("/api/copies/" + src["id"] + "/restore", json={}).json()["id"]
        tmp = m.DATA / ".incoming" / key
        tmp.mkdir()
        (tmp / "failed").write_bytes(b"partial")
        with m.db(True) as c:
            c.execute("UPDATE jobs SET state='running' WHERE id=?", (key,))
        copies.recover()
        self.assertFalse(upload.exists())
        self.assertFalse(tmp.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue((m.BACK / src["file"]).is_file())
