import json
import os
import tempfile
import unittest
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from psycopg.conninfo import make_conninfo

from bot.__main__ import analyze_job, deliver
from bot.handlers import handle
from bot.ledger import complete, connect, delete_own_set, initialize, post, progress
from bot.telegram import TelegramError

ZONE = ZoneInfo("Europe/Warsaw")


class BotTest(unittest.TestCase):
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
        initialize(self.db)
        self.addCleanup(self.db.close)
        self.mid = 0

    def send(
        self,
        day="2026-03-28",
        *,
        uid=11,
        group=True,
        text="",
        video=False,
        origin=None,
        stable_id=None,
        reply_to=None,
        miniapp_url="",
        has_main_web_app=False,
        topic=None,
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
        if reply_to is not None:
            msg["reply_to_message"] = {"message_id": reply_to}
        if topic is not None:
            msg.update(is_topic_message=True, message_thread_id=topic)
        if video:
            msg["video_note"] = {
                "file_id": f"xyz-{self.mid}",
                "file_unique_id": stable_id or f"unique-{self.mid}",
            }
        if origin is not None:
            msg["forward_origin"] = origin
        update = {"update_id": self.mid, "message": msg}
        args = dict(
            group=-42,
            zone=ZONE,
            username="testbot",
            miniapp_url=miniapp_url,
            has_main_web_app=has_main_web_app,
        )
        handle(self.db, update, **args)
        handle(self.db, update, **args)
        return self.mid

    def record(self, day, reps, uid=11):
        mid = self.send(day, video=True, uid=uid)
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        result = {"status": "counted", "count": reps}
        complete(self.db, job, result, uid)
        complete(self.db, job, result, uid)

    def test_reply_replaces_estimate_for_original_athlete_and_day(self):
        day = "2026-03-28"
        for exercise in ("pushup", "squat"):
            mid = self.send(day, video=True)
            job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
            complete(
                self.db,
                job,
                {"status": "estimated", "exercise": exercise, "estimate": 26},
                -42,
            )
            api = Mock()
            status_id = mid + 1000
            api.call.return_value = {"message_id": status_id}
            deliver(api, self.db)
            self.send(
                text="28",
                uid=12,
                reply_to=status_id,
            )
            self.send(text="31", reply_to=mid)
            self.assertEqual(progress(self.db, 11, day, exercise)["today"], 26)
            self.send(
                "2026-03-29",
                text="27",
                uid=11,
                reply_to=status_id,
            )
            self.assertEqual(progress(self.db, 11, day, exercise)["today"], 27)
            self.assertEqual(progress(self.db, 12, day, exercise)["total"], 0)
            deliver(api, self.db)
            self.assertEqual(api.call.call_args.args, ("editMessageText",))
            self.assertEqual(api.call.call_args.kwargs["message_id"], status_id)
            self.send(text="0", reply_to=status_id)
            self.assertEqual(progress(self.db, 11, day, exercise)["total"], 0)
            deliver(api, self.db)

    def test_forwarded_refusal_choice_is_owner_bound_and_edits_one_result(self):
        mid = self.send(
            video=True,
            topic=7,
            uid=12,
            origin={
                "type": "user",
                "date": int(datetime(2026, 3, 20, 12, tzinfo=ZONE).timestamp()),
                "sender_user": {"id": 11, "first_name": "Athlete"},
            },
        )
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        complete(
            self.db,
            job,
            {"status": "unresolved", "method": "incomplete_visibility"},
            -42,
        )
        api = Mock()
        api.call.return_value = {"message_id": 902}
        deliver(api, self.db)
        self.send(text="40", uid=12, reply_to=902)
        self.send(text="40", group=False, reply_to=902)
        self.send(text="40")
        for value in ("-1", "40.0", "1000000", "１２", "4O", "40 раз"):
            self.send(text=value, reply_to=902)
        self.send(text="40", reply_to=9999)
        self.assertFalse(self.db.execute("SELECT 1 FROM outbox").fetchone())
        first = self.send(text="39", reply_to=902)
        latest = self.send(text="40", reply_to=902)
        deliver(api, self.db)
        self.assertEqual(api.call.call_args.args, ("editMessageText",))
        edit = api.call.call_args.kwargs
        self.assertEqual(edit["message_id"], 902)
        buttons = edit["reply_markup"]["inline_keyboard"][0]
        self.assertEqual([b["text"] for b in buttons], ["Отжимания", "Приседания"])

        def choose(uid, data, query, status_id=902):
            update = {
                "update_id": 1000,
                "callback_query": {
                    "id": query,
                    "from": {"id": uid},
                    "data": data,
                    "message": {
                        "message_id": status_id,
                        "chat": {"id": -42, "type": "supergroup"},
                    },
                },
            }
            return handle(self.db, update, group=-42, zone=ZONE, username="testbot")

        choose(12, buttons[1]["callback_data"], "stranger")
        choose(11, f"manual:{first}:squat", "stale")
        choose(11, buttons[1]["callback_data"], "wrong-message", 903)
        self.assertFalse(self.db.execute("SELECT 1 FROM credited_sets").fetchone())
        choose(11, buttons[1]["callback_data"], "owner")
        choose(11, buttons[1]["callback_data"], "owner")
        choose(11, buttons[0]["callback_data"], "second-click")
        deliver(api, self.db)
        self.assertEqual(
            api.call.call_args.kwargs["reply_markup"], {"inline_keyboard": []}
        )
        self.assertEqual(api.call.call_args.kwargs["message_id"], 902)
        self.assertEqual(
            self.db.execute("SELECT * FROM credited_sets").fetchall(),
            [{"uid": 11, "day": "2026-03-20", "exercise": "squat", "reps": 40}],
        )
        detail = json.loads(
            self.db.execute("SELECT detail FROM sets WHERE mid=%s", (mid,)).fetchone()[
                "detail"
            ]
        )
        self.assertEqual(detail["method"], "incomplete_visibility")
        self.assertEqual(
            [
                (x["reply_id"], x["by"], x["previous"], x["new"])
                for x in detail["manual_changes"]
            ],
            [(latest, 11, None, 40)],
        )
        self.assertNotIn("count_confidence", detail)
        self.assertNotIn("manual_choice", detail)

    def test_owner_can_revise_confirmed_set_including_zero_and_repeat_delivery(self):
        from bot.ledger import set_quiet_mode

        set_quiet_mode(self.db, False)
        mid = self.send("2026-03-20", video=True)
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        complete(
            self.db,
            job,
            {"status": "counted", "count": 32, "quorum": {"confirmations": 2}},
            -42,
        )
        api = Mock()
        api.call.return_value = {"message_id": 910}
        deliver(api, self.db)
        self.send(text="40", reply_to=910)

        # An edit was sent before a network error. A newer correction arrives before acknowledgement.
        def retry_with_new_count(method, **payload):
            self.assertEqual(method, "editMessageText")
            self.send(text="0", reply_to=910)
            raise TelegramError(400, description="Bad Request: message is not modified")

        api.call.side_effect = retry_with_new_count
        deliver(api, self.db)
        api.call.side_effect = None
        deliver(api, self.db)
        self.assertIn("0", api.call.call_args.kwargs["text"])
        self.send(text="0", reply_to=910)
        row = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        detail = json.loads(row["detail"])
        changes = detail["manual_changes"]
        self.assertEqual(changes[0]["previous_confidence"], "high")
        self.assertNotIn("count_confidence", detail)
        self.assertEqual(
            [(x["previous"], x["new"]) for x in changes], [(32, 40), (40, 0)]
        )
        self.assertEqual((row["reps"], row["day"]), (0, "2026-03-20"))

    def test_explicit_exercise_resolves_only_the_linked_refusal(self):
        mid = self.send(video=True)
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        complete(self.db, job, {"status": "unresolved"}, -42)
        api = Mock()
        api.call.return_value = {"message_id": 911}
        deliver(api, self.db)
        self.send(text="40 отжиманий", reply_to=911)
        self.send(text="60 приседаний", reply_to=911)
        self.assertEqual(
            self.db.execute("SELECT exercise,reps FROM credited_sets").fetchall(),
            [{"exercise": "pushup", "reps": 40}],
        )

    def test_miniapp_launches_from_group_and_private_chat(self):
        url = "https://example.test"
        self.send(text="/menu", miniapp_url=url)
        for command in ("/start", "/help", "/menu"):
            self.send(text=command, miniapp_url=url, has_main_web_app=True)
        self.send(group=False, text="/start reps", miniapp_url=url)
        rows = self.db.execute("SELECT payload FROM outbox ORDER BY id").fetchall()
        fallback, *groups, private = [
            json.loads(row["payload"])["reply_markup"]["inline_keyboard"]
            for row in rows
        ]
        self.assertEqual(
            fallback[-1],
            [{"text": "Открыть REPS", "url": "https://t.me/testbot?start=reps"}],
        )
        self.assertEqual(len(groups), 3)
        for group in groups:
            self.assertEqual(
                group[-1],
                [{"text": "Открыть REPS", "url": "https://t.me/testbot?startapp=reps"}],
            )
        self.assertEqual(private[0][0]["web_app"]["url"], url)

    def test_reps_posts_one_pinnable_button_in_the_requesting_topic(self):
        url = "https://example.test"
        self.send(
            text="/reps@TestBot",
            miniapp_url=url,
            has_main_web_app=True,
            topic=23,
        )
        self.send(text="/reps", miniapp_url=url)
        self.send(text="/reps", group=False, miniapp_url=url)
        self.send(text="/reps@OtherBot", miniapp_url=url)
        self.send(text="/reps")
        rows = self.db.execute("SELECT payload FROM outbox ORDER BY id").fetchall()
        direct, fallback, unavailable = [json.loads(row["payload"]) for row in rows]
        self.assertEqual(direct["chat_id"], -42)
        self.assertEqual(direct["message_thread_id"], 23)
        self.assertEqual(direct["text"], "REPS · Дневник тренировок")
        self.assertEqual(
            direct["reply_markup"]["inline_keyboard"],
            [[{"text": "Открыть REPS", "url": "https://t.me/testbot?startapp=reps"}]],
        )
        self.assertEqual(
            fallback["reply_markup"]["inline_keyboard"],
            [[{"text": "Открыть REPS", "url": "https://t.me/testbot?start=reps"}]],
        )
        self.assertEqual(unavailable["text"], "REPS пока недоступен.")
        self.assertNotIn("reply_markup", unavailable)

    def test_owner_and_debt_across_dst(self):
        self.send(text="/start")
        self.send(uid=12, text="/start", group=False)
        self.send(uid=12, video=True, group=False)
        self.send(group=False, video=True)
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
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM sets").fetchone()["count"], 3
        )
        self.assertEqual(progress(self.db, 11, "2026-04-02")["debt"], 200)

    def test_goal_changes_and_no_future_credit(self):
        self.send(text="/start")
        self.send(text="/goal 100")
        self.record("2026-03-28", 200)
        self.send(text="/goal 50")
        self.assertEqual(progress(self.db, 11, "2026-03-28")["target"], 100)
        self.assertEqual(progress(self.db, 11, "2026-03-30")["debt"], 50)
        self.record("2026-03-29", 30)  # Delayed recognition for yesterday.
        self.assertEqual(progress(self.db, 11, "2026-03-30")["debt"], 20)

    def test_goal_increase_and_decrease_preserve_past_obligation(self):
        for uid, new_target in [(11, 150), (12, 50)]:
            with self.subTest(target=new_target):
                self.send("2026-03-30", uid=uid, text="/goal 100")
                self.record("2026-03-30", 80, uid)
                self.send("2026-03-30", uid=uid, text=f"/goal {new_target}")
                monday = progress(self.db, uid, "2026-03-30")
                tuesday = progress(self.db, uid, "2026-03-31")
                self.assertEqual((monday["today"], monday["target"]), (80, 100))
                self.assertEqual((tuesday["debt"], tuesday["target"]), (20, new_target))

    def test_group_leaderboard_includes_estimates_once(self):
        self.send(text="/goal 100", group=True)
        self.record("2026-03-28", 10)
        self.record("2026-03-28", 25, uid=12)
        mid = self.send(video=True, group=True)
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        estimated = {"status": "estimated", "estimate": 35}
        complete(self.db, job, estimated, -42)
        complete(self.db, job, estimated, -42)
        day = "2026-03-28"
        self.assertEqual(progress(self.db, 11, day)["remaining"], 55)
        row = self.db.execute(
            "SELECT status,reps,estimate FROM sets WHERE mid=%s", (mid,)
        ).fetchone()
        self.assertEqual(row, {"status": "counted", "reps": 35, "estimate": 35})
        self.send(text="/top", group=True)

        class MockAPI:
            sent = []

            def call(self, method, **payload):
                self.sent.append(payload)
                return {"message_id": len(self.sent) + 100}

        api = MockAPI()
        while self.db.execute("SELECT count(*) FROM outbox").fetchone()["count"]:
            deliver(api, self.db)
        self.assertTrue(
            any(
                reply["text"]
                == "Засчитано отжиманий: 35. Количество приблизительное. Чтобы исправить, ответьте числом."
                for reply in api.sent
            )
        )
        ranking = api.sent[-1]["text"]
        self.assertIn("2. Person 12 — всего 25 · цель не задана", ranking)
        self.assertIn(
            "1. Person 11 — всего 45 · осталось сегодня 55 · долг за прошлые дни 0",
            ranking,
        )
        self.assertIn("inline_keyboard", api.sent[-1]["reply_markup"])

    def test_personal_goal_and_shared_keyboard(self):
        def reply():
            return json.loads(
                self.db.execute(
                    "SELECT payload FROM outbox ORDER BY id DESC LIMIT 1"
                ).fetchone()["payload"]
            )["text"]

        self.send(text="/goal 100")
        self.assertIn("Person 11\nОтжимания · Дневная цель — 100", reply())
        self.send(text="/me")
        self.assertIn("Person 11\nОтжимания\nСегодня: 0 из 100.", reply())
        self.send(text="/goal 50")
        self.send(text="/daily")
        self.assertIn("Person 11 — сегодня 0 из 100 · осталось 100", reply())
        self.send("2026-03-29", text="/daily")
        self.assertIn("Person 11 — сегодня 0 из 50 · осталось 50", reply())
        for action in ("me", "goal"):
            cb = {
                "id": action,
                "data": action,
                "from": {"id": 12, "username": "another_user", "first_name": "Another"},
                "message": {
                    "message_id": 88,
                    "chat": {"type": "supergroup", "id": -42},
                    "text": "@first_user\nСегодня: 0 из 100.",
                },
            }
            self.assertEqual(
                handle(
                    self.db,
                    {"update_id": 100, "callback_query": cb},
                    group=-42,
                    zone=ZONE,
                    username="testbot",
                ),
                action,
            )
            self.assertTrue(reply().startswith("@another_user\n"), reply())
            self.assertIn("Дневная цель пока не задана", reply())

    def test_goal_commands_keep_exercise_progress_separate(self):
        def reply():
            return json.loads(
                self.db.execute(
                    "SELECT payload FROM outbox ORDER BY id DESC LIMIT 1"
                ).fetchone()["payload"]
            )["text"]

        self.send(text="/goal squat 40")
        self.send(text="/me")
        self.assertIn("Отжимания\nСегодня: 0.\nДневная цель пока не задана.", reply())
        self.assertIn("Приседания\nСегодня: 0 из 40.", reply())
        self.send(text="/goal pushup 20 squat 50")
        self.assertIn("Отжимания · Дневная цель — 20.", reply())
        self.assertIn("Приседания · Дневная цель — 50.", reply())
        self.send("2026-03-29", text="/goal pushup 10 squat invalid")
        self.assertIn("/goal pushup 50 squat 100", reply())
        self.send("2026-03-29", text="/me")
        self.assertIn("Отжимания\nСегодня: 0 из 20.", reply())
        self.assertIn("Приседания\nСегодня: 0 из 50.", reply())
        self.send("2026-03-29", text="/goal pushup off squat 60")
        self.assertIn("Отжимания · Дневная цель отключена с 2026-03-30.", reply())
        self.assertIn("Приседания · Дневная цель — 60.", reply())
        self.send("2026-03-30", text="/me pushup")
        self.assertIn("Отжимания\nСегодня: 0.\nЦель отключена.", reply())
        self.assertIn("Долг за прошлые дни: 40.", reply())
        self.assertNotIn("Приседания", reply())

    def test_squat_results_and_group_views_use_only_squat_reps(self):
        self.send(text="/goal pushup 40 squat 25")
        self.record("2026-03-28", 100, uid=12)
        mid = self.send(video=True)
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        complete(
            self.db, job, {"status": "counted", "count": 20, "exercise": "squat"}, -42
        )

        def reply():
            return json.loads(
                self.db.execute(
                    "SELECT payload FROM outbox ORDER BY id DESC LIMIT 1"
                ).fetchone()["payload"]
            )

        self.assertEqual(reply()["text"], "Засчитано приседаний: 20.")
        self.send(text="/daily squat")
        self.assertIn("Дневной прогресс · Приседания", reply()["text"])
        self.assertIn("1. Person 11 — сегодня 20 из 25 · осталось 5", reply()["text"])
        self.send(text="/top")
        self.assertIn("Лидеры за всё время · Отжимания", reply()["text"])
        self.assertIn("1. Person 12 — всего 100", reply()["text"])
        buttons = reply()["reply_markup"]["inline_keyboard"]
        self.assertIn(
            {"text": "Приседания", "callback_data": "top:squat:0"}, buttons[0]
        )
        self.send(text="/top squat")
        self.assertIn("Лидеры за всё время · Приседания", reply()["text"])
        self.assertIn("1. Person 11 — всего 20 · осталось сегодня 5", reply()["text"])

    def test_daily_and_lifetime_rankings_have_independent_order_and_debt(self):
        def latest():
            return json.loads(
                self.db.execute(
                    "SELECT payload FROM outbox ORDER BY id DESC LIMIT 1"
                ).fetchone()["payload"]
            )

        self.send(text="/goal 100")
        self.record("2026-03-28", 40)
        self.record("2026-03-29", 130)
        self.record("2026-03-28", 250, uid=12)
        self.send("2026-03-29", text="/top")
        total = latest()
        self.assertIn("1. Person 12 — всего 250 · цель не задана", total["text"])
        self.assertIn(
            "2. Person 11 — всего 170 · осталось сегодня 0 · долг за прошлые дни 30",
            total["text"],
        )
        keyboard = [b for row in total["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn(
            {"text": "Дневной прогресс", "callback_data": "daily:0"}, keyboard
        )
        self.send("2026-03-29", text="/daily")
        daily = latest()["text"]
        self.assertIn("1. Person 11 — сегодня 130 из 100 · осталось 0", daily)
        self.assertIn("2. Person 12 — сегодня 0 · цель не задана", daily)
        self.assertNotIn("долг", daily)

    def test_group_ranking_page_buttons_stay_in_view(self):
        for uid in range(101, 117):
            self.send(uid=uid, text="/start")
        for view, exercise in (
            ("daily", "pushup"),
            ("top", "pushup"),
            ("daily", "squat"),
            ("top", "squat"),
        ):
            prefix = view if exercise == "pushup" else f"{view}:{exercise}"
            for page, direction, text in (
                (0, "→", "1. Person 101"),
                (1, "←", "16. Person 116"),
            ):
                cb = {
                    "id": f"{view}-{exercise}-{page}",
                    "data": f"{prefix}:{page}",
                    "from": {"id": 101, "first_name": "Person 101"},
                    "message": {
                        "message_id": 88,
                        "chat": {"type": "supergroup", "id": -42},
                    },
                }
                handle(
                    self.db,
                    {"update_id": 100 + page, "callback_query": cb},
                    group=-42,
                    zone=ZONE,
                    username="testbot",
                )
                reply = json.loads(
                    self.db.execute(
                        "SELECT payload FROM outbox ORDER BY id DESC LIMIT 1"
                    ).fetchone()["payload"]
                )
                self.assertIn(text, reply["text"])
                self.assertEqual(
                    reply["reply_markup"]["inline_keyboard"][0],
                    [{"text": direction, "callback_data": f"{prefix}:{1 - page}"}],
                )

    def test_retry_after_failure_and_crash_before_offset_acknowledgement(self):
        self.send(text="/start")
        mid = self.send(video=True)

        def job():
            return self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()

        complete(self.db, job(), {"status": "error"}, 11)
        self.assertEqual((job()["status"], job()["attempts"]), ("queued", 1))
        complete(self.db, job(), {"status": "counted", "count": 12}, 11)
        complete(self.db, job(), {"status": "counted", "count": 12}, 11)
        self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 12)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM outbox").fetchone()["count"], 2
        )

    def test_confirmed_count_reacts_once_after_retry_and_credits_once(self):
        mid = self.send(video=True, topic=23)
        api = Mock()
        deliver(api, self.db)
        api.call.assert_not_called()
        job = self.db.execute("SELECT * FROM sets").fetchone()
        result = {"status": "counted", "count": 12, "quorum": {"confirmations": 2}}
        complete(self.db, job, result, -42)
        complete(self.db, job, result, -42)
        api.call.side_effect = TelegramError(429, delay=20)
        deliver(api, self.db)
        self.assertEqual(api.call.call_count, 1)
        deliver(api, self.db)
        self.assertEqual(api.call.call_count, 1)
        self.db.execute("UPDATE outbox SET ready=0")
        api.call.side_effect = None
        api.call.return_value = True
        deliver(api, self.db)
        deliver(api, self.db)
        self.assertEqual(api.call.call_count, 2)
        api.call.assert_called_with(
            "setMessageReaction",
            chat_id=-42,
            message_id=mid,
            reaction=[{"type": "emoji", "emoji": "👍"}],
        )
        self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 12)
        detail = self.db.execute("SELECT detail FROM sets").fetchone()["detail"]
        self.assertEqual(json.loads(detail)["count_confidence"], "high")

    def test_squat_with_bilateral_pose_agreement_reacts(self):
        mid = self.send(video=True)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        complete(
            self.db,
            job,
            {
                "status": "counted",
                "exercise": "squat",
                "count": 8,
                "bilateral_pose_agreement": True,
            },
            -42,
        )
        api = Mock()
        deliver(api, self.db)
        api.call.assert_called_once_with(
            "setMessageReaction",
            chat_id=-42,
            message_id=mid,
            reaction=[{"type": "emoji", "emoji": "👍"}],
        )
        self.assertEqual(progress(self.db, 11, "2026-03-28", "squat")["total"], 8)

    def test_squat_with_pose_motion_agreement_is_high_confidence(self):
        self.send(video=True)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        complete(
            self.db,
            job,
            {
                "status": "counted",
                "count": 6,
                "exercise": "squat",
                "bilateral_pose_agreement": False,
                "pose_motion_agreement": True,
            },
            -42,
        )
        api = Mock()
        deliver(api, self.db)
        self.assertEqual(api.call.call_args.args[0], "setMessageReaction")
        self.assertEqual(progress(self.db, 11, "2026-03-28", "squat")["total"], 6)

    def test_reaction_rejection_preserves_credit_without_chat_reply(self):
        self.send(video=True)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        complete(
            self.db,
            job,
            {"status": "counted", "count": 12, "quorum": {"confirmations": 2}},
            -42,
        )
        api = Mock()
        api.call.side_effect = TelegramError(400, description="REACTION_INVALID")
        deliver(api, self.db)
        deliver(api, self.db)
        self.assertEqual(api.call.call_count, 1)
        self.assertEqual(api.call.call_args.args, ("setMessageReaction",))
        self.assertEqual(
            self.db.execute("SELECT failed FROM outbox").fetchone()["failed"], 1
        )
        self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 12)

    def test_status_edited_after_restart_and_edit_retry(self):
        mid = self.send(video=True, group=True)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        post(self.db, -42, "Считаю повторы…", reply=mid, track_status=True)
        api = Mock()
        api.call.return_value = {"message_id": 321}
        deliver(api, self.db)
        self.assertEqual(api.call.call_args.args, ("sendMessage",))
        self.assertEqual(
            api.call.call_args.kwargs["reply_parameters"]["message_id"], mid
        )
        self.db.close()
        self.db = connect(self.dsn)
        self.addCleanup(self.db.close)
        complete(self.db, job, {"status": "counted", "count": 18}, -42)
        api.call.side_effect = TelegramError(0)
        deliver(api, self.db)
        with self.db.transaction():
            self.db.execute("UPDATE outbox SET ready=0")
        api.call.side_effect = TelegramError(
            400, description="Bad Request: message is not modified"
        )
        deliver(api, self.db)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM outbox").fetchone()["count"], 0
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
        self.send(video=True, group=True)
        job = self.db.execute("SELECT * FROM sets").fetchone()
        complete(self.db, job, {"status": "unresolved"}, -42)
        api = Mock()
        api.call.return_value = {"message_id": 765}
        deliver(api, self.db)
        api.call.assert_called_once()
        self.assertEqual(api.call.call_args.args, ("sendMessage",))
        self.assertIn("не удалось", api.call.call_args.kwargs["text"])

    def test_uncredited_results_explain_the_reason_without_credit(self):
        cases = [
            (
                {"status": "unresolved", "reason": "mixed_exercises"},
                "Подход не засчитан: распознавание нашло признаки и отжиманий, и приседаний.",
            ),
            (
                {"status": "unresolved", "reason": "partial_squat_coverage"},
                "Подход не засчитан: по видео удалось распознать только часть приседаний.",
            ),
            (
                {
                    "status": "unresolved",
                    "quorum": {"votes": {"pose": 6, "motion": 9, "vision": None}},
                },
                "Подход не засчитан: способы подсчёта дали разные результаты (по позе — 6, по движению — 9).",
            ),
            (
                {
                    "status": "unresolved",
                    "quorum": {"votes": {"pose": 6, "motion": 6, "vision": 4}},
                },
                "Подход не засчитан: способы подсчёта дали разные результаты (по позе — 6, по движению — 6, при проверке кадров — 4).",
            ),
            (
                {"status": "unresolved", "method": "incomplete_visibility"},
                "Подход не засчитан: движение видно недостаточно хорошо для надёжного подсчёта.",
            ),
            (
                {
                    "status": "unresolved",
                    "quorum": {"votes": {"pose": 6, "motion": 6, "vision": None}},
                },
                "Подход не засчитан: не удалось надёжно распознать упражнение или посчитать повторы.",
            ),
            (
                {"status": "error", "reason": "unreadable_video:RuntimeError"},
                "Подход не засчитан: не удалось прочитать видео.",
            ),
            (
                {"status": "error", "reason": "engine_dependency_or_provider_error"},
                "Подход не засчитан: возникла ошибка при обработке видео.",
            ),
        ]
        for result, expected in cases:
            with self.subTest(result=result):
                mid = self.send(video=True)
                for _ in range(3 if result["status"] == "error" else 1):
                    job = self.db.execute(
                        "SELECT * FROM sets WHERE mid=%s", (mid,)
                    ).fetchone()
                    complete(self.db, job, result, -42)
                payload = self.db.execute(
                    "SELECT payload FROM outbox WHERE status_for=%s", (mid,)
                ).fetchone()["payload"]
                self.assertEqual(
                    json.loads(payload)["text"],
                    expected
                    + (
                        " Для ручной записи ответьте числом."
                        if result["status"] == "unresolved"
                        else ""
                    ),
                )
        for exercise in ("pushup", "squat"):
            self.assertEqual(progress(self.db, 11, "2026-03-28", exercise)["total"], 0)

    def test_deleted_status_replaced_with_result(self):
        mid = self.send(video=True, group=True)
        post(self.db, -42, "Считаю повторы…", reply=mid, track_status=True)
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
        self.send(text="/start")
        timestamp = int(datetime(2026, 3, 29, 0, 3, tzinfo=ZONE).timestamp())
        update = {
            "update_id": 537,
            "message": {
                "chat": {"id": -42, "type": "supergroup"},
                "from": {"id": 11, "first_name": "me"},
                "message_id": 22,
                "date": timestamp,
                "video": {"file_id": "regular-mp4"},
            },
        }
        handle(
            self.db,
            update,
            group=-42,
            zone=ZONE,
            username="testbot",
        )
        row = self.db.execute("SELECT uid,sent,day,file_id FROM sets").fetchone()
        self.assertEqual(
            tuple(row.values()), (11, timestamp, "2026-03-29", "regular-mp4")
        )

    def test_forward_credits_original_author_and_day_once(self):
        stamp = int(datetime(2026, 3, 27, 23, 55, tzinfo=ZONE).timestamp())
        origin = {
            "type": "user",
            "date": stamp,
            "sender_user": {"id": 12, "first_name": "Athlete"},
        }
        args = {"video": True, "group": True, "stable_id": "one-set"}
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
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM sets").fetchone()["count"], 1
        )
        self.assertEqual(progress(self.db, 12, "2026-03-27")["today"], 20)
        self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 0)
        self.send(text="/top", group=True)
        ranking = json.loads(
            self.db.execute("SELECT payload FROM outbox ORDER BY id DESC").fetchone()[
                "payload"
            ]
        )
        self.assertIn("Athlete — всего 20 · цель не задана", ranking["text"])

    def test_group_forward_and_unidentified_origins(self):
        self.send(text="/start")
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
        self.send(uid=12, video=True, group=False)
        jobs = self.db.execute("SELECT uid,submitted_by FROM sets").fetchall()
        self.assertEqual([tuple(row.values()) for row in jobs], [(12, 11)])

    def test_flex_crop_fallback_credits_one_measured_set(self):
        from bot.squats import SquatCycle

        self.send(text="/start")
        mid = self.send(video=True, stable_id="synthetic")
        job = self.db.execute("SELECT * FROM sets WHERE mid=%s", (mid,)).fetchone()
        verdict = {
            "activity": "squat",
            "confidence": "high",
            "evidence": "Upright knee flexion.",
        }
        completed = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(verdict)}],
                }
            ],
        }
        api = Mock()
        api.download.side_effect = lambda _, path: path.write_bytes(b"synthetic")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("bot.__main__.DATA", Path(directory)),
            patch.dict(
                os.environ,
                {
                    "OPENAI_API_KEY": "fixture",
                    "OPENAI_VISION_MODEL": "",
                    "PUSHUP_REVIEW_SERVICE_TIER": "flex",
                },
            ),
            patch("bot.analysis.classify_squats", return_value=None),
            patch(
                "pushup_counter.count_video", return_value={"status": "unresolved"}
            ) as local,
            patch(
                "bot.analysis.cropped_motion_candidates",
                return_value=[SquatCycle(0, 4, 8), SquatCycle(8, 12, 16)],
            ),
            patch("bot.crop_review._sheet", return_value="synthetic"),
            patch(
                "pushup_counter.review_tier._post",
                side_effect=[
                    (429, b'{"error":{"code":"resource_unavailable"}}'),
                    (200, json.dumps(completed).encode()),
                ],
            ) as post,
        ):
            result = analyze_job(api, job, "api", Path(directory), self.dsn)
            self.assertEqual(
                (result["exercise"], result["estimate"], result["status"]),
                ("squat", 2, "estimated"),
            )
            self.assertEqual(local.call_count, 1)
            self.assertEqual(local.call_args.kwargs["backend"], "offline")
            self.assertEqual(
                [
                    json.loads(call.args[0])["service_tier"]
                    for call in post.call_args_list
                ],
                ["flex", "default"],
            )
            complete(self.db, job, result, -42)
            complete(self.db, job, result, -42)
            self.send(video=True, stable_id="synthetic")
            self.assertEqual(
                self.db.execute("SELECT count(*) AS n FROM sets").fetchone()["n"], 1
            )
            self.assertEqual(progress(self.db, 11, "2026-03-28", "squat")["total"], 2)

    def test_byte_duplicates_before_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.dsn
            self.send(text="/start")

            def analyze(origin=None, stable_id=None):
                mid = self.send(video=True, origin=origin, stable_id=stable_id)
                job = self.db.execute(
                    "SELECT * FROM sets WHERE mid=%s", (mid,)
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
                original, _ = analyze()
                duplicate, result = analyze(stable_id="alias")
                self.assertEqual(result["status"], "duplicate")
                self.send(video=True, stable_id=f"unique-{original}")
                rows = self.db.execute(
                    "SELECT payload FROM outbox WHERE status_for=%s OR status_for IS NULL ORDER BY id DESC",
                    (duplicate,),
                ).fetchall()
                self.assertEqual(
                    [json.loads(row["payload"])["text"] for row in rows[:2]],
                    ["Этот ролик уже принят. Повторного начисления нет."] * 2,
                )
                self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 20)
                engine.assert_called_once()

                self.assertTrue(delete_own_set(self.db, -42, 11, original))
                author = {
                    "type": "user",
                    "date": 1774650000,
                    "sender_user": {"id": 12, "first_name": "Athlete"},
                }
                mid, result = analyze(origin=author, stable_id="alias")
                self.assertEqual(result["count"], 20)
                self.send(video=True, origin=author, stable_id="alias")
                self.assertEqual(engine.call_count, 2)
                self.assertEqual(progress(self.db, 11, "2026-03-28")["total"], 0)
                self.assertEqual(progress(self.db, 12, "2026-03-28")["total"], 20)
                self.assertEqual(
                    self.db.execute(
                        "SELECT mid FROM sets WHERE status='counted'"
                    ).fetchall(),
                    [{"mid": mid}],
                )

    def test_unrelated_chats_and_callbacks(self):
        self.send(text="/start")

        def callback(uid):
            update = {
                "update_id": 47 + uid,
                "callback_query": {
                    "id": str(uid),
                    "data": "me",
                    "from": {"id": uid},
                    "message": {
                        "chat": {"type": "supergroup", "id": -42 if uid == 11 else -99},
                        "message_id": 88,
                    },
                },
            }
            return handle(
                self.db,
                update,
                group=-42,
                zone=ZONE,
                username="testbot",
            )

        self.assertIsNone(callback(17))
        self.assertEqual(callback(11), "11")
        self.assertIsNone(callback(11))


if __name__ == "__main__":
    unittest.main()
