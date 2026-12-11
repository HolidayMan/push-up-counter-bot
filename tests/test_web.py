import hashlib
import hmac
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from datetime import date, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from psycopg.conninfo import make_conninfo

from bot.corrections import correct_set
from bot.ledger import complete, connect, grant_automatic_rest, initialize
from bot.telegram import TelegramError
from bot.web import (
    PAGES_FRONTEND,
    PAGES_ORIGIN,
    VIDEO_CHUNK_BYTES,
    RequestError,
    authenticate,
    authorize,
    dashboard,
    start_web,
)

TOKEN = "synthetic-token"
GROUP = -1001234567890


def init_data(*, uid=1, auth_date=None):
    fields = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "user": json.dumps({"id": uid, "first_name": "Test"}),
        "query_id": "test",
        "signature": "telegram-third-party-signature",
    }
    check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class FakeTelegram:
    token = TOKEN
    response = {"status": "member", "user": {"id": 1}}

    def call(self, method, **params):
        self.last_call = (method, params)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class PagesFrontendTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeTelegram()
        with patch.dict(os.environ, {"MINIAPP_PUBLIC_FRONTEND": PAGES_FRONTEND}):
            server = start_web(
                self.api,
                GROUP,
                ZoneInfo("UTC"),
                port=0,
                host="127.0.0.1",
                connect_db=lambda: self.fail("unexpected database access"),
            )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(self.conn.close)

    def request(self, method, path, headers=None):
        self.conn.request(method, path, headers=headers or {})
        response = self.conn.getresponse()
        response.read()
        return response

    def test_preflight_only_allows_pages_api_methods_and_headers(self):
        for path, method in (
            ("/api/dashboard?period=week", "GET"),
            ("/api/admin", "GET"),
            ("/api/admin/quiet-mode", "POST"),
            ("/api/goals", "POST"),
            ("/api/benchmark-consent", "POST"),
            ("/api/review", "POST"),
            ("/api/sets/42/delete", "POST"),
            ("/api/video/42", "GET"),
        ):
            with self.subTest(path=path):
                headers = {
                    "Origin": PAGES_ORIGIN,
                    "Access-Control-Request-Method": method,
                    "Access-Control-Request-Headers": "authorization, Content-Type",
                }
                response = self.request("OPTIONS", path, headers)
                self.assertEqual(response.status, 204)
                self.assertEqual(
                    response.headers["Access-Control-Allow-Origin"], PAGES_ORIGIN
                )
                self.assertEqual(
                    response.headers["Access-Control-Allow-Methods"], method
                )
                self.assertIn(
                    "Authorization", response.headers["Access-Control-Allow-Headers"]
                )
                response = self.request(
                    "OPTIONS", path, dict(headers, Origin="https://other.invalid")
                )
                self.assertEqual(response.status, 403)
                self.assertNotIn("Access-Control-Allow-Origin", response.headers)
                headers["Access-Control-Request-Headers"] = (
                    "authorization, x-unexpected"
                )
                response = self.request("OPTIONS", path, headers)
                self.assertEqual(response.status, 403)
                self.assertNotIn("Access-Control-Allow-Methods", response.headers)
        self.assertFalse(hasattr(self.api, "last_call"))

    def test_cors_errors_preserve_telegram_authentication(self):
        response = self.request("GET", "/api/dashboard", {"Origin": PAGES_ORIGIN})
        self.assertEqual(response.status, 401)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], PAGES_ORIGIN)
        self.assertEqual(response.headers["Vary"], "Origin")
        self.api.response = {"status": "left", "user": {"id": 1}}
        response = self.request(
            "GET",
            "/api/video/42",
            {"Origin": PAGES_ORIGIN, "Authorization": "tma " + init_data()},
        )
        self.assertEqual(response.status, 403)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], PAGES_ORIGIN)
        self.assertEqual(self.api.last_call[0], "getChatMember")
        response = self.request(
            "GET", "/api/dashboard", {"Origin": "https://other.invalid"}
        )
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)

    def test_cutover_redirects_frontend_and_keeps_health_check_local(self):
        for method, path in (
            ("GET", "/?tgWebAppData=ignored"),
            ("HEAD", "/index.html"),
        ):
            response = self.request(method, path)
            self.assertEqual(response.status, 302)
            self.assertEqual(response.headers["Location"], PAGES_FRONTEND)
        self.assertEqual(self.request("GET", "/miniapp.js").status, 404)
        self.assertEqual(self.request("GET", "/healthz").status, 200)


