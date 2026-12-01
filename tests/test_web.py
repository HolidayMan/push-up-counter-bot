import hashlib
import hmac
import json
import os
import time
import unittest
import uuid
from datetime import date
from http.client import HTTPConnection
from threading import Event
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from psycopg.conninfo import make_conninfo

from bot.ledger import complete, connect, initialize
from bot.telegram import TelegramError
from bot.web import (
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
            board["ranking"], [{"id": 2, "name": "Two", "reps": 13, "rank": 1}]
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
                    "status": "estimated",
                    "video_url": "https://t.me/c/1234567890/7/3",
                }
            ],
        )
        self.assertNotIn("private-file-id", json.dumps(board))
        lifetime = dashboard(self.db, GROUP, user, today, {})
        self.assertEqual(lifetime["ranking"][0]["reps"], 20)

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
        conn.request("GET", "/api/video/7", headers=headers)
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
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
