import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from bot.__main__ import analyze_job, deliver
from bot.handlers import handle
from bot.ledger import complete, connect, progress
from bot.telegram import TelegramError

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
        origin=None,
        stable_id=None,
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
            msg["video_note"] = {
                "file_id": f"xyz-{self.mid}",
                "file_unique_id": stable_id or f"unique-{self.mid}",
            }
        if origin is not None:
            msg["forward_origin"] = origin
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
                return {"message_id": len(self.sent) + 100}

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
            self.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 2
        )

    def test_status_edited_after_restart_and_edit_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trial.sqlite3"
            self.db = connect(path)
            mid = self.send(video=True, group=True, mode="group")
            job = self.db.execute("SELECT * FROM sets").fetchone()
            api = Mock()
            api.call.return_value = {"message_id": 321}
            deliver(api, self.db)
            self.assertEqual(api.call.call_args.args, ("sendMessage",))
            self.assertEqual(
                api.call.call_args.kwargs["reply_parameters"]["message_id"], mid
            )
            self.db.close()
            self.db = connect(path)
            self.addCleanup(self.db.close)
            complete(self.db, job, {"status": "counted", "count": 18}, -42)
            api.call.side_effect = TelegramError(0)
            deliver(api, self.db)
            with self.db:
                self.db.execute("UPDATE outbox SET ready=0")
            api.call.side_effect = TelegramError(
                400, description="Bad Request: message is not modified"
            )
            deliver(api, self.db)
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0
            )
            for call in api.call.call_args_list[1:]:
                self.assertEqual(call.args, ("editMessageText",))
                self.assertEqual(
                    call.kwargs,
                    {
                        "chat_id": -42,
                        "message_id": 321,
                        "text": "Засчитано отжиманий: 18.",
                    },
                )

    def test_fast_result_replaces_pending_status(self):
        self.send(video=True, group=True, mode="group")
        job = self.db.execute("SELECT * FROM sets").fetchone()
        complete(self.db, job, {"status": "unresolved"}, -42)
        api = Mock()
        api.call.return_value = {"message_id": 765}
        deliver(api, self.db)
        api.call.assert_called_once()
        self.assertEqual(api.call.call_args.args, ("sendMessage",))
        self.assertIn("не удалось", api.call.call_args.kwargs["text"])

    def test_deleted_status_replaced_with_result(self):
        mid = self.send(video=True, group=True, mode="group")
        api = Mock()
        api.call.side_effect = [
            {"message_id": 301},
            TelegramError(400, description="Bad Request: message to edit not found"),
            {"message_id": 302},
        ]
        deliver(api, self.db)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        complete(self.db, job, {"status": "counted", "count": 8}, -42)
        deliver(api, self.db)
        deliver(api, self.db)
        self.assertEqual(
            [call.args[0] for call in api.call.call_args_list],
            ["sendMessage", "editMessageText", "sendMessage"],
        )
        self.assertEqual(
            api.call.call_args.kwargs["reply_parameters"]["message_id"], mid
        )
        self.assertEqual(api.call.call_args.kwargs["text"], "Засчитано отжиманий: 8.")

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

    def test_forward_credits_original_author_and_day_once(self):
        stamp = int(datetime(2026, 3, 27, 23, 55, tzinfo=ZONE).timestamp())
        origin = {
            "type": "user",
            "date": stamp,
            "sender_user": {"id": 12, "first_name": "Athlete"},
        }
        args = {"video": True, "group": True, "mode": "group", "stable_id": "one-set"}
        mid = self.send(origin=origin, **args)
        self.send(uid=13, origin=origin, **args)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        self.assertEqual(
            (job["mid"], job["uid"], job["submitted_by"], job["sent"], job["day"]),
            (mid, 12, 11, stamp, "2026-03-27"),
        )
        complete(self.db, job, {"status": "counted", "count": 20}, -42)
        self.send(uid=12, **args)
        self.send(uid=11, origin=origin, **args)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sets").fetchone()[0], 1)
        self.assertEqual(progress(self.db, 12, "2026-03-27")["today"], 20)
        self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 0)
        self.send(text="/top", group=True, mode="group")
        ranking = json.loads(
            self.db.execute("SELECT payload FROM outbox ORDER BY id DESC").fetchone()[0]
        )
        self.assertIn("Athlete — 20 / 0", ranking["text"])

    def test_private_forward_and_unidentified_origins(self):
        self.send(text="/start pair")
        for kind in ("hidden_user", "channel", "chat"):
            self.send(
                video=True,
                stable_id="trial",
                origin={"type": kind, "sender_user_name": "Athlete"},
            )
        visible = {
            "type": "user",
            "date": 1774650000,
            "sender_user": {"id": 12, "first_name": "Athlete"},
        }
        self.send(video=True, stable_id="trial", origin=visible)
        self.send(uid=12, video=True)
        jobs = self.db.execute("SELECT uid,submitted_by FROM sets").fetchall()
        self.assertEqual([tuple(row) for row in jobs], [(12, 11)])

    def test_byte_duplicates_and_recovery_before_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "test.sqlite3"
            self.db = connect(path)
            self.addCleanup(self.db.close)
            self.send(text="/start pair")

            def analyze(origin=None):
                mid = self.send(video=True, origin=origin)
                job = self.db.execute(
                    "SELECT * FROM sets WHERE mid=?", (mid,)
                ).fetchone()
                result = analyze_job(api, job, "offline", root, path)
                complete(self.db, job, result, 11)
                return mid, result

            api = Mock()
            api.download.side_effect = lambda file_id, path: path.write_bytes(
                b"identical clip"
            )
            with (
                patch("bot.__main__.DATA", root),
                patch(
                    "pushup_counter.count_video",
                    return_value={"status": "counted", "count": 20},
                ) as engine,
            ):
                first, _ = analyze()
                self.assertEqual(analyze()[1]["status"], "duplicate")
                self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 20)
                with self.db:
                    self.db.execute(
                        "UPDATE sets SET status='awaiting_origin' WHERE mid=?", (first,)
                    )
                self.assertEqual(analyze()[1]["status"], "needs_origin")
                origin = {
                    "type": "user",
                    "date": 1774650000,
                    "sender_user": {"id": 12, "first_name": "Athlete"},
                }
                self.assertEqual(analyze(origin)[1], {"status": "counted", "count": 20})
                self.assertEqual(analyze(origin)[1]["status"], "duplicate")
                self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 0)
                self.assertEqual(progress(self.db, 12, "2026-03-28")["total"], 20)
                engine.assert_called_once()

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