class AuthenticationTest(unittest.TestCase):
    def test_signed_fresh_data_only(self):
        self.assertEqual(authenticate(init_data(), TOKEN)["id"], 1)
        for data in (
            init_data().replace("Test", "Other"),
            init_data(auth_date=int(time.time()) - 3601),
            init_data(auth_date=int(time.time()) + 31),
            init_data() + "&auth_date=1",
            init_data(uid=True),
        ):
            with self.subTest(data=data), self.assertRaises(RequestError) as raised:
                authenticate(data, TOKEN)
            self.assertEqual(raised.exception.status, 401)

    def test_identity_is_verified_against_configured_group(self):
        api = FakeTelegram()
        auth = "tma " + init_data()
        self.assertEqual(authorize(api, GROUP, auth)["id"], 1)
        self.assertEqual(
            api.last_call, ("getChatMember", {"chat_id": GROUP, "user_id": 1})
        )
        for membership, code in (
            ({"status": "left", "user": {"id": 1}}, 403),
            ({"status": "restricted", "is_member": False, "user": {"id": 1}}, 403),
            ({"status": "member", "user": {"id": 2}}, 503),
            (TelegramError(429), 503),
        ):
            with self.subTest(membership=membership):
                api.response = membership
                with self.assertRaises(RequestError) as raised:
                    authorize(api, GROUP, auth)
                self.assertEqual(raised.exception.status, code)
        api.response = {"status": "restricted", "is_member": True, "user": {"id": 1}}
        self.assertEqual(authorize(api, GROUP, auth)["id"], 1)

    def test_http_does_not_read_db_until_member_verified(self):
        api = FakeTelegram()
        api.response = {"status": "kicked", "user": {"id": 1}}
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: self.fail("unauthorized DB access"),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request(
            "GET", "/api/dashboard", headers={"Authorization": "tma " + init_data()}
        )
        response = conn.getresponse()
        self.assertEqual(response.status, 403)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(json.load(response), {"error": "group_membership_required"})
        conn.request("GET", "/api/dashboard?initData=" + init_data())
        response = conn.getresponse()
        self.assertEqual(response.status, 401)
        response.read()
        conn.request(
            "GET", "/api/video/42", headers={"Authorization": "tma " + init_data()}
        )
        self.assertEqual(conn.getresponse().status, 403)

    def test_admin_requires_signed_owner_and_active_membership_before_database(self):
        api = FakeTelegram()
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: self.fail("unauthorized DB access"),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {"Authorization": "tma " + init_data()}

        for configured in ("", "0", "-1", "1.0", "１", "4503599627370496", "2"):
            with (
                self.subTest(configured=configured),
                patch.dict(os.environ, {"ADMIN_TELEGRAM_USER_ID": configured}),
            ):
                for method, path in (
                    ("GET", "/api/admin"),
                    ("POST", "/api/admin/quiet-mode"),
                ):
                    conn.request(method, path, headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    self.assertEqual(json.load(response), {"error": "admin_required"})

        with patch.dict(os.environ, {"ADMIN_TELEGRAM_USER_ID": "1"}):
            for method, path in (
                ("GET", "/api/admin"),
                ("POST", "/api/admin/quiet-mode"),
            ):
                conn.request(method, path)
                response = conn.getresponse()
                self.assertEqual(response.status, 401)
                response.read()
            conn.request("POST", "/api/admin", headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 404)
            response.read()
            api.response = {"status": "left", "user": {"id": 1}}
            for method, path in (
                ("GET", "/api/admin"),
                ("POST", "/api/admin/quiet-mode"),
            ):
                conn.request(method, path, headers=headers)
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                self.assertEqual(
                    json.load(response), {"error": "group_membership_required"}
                )


class DeleteSetRequestTest(unittest.TestCase):
    def test_owner_identity_and_telegram_cleanup_result(self):
        from unittest.mock import Mock

        db = Mock()
        db.execute.return_value.fetchone.return_value = {"status_message_id": 84}
        api = FakeTelegram()
        original_call = api.call
        deleted_messages = []

        def call(method, **params):
            if method == "deleteMessage":
                deleted_messages.append(params["message_id"])
                if params["message_id"] == 84:
                    raise TelegramError(400)
                return True
            return original_call(method, **params)

        api.call = call
        server = start_web(
            api, GROUP, ZoneInfo("UTC"), port=0, host="127.0.0.1", connect_db=lambda: db
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {
            "Authorization": "tma " + init_data(),
            "Content-Type": "application/json",
        }
        with patch("bot.web.delete_own_set", return_value=True) as delete:
            conn.request("POST", "/api/sets/42/delete", "{}", headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(
                json.load(response), {"deleted": True, "telegram_deleted": True}
            )
            delete.assert_called_once_with(db, GROUP, 1, 42)
        self.assertEqual(deleted_messages, [42, 84])
        with patch("bot.web.delete_own_set", return_value=False):
            conn.request("POST", "/api/sets/43/delete", "{}", headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 404)
            response.read()
        self.assertEqual(deleted_messages, [42, 84])


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class DashboardTest(unittest.TestCase):
    def setUp(self):
        admin = connect(os.environ["TEST_DATABASE_URL"])
        self.addCleanup(admin.close)
        schema = "test_" + uuid.uuid4().hex
        admin.execute(f"CREATE SCHEMA {schema}")
        self.addCleanup(admin.execute, f"DROP SCHEMA {schema} CASCADE")
        self.dsn = make_conninfo(
            os.environ["TEST_DATABASE_URL"], options=f"-csearch_path={schema}"
        )
        self.db = connect(self.dsn)
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.db.execute("INSERT INTO people VALUES (1,'One'),(2,'Two')")

    def record(self, mid, uid, day, exercise, count, *, estimated=False):
        job = self.db.execute(
            """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind,topic)
               VALUES (%s,%s,%s,%s,0,0,%s,'direct',7) RETURNING *""",
            (mid, uid, day, "private-file-id", uid),
        ).fetchone()
        result = {"exercise": exercise}
        if estimated:
            result.update(status="estimated", estimate=count)
        else:
            result.update(status="counted", count=count)
        complete(self.db, job, result, GROUP)

    def test_scoped_benchmark_export(self):
        day = "2026-03-30"
        data = b"synthetic exercise media"
        digest = hashlib.sha256(data).hexdigest()
        self.record(71, 1, day, "squat", 26, estimated=True)
        self.db.execute(
            "UPDATE sets SET sha256=%s,status_message_id=72 WHERE mid=71", (digest,)
        )

        class Media(io.BytesIO):
            headers = {"Content-Length": str(len(data))}

        api = FakeTelegram()
        api.open_file = lambda file_id: Media(data)
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        token = "1" * 64

        def get(suffix, status, *, key=token, method="GET"):
            conn.request(
                method,
                "/api/benchmark/" + suffix,
                headers={"Authorization": "Bearer " + key},
            )
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, body)
            return body

        def pref(mode, revision, ids=None, *, uid=1, expected=200):
            api.response = {"status": "member", "user": {"id": uid}}
            conn.request(
                "POST",
                "/api/benchmark-consent",
                json.dumps({"mode": mode, "revision": revision, "ids": ids or []}),
                headers={
                    "Authorization": "tma " + init_data(uid=uid),
                    "Content-Type": "application/json",
                },
            )
            res = conn.getresponse()
            body = res.read()
            self.assertEqual(res.status, expected, body)

        def own_settings(uid=1, member=None):
            api.response = {"status": "member", "user": {"id": uid}}
            path = "/api/dashboard?benchmark_settings=1"
            if member:
                path += f"&member={member}"
            conn.request(
                "GET", path, headers={"Authorization": "tma " + init_data(uid=uid)}
            )
            res = conn.getresponse()
            return json.load(res).get("benchmark")

        def correct(count, reply):
            self.assertEqual(
                correct_set(
                    self.db, GROUP, 1, status_id=72, reps=count, reply_id=reply
                ),
                "saved",
            )

        media = "media/" + digest
        with patch.dict(os.environ, {"BENCHMARK_READER_SHA256": ""}):
            get("manifest", 404)
        with patch.dict(
            os.environ,
            {"BENCHMARK_READER_SHA256": hashlib.sha256(token.encode()).hexdigest()},
        ):
            get("manifest", 404, key="wrong")
            get("manifest", 404, method="POST")
            self.assertEqual(
                own_settings(), {"mode": "off", "revision": 0, "clips": []}
            )
            pref("all", 0)
            self.assertEqual(json.loads(get("manifest", 200)), [])
            correct(26, 81)
            self.assertEqual(json.loads(get("manifest", 200)), [])
            correct(27, 82)
            self.assertEqual(get(media, 200), data)
            pref("off", 1)
            get(media, 404)
            pref("all", 1, expected=409)
            pref("selected", 0, [71], uid=2, expected=400)
            self.assertIsNone(own_settings(2, member=1))
            self.assertEqual(own_settings()["clips"][0]["id"], 71)
            pref("selected", 2, [])
            get(media, 404)
            pref("selected", 3, [71])
            self.assertEqual(
                json.loads(get("manifest", 200)),
                [dict(sha256=digest, exercise="squat", count=27)],
            )
            self.assertEqual(get(media, 200), data)
            correct(28, 86)
            self.assertEqual(json.loads(get("manifest", 200))[0]["count"], 28)
            # A second corrected set remains private in selected mode.
            second = hashlib.sha256(b"second synthetic original").hexdigest()
            self.record(100, 1, day, "pushup", 9, estimated=True)
            self.db.execute(
                "UPDATE sets SET sha256=%s,status_message_id=101 WHERE mid=100",
                (second,),
            )
            self.assertEqual(
                correct_set(self.db, GROUP, 1, status_id=101, reps=10, reply_id=102),
                "saved",
            )
            get("media/" + second, 404)
            self.assertEqual(len(json.loads(get("manifest", 200))), 1)
            pref("off", 4)
            self.assertEqual(json.loads(get("manifest", 200)), [])
            get(media, 404)
            self.db.execute("UPDATE sets SET origin_kind='forward' WHERE mid=71")
            pref("all", 5)
            get(media, 404)

            self.assertEqual(
                [r["sha256"] for r in json.loads(get("manifest", 200))], [second]
            )
            self.db.execute("DELETE FROM outbox WHERE status_for=100")
            self.db.execute("DELETE FROM sets WHERE mid=100")

            # A previously rejected set has no earlier credit. Its explicit
            # Mini App correction establishes both its exercise and count.
            self.db.execute("DELETE FROM squat_credits WHERE mid=71")
            self.db.execute(
                "UPDATE sets SET origin_kind='direct',detail='{}' WHERE mid=71"
            )
            self.assertEqual(
                correct_set(self.db, GROUP, 1, mid=71, exercise="pushup", reps=4),
                "saved",
            )
            self.assertEqual(
                json.loads(get("manifest", 200)),
                [dict(sha256=digest, exercise="pushup", count=4)],
            )
            self.db.execute("UPDATE sets SET reps=5 WHERE mid=71")
            get(media, 404)
            self.db.execute("DELETE FROM outbox WHERE status_for=71")
            self.db.execute("DELETE FROM sets WHERE mid=71")
            self.assertEqual(
                self.db.execute(
                    "SELECT COUNT(*) AS n FROM benchmark_selections"
                ).fetchone()["n"],
                0,
            )

    def test_owner_quiet_mode_persists_and_controls_new_results(self):
        server = start_web(
            FakeTelegram(),
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {
            "Authorization": "tma " + init_data(),
            "Content-Type": "application/json",
        }
        with patch.dict(os.environ, {"ADMIN_TELEGRAM_USER_ID": "1"}):
            conn.request("GET", "/api/admin", headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIs(json.load(response)["quiet_mode"], True)

            conn.request("POST", "/api/admin/quiet-mode", '{"quiet_mode":0}', headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 400)
            self.assertEqual(json.load(response), {"error": "invalid_quiet_mode"})

            for mid, enabled in ((1, False), (2, True)):
                payload = {"quiet_mode": enabled}
                conn.request(
                    "POST", "/api/admin/quiet-mode", json.dumps(payload), headers
                )
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response), payload)
                conn.request("GET", "/api/admin", headers=headers)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIs(json.load(response)["quiet_mode"], enabled)

                job = self.db.execute(
                    """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind)
                       VALUES (%s,1,'2026-03-28',%s,0,0,1,'direct') RETURNING *""",
                    (mid, str(mid)),
                ).fetchone()
                complete(
                    self.db,
                    job,
                    {"status": "counted", "count": 12, "quorum": {"confirmations": 2}},
                    GROUP,
                )
        outbox = self.db.execute(
            "SELECT status_for,react FROM outbox ORDER BY status_for"
        ).fetchall()
        self.assertEqual(
            outbox,
            [{"status_for": 1, "react": False}, {"status_for": 2, "react": True}],
        )

    def test_admin_overview_uses_received_day_and_sanitizes_recognition_details(self):
        for mid, exercise, count, estimated in (
            (1, "pushup", 10, False),
            (2, "pushup", 11, True),
            (3, "squat", 12, False),
            (4, "squat", 13, True),
        ):
            self.record(mid, 2, "2024-01-01", exercise, count, estimated=estimated)
        self.db.execute(
            """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind,
                                status,attempts)
               VALUES (5,2,'2024-01-01','secret-file',0,0,1,'forward','queued',1),
                      (6,1,'2024-01-01','secret-file',0,0,1,'direct','unresolved',1),
                      (7,1,'2024-01-01','secret-file',0,0,1,'direct','error',3),
                      (8,1,'2024-01-01','secret-file',0,0,1,'direct','duplicate',1),
                      (9,1,'2024-01-01','secret-file',0,0,1,'direct','error',3)"""
        )
        zone = ZoneInfo("Europe/Warsaw")
        today = datetime.now(zone).date()
        start = today - timedelta(days=6)
        start_stamp = int(
            datetime.combine(start, datetime.min.time(), zone).timestamp()
        )
        self.db.execute("UPDATE sets SET received_at=%s WHERE mid<9", (start_stamp,))
        self.db.execute(
            "UPDATE sets SET received_at=%s WHERE mid=9", (start_stamp - 1,)
        )
        self.db.execute("UPDATE outbox SET failed=1 WHERE status_for=3")
        self.db.execute(
            "UPDATE sets SET detail=%s WHERE mid=6",
            (
                json.dumps(
                    {
                        "reason": "mixed_exercises",
                        "exercise": "squat",
                        "secret": "secret-detail",
                        "quorum": {
                            "votes": {
                                "pose": 0,
                                "motion": 3,
                                "vision": True,
                                "extra": 7,
                            }
                        },
                    }
                ),
            ),
        )
        self.db.execute("UPDATE sets SET detail='malformed' WHERE mid=7")
        api = FakeTelegram()
        server = start_web(
            api,
            GROUP,
            zone,
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {"Authorization": "tma " + init_data()}
        with patch.dict(
            os.environ, {"ADMIN_TELEGRAM_USER_ID": "1", "BOT_REVISION": "abcdef1"}
        ):
            conn.request("GET", "/api/dashboard?member=2", headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIs(json.load(response)["is_admin"], True)
            conn.request("GET", "/api/admin", headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            result = json.load(response)
            api.response = {"status": "administrator", "user": {"id": 2}}
            other_headers = {"Authorization": "tma " + init_data(uid=2)}
            conn.request("GET", "/api/dashboard?member=1", headers=other_headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIs(json.load(response)["is_admin"], False)
            conn.request("GET", "/api/admin", headers=other_headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 403)
            response.read()
        self.assertEqual(result["queue"], {"pending": 1, "retries": 1})
        self.assertEqual(result["outbox"], {"pending": 3, "failed": 1})
        self.assertEqual(result["revision"], "abcdef1")
        self.assertEqual(result["timezone"], zone.key)
        self.assertEqual(
            result["processing"],
            {
                "start": start.isoformat(),
                "end": today.isoformat(),
                "confirmed": 2,
                "estimated": 2,
                "unresolved": 1,
                "error": 1,
                "duplicate": 1,
            },
        )
        recent = {row["id"]: row for row in result["recent"]}
        self.assertEqual(
            (recent[4]["person"], recent[4]["status"], recent[4]["reps"]),
            ("Two", "estimated", 13),
        )
        self.assertEqual(recent[4]["video_url"], "https://t.me/c/1234567890/7/4")
        self.assertEqual(recent[6]["reason"], "mixed_exercises")
        self.assertEqual(recent[6]["votes"], {"pose": 0, "motion": 3})
        self.assertIsNone(recent[7]["reason"])
        self.assertNotIn("secret-", json.dumps(result))

    def test_history_ranking_and_chart_use_credited_exercises_and_period(self):
        self.record(1, 1, "2026-03-23", "pushup", 12)
        self.record(2, 1, "2026-03-31", "pushup", 8)
        self.record(3, 2, "2026-03-31", "squat", 13, estimated=True)
        self.db.execute(
            "INSERT INTO squat_goals VALUES(2,'2026-03-30',10),(2,'2026-04-01',25)"
        )
        today = date(2026, 4, 1)
        user = {"id": 1, "first_name": "One"}
        board = dashboard(
            self.db,
            GROUP,
            user,
            today,
            {"exercise": "squat", "period": "week", "member": "2"},
        )
        self.assertEqual((board["start"], board["end"]), ("2026-03-30", "2026-04-01"))
        self.assertEqual(board["member"], {"id": 2, "name": "Two"})
        self.assertEqual(board["user"]["id"], 1)
        self.assertEqual(
            board["ranking"],
            [
                {
                    "id": 2,
                    "name": "Two",
                    "reps": 13,
                    "rank": 1,
                    "today_goal": {
                        "done": 0,
                        "actual": 0,
                        "target": 25,
                        "status": "pending",
                        "streak": 1,
                    },
                }
            ],
        )
        self.assertEqual(board["chart"][-2]["squat"], 13)
        self.assertEqual(board["exercises"]["squat"]["total"], 13)
        self.assertEqual(board["exercises"]["squat"]["period_target"], 45)
        previous = dashboard(
            self.db,
            GROUP,
            user,
            today,
            {"period": "day", "date": "2026-03-31", "member": "2"},
        )["exercises"]["squat"]
        self.assertEqual(
            (
                previous["target"],
                previous["period_done"],
                previous["period_target"],
                previous["period_fulfilled"],
            ),
            (25, 13, 10, 10),
        )
        self.assertEqual(
            board["history"],
            [
                {
                    "id": 3,
                    "sent": 0,
                    "day": "2026-03-31",
                    "exercise": "squat",
                    "reps": 13,
                    "estimated": True,
                    "manual": False,
                    "status": "estimated",
                    "video_url": "https://t.me/c/1234567890/7/3",
                }
            ],
        )
        self.assertNotIn("private-file-id", json.dumps(board))
        lifetime = dashboard(self.db, GROUP, user, today, {})
        self.assertEqual(lifetime["ranking"][0]["reps"], 20)

    def test_daily_goal_history_is_independent_and_preserves_paused_streaks(self):
        self.db.execute(
            "INSERT INTO goals VALUES (1,'2026-03-23',10),(1,'2026-03-28',0),(1,'2026-03-29',10)"
        )
        self.db.execute(
            "INSERT INTO squat_goals VALUES (1,'2026-03-23',10),(1,'2026-03-28',0),(1,'2026-03-29',10)"
        )
        self.db.execute("INSERT INTO rest_days VALUES (1,'2026-03-27')")
        self.db.execute("INSERT INTO training_attendance VALUES (1,'2026-03-26')")
        self.record(1, 1, "2026-03-25", "pushup", 30)
        self.record(2, 1, "2026-03-25", "squat", 10)
        self.record(3, 1, "2026-03-29", "pushup", 30)
        board = dashboard(self.db, GROUP, {"id": 1}, date(2026, 3, 30), {})
        days = board["goal_days"]
        self.assertEqual(len(days), 7)
        self.assertEqual(
            [d["status"] for d in days],
            ["missed", "complete", "complete", "rest", "none", "missed", "pending"],
        )
        self.assertEqual([d["streak"] for d in days], [0, 1, 2, 2, 2, 0, 0])
        self.assertEqual(
            (days[1]["done"], days[1]["actual"], days[1]["target"]), (20, 40, 20)
        )
        self.assertEqual((days[-2]["done"], days[-2]["actual"]), (10, 30))
        historical = dashboard(
            self.db,
            GROUP,
            {"id": 1},
            date(2026, 3, 30),
            {"period": "day", "date": "2026-03-26"},
        )
        self.assertEqual(historical["goal_days"][-1]["streak"], 2)
        self.assertEqual(
            historical["ranking"][0]["today_goal"],
            {"done": 0, "actual": 0, "target": 20, "status": "pending", "streak": 0},
        )

    def seed_group_days(self):
        self.db.execute(
            "INSERT INTO goals VALUES (1,'2026-12-10',100),(1,'2026-12-11',120),"
            "(2,'2026-12-08',100),(2,'2026-12-09',110),(2,'2026-12-11',0)"
        )
        self.db.execute("INSERT INTO squat_goals VALUES (1,'2026-12-10',30)")
        self.db.execute("INSERT INTO rest_days VALUES (2,'2026-12-09')")
        self.record(1, 1, "2026-12-10", "pushup", 107)
        self.record(2, 2, "2026-12-10", "pushup", 100)
        self.record(3, 2, "2026-12-09", "pushup", 7)
        self.record(4, 1, "2026-12-09", "pushup", 12)
        self.record(5, 1, "2026-12-10", "squat", 8, estimated=True)
        self.record(6, 2, "2026-12-11", "pushup", 4)
        self.db.execute("INSERT INTO training_schedules VALUES (2,'2026-12-08','{1}')")
        self.db.execute("INSERT INTO training_attendance VALUES (2,'2026-12-08')")
        self.record(7, 2, "2026-12-08", "pushup", 3)
        self.record(8, 2, "2026-12-08", "squat", 200)

    def test_day_ranking_matches_each_members_exercise_and_effective_target(self):
        self.seed_group_days()

        def goals(day, exercise):
            board = dashboard(
                self.db,
                GROUP,
                {"id": 1},
                date(2026, 12, 11),
                {"period": "day", "date": day, "exercise": exercise},
            )
            result = {}
            for row in board["ranking"]:
                goal = row["day_goal"]
                self.assertEqual(goal["day"], day)
                result[row["id"]] = (
                    goal["actual"],
                    goal["done"],
                    goal["target"],
                    goal["status"],
                )
            return result

        self.assertEqual(
            goals("2026-12-10", "pushup"),
            {
                1: (107, 100, 100, "complete"),
                2: (100, 100, 110, "missed"),
            },
        )
        self.assertEqual(goals("2026-12-10", "squat"), {1: (8, 8, 30, "missed")})
        self.assertEqual(goals("2026-12-10", "all")[1], (115, 108, 130, "missed"))
        self.assertEqual(goals("2026-12-08", "all")[2], (203, 3, 100, "complete"))
        self.assertEqual(
            goals("2026-12-09", "pushup"),
            {
                1: (12, 0, 0, "none"),
                2: (7, 0, 0, "rest"),
            },
        )
        self.assertEqual(
            goals("2026-12-11", "pushup"),
            {
                1: (0, 0, 120, "pending"),
                2: (4, 0, 0, "none"),
            },
        )

    def test_mobile_group_day_arrows_use_the_group_timezone(self):
        from test_dashboard_rest import CHROME

        if not Path(CHROME).is_file():
            self.skipTest("requires local Chromium")
        self.seed_group_days()
        # It is already December 11 in Warsaw, while UTC is still December 10.
        instant = datetime.fromisoformat("2026-12-10T23:30:00+00:00")

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return instant.astimezone(tz)

        source = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            static = root / "static"
            shutil.copytree(source.parent / "bot/static", static)
            index = static / "index.html"
            sdk = '<script defer src="https://telegram.org/js/telegram-web-app.js"></script>'
            stub = (
                "window.Telegram={WebApp:{ready(){},expand(){},initData:"
                + json.dumps(init_data())
                + "}};"
            )
            driver = (source / "group-day-browser.js").read_text()
            index.write_text(
                index.read_text().replace(sdk, f"<script>{stub}\n{driver}</script>")
            )
            with patch("bot.web.STATIC_ROOT", static), patch("bot.web.datetime", Clock):
                server = start_web(
                    FakeTelegram(),
                    GROUP,
                    ZoneInfo("Europe/Warsaw"),
                    host="127.0.0.1",
                    port=0,
                    connect_db=lambda: connect(self.dsn),
                )
                try:
                    run = subprocess.run(
                        [
                            CHROME,
                            "--headless",
                            "--disable-background-networking",
                            "--disable-sync",
                            "--no-first-run",
                            "--disable-gpu",
                            f"--user-data-dir={root / 'profile'}",
                            "--virtual-time-budget=30000",
                            "--dump-dom",
                            f"http://127.0.0.1:{server.server_port}/",
                        ],
                        capture_output=True,
                        timeout=60,
                        check=True,
                    )
                finally:
                    server.shutdown()
                    server.server_close()
            marker = re.search(rb'<body[^>]*data-result="([^"]+)"', run.stdout)
            self.assertEqual(marker[1].decode() if marker else None, "passed")

    def test_today_goal_excludes_squats_without_a_squat_target_in_every_ranking(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-04-01',100)")
        self.record(1, 1, "2026-04-01", "pushup", 40)
        self.record(2, 1, "2026-04-01", "squat", 20)
        expected = {
            "done": 40,
            "actual": 40,
            "target": 100,
            "status": "pending",
            "streak": 0,
        }
        for exercise in ("pushup", "squat", "all"):
            with self.subTest(exercise=exercise):
                board = dashboard(
                    self.db, GROUP, {"id": 1}, date(2026, 4, 1), {"exercise": exercise}
                )
                self.assertEqual(board["ranking"][0]["today_goal"], expected)
                self.assertEqual(
                    {key: board["goal_days"][-1][key] for key in expected}, expected
                )

    def test_pending_today_and_corrected_sets_recompute_streak(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-30',10)")
        self.record(1, 1, "2026-03-30", "pushup", 10)
        self.record(2, 1, "2026-03-31", "pushup", 10)
        self.record(3, 1, "2026-04-01", "squat", 100)
        query = {"period": "day"}
        board = dashboard(self.db, GROUP, {"id": 1}, date(2026, 4, 1), query)
        self.assertEqual(
            board["goal_days"][-1],
            {
                "day": "2026-04-01",
                "status": "pending",
                "done": 0,
                "actual": 0,
                "target": 10,
                "streak": 2,
            },
        )
        self.db.execute("UPDATE sets SET status='unresolved',reps=NULL WHERE mid=2")
        corrected = dashboard(self.db, GROUP, {"id": 1}, date(2026, 4, 1), query)
        self.assertEqual(corrected["goal_days"][-2]["status"], "missed")
        self.assertEqual(corrected["goal_days"][-1]["streak"], 0)
        self.assertEqual(
            board["ranking"][0]["today_goal"],
            {"done": 0, "actual": 0, "target": 10, "status": "pending", "streak": 2},
        )

    def test_viewer_streak_replays_freezes_training_and_full_month(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-01',10)")
        for number in range(1, 11):
            self.record(number, 1, f"2026-03-{number:02d}", "pushup", 10)
        self.db.execute("INSERT INTO rest_days VALUES (1,'2026-03-11')")
        self.db.execute("INSERT INTO training_schedules VALUES (1,'2026-03-12','{3}')")
        self.db.execute("INSERT INTO training_attendance VALUES (1,'2026-03-19')")
        board = dashboard(
            self.db,
            GROUP,
            {"id": 1},
            date(2026, 3, 16),
            {"member": "2", "date": "2026-03-01", "period": "day"},
        )
        state = board["viewer_streak"]
        self.assertEqual(
            (state["days"], state["freezes"], state["first_day"]), (10, 0, "2026-03-01")
        )
        self.assertEqual(len(state["calendar"]), 31)
        self.assertEqual(
            [d["status"] for d in state["calendar"]][9:17],
            [
                "complete",
                "rest",
                "training",
                "frozen",
                "frozen",
                "frozen",
                "pending",
                "none",
            ],
        )
        self.assertFalse(state["complete"])
        self.assertEqual(state["progress"], 0)
        other_month = dashboard(
            self.db, GROUP, {"id": 1}, date(2026, 3, 16), {"streak_month": "2026-02"}
        )["viewer_streak"]
        self.assertEqual(len(other_month["calendar"]), 28)
        self.assertEqual(other_month["days"], 10)
        self.assertTrue(all(d["status"] == "none" for d in other_month["calendar"]))
        self.db.execute("UPDATE sets SET status='unresolved',reps=NULL WHERE mid=10")
        corrected = dashboard(self.db, GROUP, {"id": 1}, date(2026, 3, 16), {})[
            "viewer_streak"
        ]
        self.assertEqual(corrected["days"], 0)
        self.assertEqual(corrected["calendar"][14]["status"], "missed")

    def test_streak_visibility_uses_active_goals_even_on_rest_days(self):
        self.record(1, 1, "2026-03-30", "pushup", 12)
        self.db.execute(
            "INSERT INTO squat_goals VALUES (1,'2026-03-31',25),(1,'2026-04-01',0)"
        )
        self.db.execute("INSERT INTO rest_days VALUES (1,'2026-03-31')")
        for day, enabled in (
            (date(2026, 3, 30), False),
            (date(2026, 3, 31), True),
            (date(2026, 4, 1), False),
        ):
            board = dashboard(self.db, GROUP, {"id": 1}, day, {"period": "all"})
            self.assertEqual(board["viewer_streak"] is not None, enabled)
            self.assertEqual(
                board["ranking"][0]["today_goal"]["streak"] is not None, enabled
            )
            self.assertEqual(board["ranking"][0]["reps"], 12)

    def test_closed_goals_use_two_rest_days_before_one_freeze(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-23',10)")
        self.record(1, 1, "2026-03-23", "pushup", 10)
        grant_automatic_rest(self.db, "2026-03-23")
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-27"), 2)
        board = dashboard(
            self.db, GROUP, {"id": 1}, date(2026, 3, 27), {"period": "day"}
        )
        streak = board["viewer_streak"]
        self.assertEqual(
            [entry["status"] for entry in streak["calendar"][22:26]],
            ["complete", "rest", "rest", "frozen"],
        )
        self.assertEqual((streak["days"], streak["freezes"]), (1, 1))
        self.assertEqual(board["exercises"]["pushup"]["debt"], 10)

    def test_attended_training_counts_and_progress_stays_actual(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-30',100)")
        self.db.execute(
            "INSERT INTO training_schedules VALUES (1,'2026-03-30','{0,1}')"
        )
        self.db.execute("INSERT INTO training_attendance VALUES (1,'2026-03-30')")
        self.record(1, 1, "2026-03-30", "pushup", 40)
        state = dashboard(self.db, GROUP, {"id": 1}, date(2026, 3, 30), {})[
            "viewer_streak"
        ]
        self.assertEqual(
            (state["days"], state["complete"], state["progress"]), (1, True, 0.4)
        )
        self.assertEqual(state["calendar"][29]["status"], "complete")
        self.assertTrue(state["calendar"][29]["training"])
        self.assertEqual(state["calendar"][30]["status"], "training")
        tomorrow = dashboard(
            self.db, GROUP, {"id": 1}, date(2026, 4, 1), {"streak_month": "2026-03"}
        )["viewer_streak"]
        self.assertEqual(tomorrow["days"], 1)
        self.assertEqual(tomorrow["calendar"][30]["status"], "training")
        self.assertEqual(tomorrow["freezes"], 2)

    def test_streak_month_rejects_invalid_month(self):
        for month in ("2026-13", "2026-2", "0000-01", "invalid"):
            with self.subTest(month=month), self.assertRaises(RequestError):
                dashboard(
                    self.db, GROUP, {"id": 1}, date(2026, 4, 1), {"streak_month": month}
                )

    def test_ranking_includes_goal_only_participants_for_the_effective_period(self):
        self.db.execute("INSERT INTO people VALUES (3,'Three'),(4,'Four'),(5,'Five')")
        self.db.execute(
            """INSERT INTO goals VALUES
               (1,'2026-03-19',10),(1,'2026-03-31',0),
               (2,'2026-03-19',10),(2,'2026-03-30',0),
               (3,'2026-04-01',10),(4,'2026-04-02',10)"""
        )
        self.record(7, 5, "2026-03-30", "pushup", 8)
        today = date(2026, 4, 1)
        user = {"id": 1, "first_name": "One"}
        week = dashboard(self.db, GROUP, user, today, {"period": "week"})
        self.assertEqual(
            [(row["id"], row["reps"]) for row in week["ranking"]],
            [(5, 8), (1, 0), (3, 0)],
        )
        day = dashboard(self.db, GROUP, user, today, {"period": "day"})
        self.assertEqual([(row["id"], row["reps"]) for row in day["ranking"]], [(3, 0)])

    def test_combined_ranking_sorts_both_totals_and_keeps_goal_only_members(self):
        self.db.execute("INSERT INTO people VALUES (3,'Three'),(4,'Four'),(5,'Five')")
        self.db.execute(
            """INSERT INTO squat_goals VALUES
               (1,'2026-03-30',10),(4,'2026-03-30',10),(5,'2026-04-02',10)"""
        )
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-30',20)")
        self.record(1, 1, "2026-03-30", "pushup", 20)
        self.record(2, 1, "2026-03-31", "squat", 2)
        self.record(3, 2, "2026-03-31", "squat", 15, estimated=True)
        self.record(4, 3, "2026-03-31", "pushup", 20)
        self.record(5, 3, "2026-03-29", "squat", 30)
        today = date(2026, 4, 1)
        user = {"id": 1, "first_name": "One"}

        def ranking(period, sort="pushup"):
            query = {"exercise": "all", "period": period, "sort": sort}
            rows = dashboard(self.db, GROUP, user, today, query)["ranking"]
            return [
                (row["rank"], row["id"], row["pushup"], row["squat"]) for row in rows
            ]

        self.assertEqual(
            ranking("week"),
            [(1, 1, 20, 2), (2, 3, 20, 0), (3, 2, 0, 15), (4, 4, 0, 0)],
        )
        self.assertEqual(
            ranking("week", "squat"),
            [(1, 2, 0, 15), (2, 1, 20, 2), (3, 3, 20, 0), (4, 4, 0, 0)],
        )
        self.assertEqual(ranking("day"), [(1, 4, 0, 0), (2, 1, 0, 0)])
        self.assertEqual(ranking("all", "squat")[0], (1, 3, 20, 30))

    def test_combined_ranking_applies_the_limit_after_sorting(self):
        self.db.execute(
            """INSERT INTO people SELECT id,'Member ' || id
               FROM generate_series(3,102) AS series(id)"""
        )
        self.db.execute(
            """INSERT INTO sets(mid,uid,sent,day,file_id,status,reps,submitted_by,
                                received_at,origin_kind)
               SELECT id,id,0,'2026-03-30','test','counted',20,id,0,'direct'
               FROM generate_series(3,102) AS series(id)"""
        )
        self.record(1, 2, "2026-03-30", "squat", 1)
        user = {"id": 1, "first_name": "One"}
        ranking = dashboard(
            self.db,
            GROUP,
            user,
            date(2026, 3, 30),
            {"exercise": "all", "sort": "squat"},
        )["ranking"]
        self.assertEqual(len(ranking), 100)
        self.assertEqual(
            ranking[0],
            {
                "rank": 1,
                "id": 2,
                "name": "Two",
                "pushup": 0,
                "squat": 1,
                "today_goal": {
                    "done": 0,
                    "actual": 0,
                    "target": 0,
                    "status": "none",
                    "streak": None,
                },
            },
        )

    def test_rest_waives_historical_targets_and_preserves_credited_reps(self):
        for table in ("goals", "squat_goals"):
            self.db.execute(
                f"INSERT INTO {table} VALUES (1,'2026-03-30',10),(2,'2026-03-30',20)"
            )
        self.db.execute(
            """INSERT INTO rest_schedules VALUES
               (1,'2026-03-30','{0}'),(1,'2026-04-02','{3}'),(2,'2026-03-30','{0}')"""
        )
        self.db.execute("INSERT INTO rest_days VALUES (1,'2026-03-30')")
        self.record(1, 1, "2026-03-30", "pushup", 12)
        user = {"id": 1, "first_name": "One"}
        today = date(2026, 4, 2)
        board = dashboard(self.db, GROUP, user, today, {"period": "week"})
        self.assertEqual(board["period_rest_days"], ["2026-03-30", "2026-04-02"])
        self.assertEqual(board["exercises"]["pushup"]["period_target"], 20)
        self.assertEqual(board["exercises"]["pushup"]["period_done"], 12)
        self.assertEqual(board["exercises"]["squat"]["period_target"], 20)
        self.assertEqual(board["exercises"]["squat"]["target"], 0)
        self.assertEqual(board["exercises"]["squat"]["configured_target"], 10)
        self.assertTrue(board["rest"]["is_rest_day"])
        historical = dashboard(
            self.db, GROUP, user, today, {"period": "day", "date": "2026-03-30"}
        )
        self.assertEqual(historical["exercises"]["pushup"]["period_target"], 0)
        self.assertEqual(historical["period_rest_days"], ["2026-03-30"])
        self.assertEqual(
            [(row["id"], row["reps"]) for row in historical["ranking"]], [(1, 12)]
        )
        self.assertEqual(
            dashboard(self.db, GROUP, user, today, {})["exercises"]["squat"][
                "period_target"
            ],
            20,
        )

    def test_rest_requests_authenticate_and_only_write_the_viewer(self):
        api = FakeTelegram()
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {
            "Authorization": "tma " + init_data(),
            "Content-Type": "application/json",
        }

        def request(payload, expected_status):
            conn.request("POST", "/api/rest", json.dumps(payload), headers)
            response = conn.getresponse()
            self.assertEqual(response.status, expected_status)
            return json.load(response)

        api.response = {"status": "left", "user": {"id": 1}}
        request({"today": True}, 403)
        api.response = {"status": "member", "user": {"id": 1}}
        request({"uid": 2, "today": True}, 400)
        request({"weekdays": [True]}, 400)
        self.assertEqual(
            request({"weekdays": [0, 1, 2]}, 409), {"error": "rest_quota_reached"}
        )
        scheduled = request({"weekdays": [0]}, 200)
        self.assertEqual(scheduled["weekdays"], [0])
        self.assertIsNotNone(scheduled["effective_day"])
        rested = request({"today": True}, 200)
        self.assertTrue(rested["rest_today"])
        self.assertTrue(rested["is_rest_day"])
        self.assertFalse(rested["can_rest_today"])
        self.assertEqual(
            self.db.execute("SELECT uid FROM rest_schedules").fetchall(), [{"uid": 1}]
        )
        self.assertEqual(
            self.db.execute("SELECT uid FROM rest_days").fetchall(), [{"uid": 1}]
        )

    def test_review_api_is_private_idempotent_and_refreshes_historical_progress(self):
        self.db.execute("INSERT INTO goals VALUES(1,'2026-03-30',40)")
        for mid, uid, status in (
            (70, 1, "unresolved"),
            (72, 2, "unresolved"),
            (73, 1, "duplicate"),
            (74, 1, "queued"),
        ):
            self.db.execute(
                """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind,status)
                VALUES(%s,%s,'2026-03-30',%s,1774886400,1774886400,%s,'direct',%s)""",
                (mid, uid, "private-" + str(mid), uid, status),
            )
        self.record(75, 1, "2026-03-31", "squat", 8)
        api = FakeTelegram()
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)

        def request(method, path, status, body=None, token=None):
            conn.request(
                method,
                path,
                None if body is None else json.dumps(body),
                {
                    "Authorization": "tma "
                    + (token if token is not None else init_data()),
                    "Content-Type": "application/json",
                },
            )
            response = conn.getresponse()
            data = json.load(response)
            self.assertEqual(response.status, status, data)
            return data

        home = "/api/dashboard?period=day&date=2026-03-30"
        board = request("GET", home, 200)
        self.assertEqual(
            board["review_sets"], [{"id": 70, "day": "2026-03-30", "sent": 1774886400}]
        )
        self.assertEqual(request("GET", home + "&member=2", 200)["review_sets"], [])
        payload = {"id": 70, "exercise": "pushup", "reps": 40}
        request("POST", "/api/review", 401, payload, token="bad")
        api.response = {"status": "left", "user": {"id": 1}}
        request("POST", "/api/review", 403, payload)
        api.response = {"status": "member", "user": {"id": 1}}
        for wrong in (
            {"uid": 2},
            {"reps": True},
            {"reps": 1.5},
            {"reps": -1},
            {"reps": 1000000},
            {"exercise": ""},
        ):
            request("POST", "/api/review", 400, payload | wrong)
        for mid in (72, 73, 74, 1000):
            request("POST", "/api/review", 404, payload | {"id": mid})
        request("POST", "/api/review", 409, payload | {"id": 75})
        request("POST", "/api/review", 200, payload)
        request("POST", "/api/review", 200, payload)
        request("POST", "/api/review", 409, payload | {"exercise": "squat"})
        updated = request("GET", home, 200)
        self.assertEqual(updated["review_sets"], [])
        self.assertEqual(updated["exercises"]["pushup"]["period_done"], 40)
        self.assertEqual(updated["goal_days"][-1]["streak"], 1)
        self.assertTrue(
            next(item for item in updated["history"] if item["id"] == 70)["manual"]
        )
        detail = json.loads(
            self.db.execute("SELECT detail FROM sets WHERE mid=70").fetchone()["detail"]
        )
        self.assertEqual(len(detail["manual_changes"]), 1)
        self.assertEqual(detail["manual_changes"][0]["source"], "mini_app")

    def test_review_excludes_superseded_errors_and_preserves_legacy_evidence(self):
        from bot.corrections import correct_set, pending_reviews

        for mid, media, status in (
            (1, "retry", "error"),
            (2, "retry", "counted"),
            (3, "failed", "error"),
        ):
            self.db.execute(
                """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind,
                status,reps,file_unique_id,detail) VALUES (%s,1,'2026-03-30',%s,1,1,1,'direct',%s,%s,%s,'legacy text')""",
                (mid, media, status, 12 if status == "counted" else None, media),
            )
        self.assertEqual([r["id"] for r in pending_reviews(self.db, 1)], [3])
        self.assertEqual(
            correct_set(self.db, GROUP, 1, mid=1, reps=20, exercise="squat"),
            "unavailable",
        )
        self.assertEqual(
            correct_set(self.db, GROUP, 1, mid=3, reps=20, exercise="squat"), "saved"
        )
        detail = json.loads(
            self.db.execute("SELECT detail FROM sets WHERE mid=3").fetchone()["detail"]
        )
        self.assertEqual(detail["legacy_detail"], "legacy text")
        self.assertEqual(detail["manual_changes"][0]["previous_status"], "error")
        self.assertEqual(
            len(self.db.execute("SELECT 1 FROM credited_sets").fetchall()), 2
        )

    def test_racing_web_review_and_telegram_choice_create_one_credit(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from bot.corrections import correct_set

        self.db.execute("""INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind,status,status_message_id)
            VALUES(80,1,'2026-03-30','race',1,1,1,'direct','unresolved',900)""")
        self.assertEqual(
            correct_set(self.db, GROUP, 1, status_id=900, reply_id=901, reps=40),
            "choose",
        )
        barrier = Barrier(2)

        def run(kwargs):
            with connect(self.dsn) as db:
                barrier.wait(timeout=5)
                return correct_set(db, GROUP, 1, **kwargs)

        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    run,
                    (
                        {"status_id": 900, "choice_id": 901, "exercise": "squat"},
                        {"mid": 80, "exercise": "pushup", "reps": 30},
                    ),
                )
            )
        self.assertCountEqual(results, ["saved", "stale"])
        credit = self.db.execute("SELECT exercise,reps FROM credited_sets").fetchall()
        self.assertIn(
            credit,
            ([{"exercise": "squat", "reps": 40}], [{"exercise": "pushup", "reps": 30}]),
        )
        detail = json.loads(
            self.db.execute("SELECT detail FROM sets WHERE mid=80").fetchone()["detail"]
        )
        self.assertEqual(len(detail["manual_changes"]), 1)
        self.assertNotIn("manual_choice", detail)

    def test_delete_only_own_set_and_reports_telegram_removal(self):
        self.record(71, 1, "2026-03-30", "pushup", 12)
        self.record(72, 2, "2026-03-30", "squat", 13)
        api = FakeTelegram()
        original_call = api.call
        deletions = []

        def call(method, **params):
            if method == "deleteMessage":
                deletions.append(params)
                raise TelegramError(400)
            return original_call(method, **params)

        api.call = call
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {
            "Authorization": "tma " + init_data(),
            "Content-Type": "application/json",
        }

        def request(path, payload, expected):
            conn.request("POST", path, json.dumps(payload), headers)
            response = conn.getresponse()
            self.assertEqual(response.status, expected)
            return json.load(response)

        api.response = {"status": "left", "user": {"id": 1}}
        request("/api/sets/71/delete", {}, 403)
        api.response = {"status": "member", "user": {"id": 1}}
        request("/api/sets/71/delete", {"uid": 2}, 400)
        request("/api/sets/71/delete?uid=1", {}, 400)
        request("/api/sets/72/delete", {}, 404)
        self.assertEqual(deletions, [])
        self.assertEqual(
            request("/api/sets/71/delete", {}, 200),
            {"deleted": True, "telegram_deleted": False},
        )
        self.assertEqual(deletions, [{"chat_id": GROUP, "message_id": 71}])
        request("/api/sets/71/delete", {}, 404)
        self.assertEqual(len(deletions), 1)
        board = dashboard(self.db, GROUP, {"id": 1}, date(2026, 4, 1), {})
        self.assertEqual(board["history"], [])
        self.assertEqual(board["exercises"]["pushup"]["total"], 0)
        self.assertEqual(
            self.db.execute("SELECT mid FROM sets WHERE uid=2").fetchall(),
            [{"mid": 72}],
        )

    def test_training_attendance_fulfills_targets_without_creating_reps(self):
        for table in ("goals", "squat_goals"):
            self.db.execute(f"INSERT INTO {table} VALUES (1,'2026-03-30',10)")
        self.db.execute(
            """INSERT INTO training_schedules VALUES
               (1,'2026-03-30','{0,1}'),(1,'2026-04-01','{2}')"""
        )
        self.db.execute("INSERT INTO training_attendance VALUES (1,'2026-03-30')")
        self.record(1, 1, "2026-03-30", "pushup", 3)
        today = date(2026, 4, 1)
        user = {"id": 1, "first_name": "One"}
        board = dashboard(self.db, GROUP, user, today, {"period": "week"})
        self.assertEqual(
            board["period_training_days"], ["2026-03-30", "2026-03-31", "2026-04-01"]
        )
        self.assertEqual(board["period_training_attendance"], ["2026-03-30"])
        self.assertTrue(board["training"]["can_confirm_training"])
        self.assertEqual(board["exercises"]["pushup"]["period_done"], 3)
        self.assertEqual(board["exercises"]["pushup"]["period_target"], 30)
        self.assertEqual(board["exercises"]["pushup"]["period_fulfilled"], 10)
        self.assertEqual(board["exercises"]["pushup"]["debt"], 10)
        self.assertEqual(board["exercises"]["squat"]["period_done"], 0)
        self.assertEqual(board["exercises"]["squat"]["period_fulfilled"], 10)
        self.assertEqual(board["ranking"][0]["reps"], 3)

    def test_rest_move_endpoint_validates_dates_and_preserves_template(self):
        server = start_web(
            FakeTelegram(),
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)

        def request(payload, expected):
            with patch("bot.web.datetime") as clock:
                clock.now.return_value = datetime(2026, 3, 31)
                conn.request(
                    "POST",
                    "/api/rest",
                    json.dumps(payload),
                    {
                        "Authorization": "tma " + init_data(),
                        "Content-Type": "application/json",
                    },
                )
                response = conn.getresponse()
                self.assertEqual(response.status, expected)
                return json.load(response)

        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-30','{2}')")
        for payload in (
            {"from_day": "2026-04-01", "to_day": "2026-04-02", "uid": 2},
            {"from_day": True, "to_day": "2026-04-02"},
            {"from_day": "2026-04-01", "to_day": "2026-04-31"},
            {"from_day": "2026-04-01", "to_day": "2026-03-30"},
            {"from_day": "2026-04-01", "to_day": "2026-04-06"},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(request(payload, 400), {"error": "invalid_rest"})
        state = request({"from_day": "2026-04-01", "to_day": "2026-04-02"}, 200)
        self.assertEqual(state["movable_days"], ["2026-04-02"])
        self.assertEqual(state["weekdays"], [2])
        state = request({"from_day": "2026-04-02", "to_day": "2026-04-01"}, 200)
        self.assertEqual(state["movable_days"], ["2026-04-01"])
        self.assertEqual(
            self.db.execute("SELECT weekdays FROM rest_schedules").fetchone()[
                "weekdays"
            ],
            [2],
        )

    def test_skipped_training_replays_regular_goal_and_freezes(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-30',10)")
        self.db.execute(
            "INSERT INTO training_schedules VALUES (1,'2026-03-30','{0,1,2}')"
        )
        self.db.execute(
            "INSERT INTO training_skips VALUES (1,'2026-03-30'),(1,'2026-04-01')"
        )
        # A stale attendance record cannot restore a skipped day's credit.
        self.db.execute("INSERT INTO training_attendance VALUES (1,'2026-03-30')")
        board = dashboard(
            self.db, GROUP, {"id": 1}, date(2026, 4, 1), {"period": "week"}
        )
        self.assertTrue(board["training"]["training_skipped"])
        self.assertEqual(board["period_training_days"], ["2026-03-31"])
        self.assertEqual(board["period_training_attendance"], [])
        self.assertEqual(board["exercises"]["pushup"]["period_target"], 30)
        self.assertEqual(board["exercises"]["pushup"]["period_fulfilled"], 0)
        calendar = {item["day"]: item for item in board["viewer_streak"]["calendar"]}
        march = dashboard(
            self.db, GROUP, {"id": 1}, date(2026, 4, 1), {"streak_month": "2026-03"}
        )
        prior = {
            item["day"]: item["status"] for item in march["viewer_streak"]["calendar"]
        }
        self.assertEqual(prior["2026-03-30"], "frozen")
        self.assertEqual(prior["2026-03-31"], "training")
        self.assertEqual(calendar["2026-04-01"]["status"], "pending")
        self.assertEqual(board["ranking"][0]["today_goal"]["target"], 10)

    def test_moved_rest_is_consistent_across_dashboard_queries(self):
        self.db.execute("INSERT INTO goals VALUES (1,'2026-03-30',10)")
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-30','{0}')")
        self.db.execute("INSERT INTO rest_day_exclusions VALUES (1,'2026-03-30')")
        self.db.execute("INSERT INTO rest_days VALUES (1,'2026-04-01')")
        board = dashboard(
            self.db, GROUP, {"id": 1}, date(2026, 4, 1), {"period": "week"}
        )
        self.assertEqual(board["period_rest_days"], ["2026-04-01"])
        self.assertEqual(board["exercises"]["pushup"]["period_target"], 20)
        self.assertEqual(board["ranking"][0]["today_goal"]["status"], "rest")
        calendar = {
            item["day"]: item["status"] for item in board["viewer_streak"]["calendar"]
        }
        self.assertEqual(board["viewer_streak"]["freezes"], 0)
        self.assertEqual(calendar["2026-04-01"], "rest")

    def test_training_requests_confirm_undo_and_reject_cross_member_writes(self):
        self.db.execute("INSERT INTO training_schedules VALUES (1,'2026-03-30','{0}')")
        api = FakeTelegram()
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {
            "Authorization": "tma " + init_data(),
            "Content-Type": "application/json",
        }

        def request(path, payload, expected_status):
            conn.request("POST", path, json.dumps(payload), headers)
            response = conn.getresponse()
            self.assertEqual(response.status, expected_status)
            return json.load(response)

        with patch("bot.web.datetime") as clock:
            clock.now.return_value = datetime(2026, 3, 30)
            api.response = {"status": "left", "user": {"id": 1}}
            request("/api/training", {"attended": True}, 403)
            api.response = {"status": "member", "user": {"id": 1}}
            request("/api/training", {"uid": 2, "attended": True}, 400)
            request("/api/training", {"attended": 1}, 400)
            request("/api/training", {"skipped": 1}, 400)
            request("/api/training", {"uid": 2, "skipped": True}, 400)
            state = request("/api/training", {"skipped": True}, 200)
            self.assertTrue(state["training_skipped"])
            state = request("/api/training", {"skipped": False}, 200)
            self.assertFalse(state["training_skipped"])
            state = request("/api/training", {"attended": True}, 200)
            self.assertTrue(state["training_attended"])
            self.assertEqual(
                self.db.execute("SELECT uid FROM training_attendance").fetchall(),
                [{"uid": 1}],
            )
            self.assertEqual(
                request("/api/rest", {"today": True}, 409),
                {"error": "rest_training_conflict"},
            )
            state = request("/api/training", {"attended": False}, 200)
            self.assertFalse(state["training_attended"])
            self.assertTrue(state["can_confirm_training"])
            scheduled = request("/api/training", {"weekdays": [1, 2, 4]}, 200)
            self.assertEqual(scheduled["weekdays"], [1, 2, 4])
            self.assertEqual(scheduled["effective_day"], "2026-03-31")
            self.assertEqual(
                request("/api/rest", {"weekdays": [1]}, 409),
                {"error": "rest_training_conflict"},
            )
            request("/api/rest", {"weekdays": [6]}, 200)
            self.assertEqual(
                request("/api/training", {"weekdays": [1, 2, 4, 6]}, 409),
                {"error": "rest_training_conflict"},
            )
            clock.now.return_value = datetime(2026, 4, 2)
            self.assertEqual(
                request("/api/training", {"attended": True}, 409),
                {"error": "training_attendance_unavailable"},
            )
        self.assertEqual(
            self.db.execute("SELECT uid FROM training_attendance").fetchall(), []
        )

    def test_video_uses_registered_group_submission_and_streams_on_demand(self):
        self.record(7, 2, "2026-03-31", "squat", 13)
        allow_second_chunk = Event()
        closed = Event()
        chunk = b"x" * VIDEO_CHUNK_BYTES
        seen_reads = []

        class Media:
            headers = {"Content-Length": str(len(chunk) * 2)}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                closed.set()

            def read1(self, size):
                seen_reads.append(size)
                if len(seen_reads) == 2 and not allow_second_chunk.wait(3):
                    raise TimeoutError
                return chunk

        class PlaybackTelegram(FakeTelegram):
            def open_file(self, file_id):
                self.requested_file = file_id
                return Media()

        api = PlaybackTelegram()
        server = start_web(
            api,
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(allow_second_chunk.set)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {"Authorization": "tma " + init_data()}
        conn.request("GET", "/api/video/8", headers=headers)
        response = conn.getresponse()
        self.assertEqual(response.status, 404)
        response.read()
        self.assertFalse(hasattr(api, "requested_file"))
        conn.request("GET", "/api/video/7", headers=dict(headers, Origin=PAGES_ORIGIN))
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], PAGES_ORIGIN)
        self.assertEqual(response.read(len(chunk)), chunk)
        self.assertFalse(closed.is_set())
        allow_second_chunk.set()
        self.assertEqual(response.read(), chunk)
        self.assertTrue(closed.wait(2))
        self.assertEqual(seen_reads, [VIDEO_CHUNK_BYTES] * 2)

    def test_goals_write_only_authenticated_participant(self):
        server = start_web(
            FakeTelegram(),
            GROUP,
            ZoneInfo("UTC"),
            port=0,
            host="127.0.0.1",
            connect_db=lambda: connect(self.dsn),
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {
            "Authorization": "tma " + init_data(),
            "Content-Type": "application/json",
        }
        conn.request(
            "POST", "/api/goals", '{"exercise":"pushup","target":10,"uid":2}', headers
        )
        response = conn.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        conn.request(
            "POST", "/api/goals", '{"goals":{"pushup":10,"squat":20}}', headers
        )
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        saved = json.load(response)["goals"]
        self.assertEqual(saved["pushup"]["day"], saved["squat"]["day"])
        self.assertEqual(
            self.db.execute("SELECT uid,target FROM goals").fetchall(),
            [{"uid": 1, "target": 10}],
        )
        self.assertEqual(
            self.db.execute("SELECT uid,target FROM squat_goals").fetchall(),
            [{"uid": 1, "target": 20}],
        )
