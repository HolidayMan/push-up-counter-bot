import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from bot.__main__ import deliver
from bot.handlers import handle
from bot.ledger import complete, connect, progress

ZONE = ZoneInfo("Europe/Warsaw")


class BotTest(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.mid = 0

    def send(
        self,
        day="2026-03-28",
        *,
        uid=11,
        group=False,
        text="",
        video=False,
        mode="private",
    ):
        self.mid += 1
        msg = dict(
            message_id=self.mid,
            date=int(
                datetime.fromisoformat(day + "T23:58").replace(tzinfo=ZONE).timestamp()
            ),
            chat=dict(
                id=-42 if group else uid, type="supergroup" if group else "private"
            ),
            text=text,
        )
        msg["from"] = dict(id=uid, first_name="Person " + str(uid))
        if video:
            msg["video_note"] = {"file_id": "xyz"}
        update = {"update_id": self.mid, "message": msg}
        args = dict(mode=mode, group=-42, code="pair", zone=ZONE, username="testbot")
        handle(self.db, update, **args)
        handle(self.db, update, **args)
        return self.mid

    def record(self, day, reps, uid=11, mode="private"):
        mid = self.send(day, video=True, uid=uid, mode=mode, group=mode == "group")
        job = self.db.execute("SELECT * FROM sets WHERE mid=?", (mid,)).fetchone()
        result = {"status": "counted", "count": reps}
        complete(self.db, job, result, uid)
        complete(self.db, job, result, uid)

    def test_owner_and_debt_across_dst(self):
        self.send(text="/start pair")
        self.send(uid=12, text="/start pair")
        self.send(uid=12, video=True)
        self.send(group=True, video=True)
        self.send(text="/goal 100")
        for day, reps, owed in [
            ("2026-03-28", 40, 0),
            ("2026-03-29", 130, 30),
            ("2026-03-30", 130, 0),
        ]:
            self.record(day, reps)
            s = progress(self.db, 11, day)
            self.assertEqual(s["debt"], owed)
        self.assertEqual(s["total"], 300)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sets").fetchone()[0], 3)
        self.assertEqual(progress(self.db, 11, "2026-04-02")["debt"], 200)

    def test_goal_changes_and_no_future_credit(self):
        self.send(text="/start pair")
        self.send(text="/goal 100")
        self.record("2026-03-28", 200)
        self.send(text="/goal 50")
        self.assertEqual(progress(self.db, 11, "2026-03-28")["target"], 100)
        self.assertEqual(progress(self.db, 11, "2026-03-30")["debt"], 50)
        self.record("2026-03-29", 30)  # Delayed recognition for yesterday.
        self.assertEqual(progress(self.db, 11, "2026-03-30")["debt"], 20)

    def test_group_leaderboard_and_unresolved(self):
        self.send(text="/goal 100", group=True, mode="group")
        self.record("2026-03-28", 10, mode="group")
        self.record("2026-03-28", 25, uid=12, mode="group")
        mid = self.send(video=True, group=True, mode="group")
        job = self.db.execute("SELECT * FROM sets WHERE mid=?", (mid,)).fetchone()
        complete(self.db, job, dict(status="estimated", estimate=35), -42)
        self.send(text="/top", group=True, mode="group")

        class MockAPI:
            sent = []

            def call(self, method, **payload):
                self.sent.append(payload)

        api = MockAPI()
        while self.db.execute("SELECT count(*) FROM outbox").fetchone()[0]:
            deliver(api, self.db)
        ranking = api.sent[-1]["text"]
        self.assertIn("1. Person 12 — 25 / 25", ranking)
        self.assertIn("2. Person 11 — 10 / 10", ranking)
        self.assertIn("inline_keyboard", api.sent[-1]["reply_markup"])

    def test_retry_after_failure_and_crash_before_offset_acknowledgement(self):
        self.send(text="/start pair")
        mid = self.send(video=True)

        def job():
            return self.db.execute("SELECT * FROM sets WHERE mid=?", (mid,)).fetchone()

        complete(self.db, job(), {"status": "error"}, 11)
        self.assertEqual((job()["status"], job()["attempts"]), ("queued", 1))
        complete(self.db, job(), {"status": "counted", "count": 12}, 11)
        complete(self.db, job(), {"status": "counted", "count": 12}, 11)
        self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 12)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 3
        )

    def test_regular_video_uses_sender_and_timestamp(self):
        self.send(text="/start pair")
        timestamp = int(datetime(2026, 3, 29, 0, 3, tzinfo=ZONE).timestamp())
        update = {
            "update_id": 537,
            "message": {
                "chat": {"id": 11, "type": "private"},
                "from": {"id": 11, "first_name": "me"},
                "message_id": 22,
                "date": timestamp,
                "video": {"file_id": "regular-mp4"},
            },
        }
        handle(
            self.db,
            update,
            mode="private",
            group=None,
            code="pair",
            zone=ZONE,
            username="testbot",
        )
        row = self.db.execute("SELECT uid,sent,day,file_id FROM sets").fetchone()
        self.assertEqual(tuple(row), (11, timestamp, "2026-03-29", "regular-mp4"))

    def test_unrelated_chats_and_callbacks(self):
        self.send(text="/start pair")

        def callback(uid):
            update = {
                "update_id": 47 + uid,
                "callback_query": {
                    "id": str(uid),
                    "data": "me",
                    "from": {"id": uid},
                    "message": {
                        "chat": {"type": "private", "id": uid},
                        "message_id": 88,
                    },
                },
            }
            return handle(
                self.db,
                update,
                mode="private",
                group=None,
                code="pair",
                zone=ZONE,
                username="testbot",
            )

        self.assertIsNone(callback(17))
        self.assertEqual(callback(11), "11")
        self.assertIsNone(callback(11))


if __name__ == "__main__":
    unittest.main()
