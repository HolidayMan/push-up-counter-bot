import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from psycopg.conninfo import make_conninfo

from bot.ledger import (
    RestQuotaError,
    RestTrainingConflictError,
    complete,
    connect,
    grant_automatic_rest,
    group_progress,
    initialize,
    progress,
    reschedule_rest,
    rest_state,
    set_goal,
    set_rest_today,
    set_rest_weekdays,
)


class RestLedgerTest(unittest.TestCase):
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

    def credit(self, mid, day, reps, exercise="pushup"):
        self.db.execute(
            """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind,status,reps)
               VALUES (%s,1,%s,%s,0,0,1,'direct',%s,%s)""",
            (
                mid,
                day,
                str(mid),
                "counted" if exercise == "pushup" else "unresolved",
                reps if exercise == "pushup" else None,
            ),
        )
        if exercise == "squat":
            self.db.execute(
                "INSERT INTO squat_credits VALUES (%s,%s,false)", (mid, reps)
            )

    def test_completed_recurring_rest_releases_only_this_date(self):
        day = "2026-03-23"
        set_goal(self.db, 1, day, 10)
        set_goal(self.db, 1, day, 5, "squat")
        self.db.execute("INSERT INTO rest_schedules VALUES (1,%s,'{0}')", (day,))
        self.credit(1, day, 14)
        self.assertTrue(set_rest_today(self.db, 1, day)["is_rest_day"])
        self.credit(2, day, 0)
        job = self.db.execute(
            "UPDATE sets SET status='queued',reps=NULL WHERE mid=2 RETURNING *"
        ).fetchone()
        result = {"status": "counted", "count": 5, "exercise": "squat"}
        complete(self.db, job, result, -42)
        complete(self.db, job, result, -42)
        self.assertEqual(rest_state(self.db, 1, day)["week_used"], 0)
        self.assertEqual(progress(self.db, 1, day)["target"], 10)
        self.assertEqual(progress(self.db, 1, day, "squat")["total"], 5)
        self.assertTrue(rest_state(self.db, 1, "2026-03-30")["is_rest_day"])

    def test_rest_selection_after_credit_checks_opening_debt_and_active_goals(self):
        day = "2026-03-24"
        self.credit(1, day, 20)
        self.assertTrue(set_rest_today(self.db, 1, day)["is_rest_day"])
        set_goal(self.db, 1, "2026-03-23", 10)
        self.assertTrue(set_rest_today(self.db, 1, day)["is_rest_day"])
        self.assertEqual(progress(self.db, 1, day)["debt"], 0)
        self.credit(2, "2026-03-23", 10)
        self.assertFalse(set_rest_today(self.db, 1, day)["is_rest_day"])

    def test_automatic_rest_starts_today_and_recurs_with_catchup(self):
        set_goal(self.db, 1, "2026-03-20", 10)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-25"), 0)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-28"), 2)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-28"), 0)
        self.assertEqual(
            [
                r["day"]
                for r in self.db.execute("SELECT day FROM rest_days ORDER BY day")
            ],
            ["2026-03-25", "2026-03-26"],
        )
        self.assertEqual(progress(self.db, 1, "2026-03-27")["debt"], 50)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-31"), 1)
        self.assertEqual(grant_automatic_rest(self.db, "2026-04-02"), 1)
        self.assertEqual(rest_state(self.db, 1, "2026-04-01")["week_used"], 2)

    def test_automatic_rest_respects_reserved_rest_training_and_independent_goals(self):
        set_goal(self.db, 1, "2026-03-23", 10)
        set_goal(self.db, 1, "2026-03-23", 10, "squat")
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-23','{6}')")
        self.db.execute("INSERT INTO training_schedules VALUES (1,'2026-03-23','{1}')")
        self.credit(1, "2026-03-23", 20)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-23"), 0)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-27"), 2)
        self.assertEqual(
            self.db.execute("SELECT day FROM rest_days").fetchall(),
            [{"day": "2026-03-23"}, {"day": "2026-03-25"}],
        )
        self.assertEqual(progress(self.db, 1, "2026-03-23")["target"], 0)
        self.assertEqual(progress(self.db, 1, "2026-03-23", "squat")["target"], 0)
        self.assertEqual(rest_state(self.db, 1, "2026-03-26")["week_used"], 2)
        self.assertEqual(
            self.db.execute("SELECT day FROM rest_days WHERE uid=2").fetchall(), []
        )

    def test_automatic_rest_defers_only_the_participant_with_pending_analysis(self):
        set_goal(self.db, 1, "2026-03-23", 10)
        set_goal(self.db, 2, "2026-03-23", 10)
        self.credit(1, "2026-03-23", 10)
        self.db.execute("UPDATE sets SET status='queued',reps=NULL WHERE mid=1")
        grant_automatic_rest(self.db, "2026-03-23")
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-25"), 2)
        self.assertEqual(
            self.db.execute("SELECT day FROM rest_days WHERE uid=1").fetchall(), []
        )
        self.db.execute("UPDATE sets SET status='counted',reps=10 WHERE mid=1")
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-25"), 1)
        self.assertEqual(
            self.db.execute("SELECT day FROM rest_days WHERE uid=1").fetchall(),
            [{"day": "2026-03-24"}],
        )

    def test_automatic_rest_reserves_later_schedule_changes_after_downtime(self):
        set_goal(self.db, 1, "2026-03-23", 10)
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-27','{5,6}')")
        grant_automatic_rest(self.db, "2026-03-23")
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-30"), 0)
        self.assertEqual(self.db.execute("SELECT day FROM rest_days").fetchall(), [])

    def test_move_rest_preserves_template_and_restores_source_obligation(self):
        set_goal(self.db, 1, "2026-03-23", 10)
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-23','{3,6}')")
        moved = reschedule_rest(self.db, 1, "2026-03-24", "2026-03-26", "2026-03-24")
        self.assertEqual(moved["movable_days"], ["2026-03-24", "2026-03-29"])
        self.assertNotIn("2026-03-24", moved["destination_days"])
        self.assertIn("2026-03-26", moved["destination_days"])
        self.assertEqual(
            reschedule_rest(self.db, 1, "2026-03-24", "2026-03-26", "2026-03-24"), moved
        )
        self.assertEqual(progress(self.db, 1, "2026-03-26")["target"], 10)
        self.assertEqual(progress(self.db, 1, "2026-03-24")["target"], 0)
        self.assertEqual(
            rest_state(self.db, 1, "2026-04-02")["week_days"],
            ["2026-04-02", "2026-04-05"],
        )
        restored = reschedule_rest(self.db, 1, "2026-03-24", "2026-03-24", "2026-03-26")
        self.assertEqual(restored["week_days"], ["2026-03-26", "2026-03-29"])
        self.assertEqual(progress(self.db, 1, "2026-03-26")["target"], 0)
        self.assertEqual(progress(self.db, 1, "2026-03-24")["target"], 10)
        for source, target in [
            ("2026-03-23", "2026-03-25"),
            ("2026-03-26", "2026-03-30"),
        ]:
            with self.assertRaises(ValueError):
                reschedule_rest(self.db, 1, "2026-03-24", source, target)

    def test_automatic_rest_uses_nearest_future_reservation_first(self):
        set_goal(self.db, 1, "2026-03-23", 10)
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-23','{3,6}')")
        grant_automatic_rest(self.db, "2026-03-23")
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-24"), 1)
        self.assertEqual(
            rest_state(self.db, 1, "2026-03-24")["week_days"],
            ["2026-03-23", "2026-03-29"],
        )
        self.assertEqual(progress(self.db, 1, "2026-03-26")["target"], 10)
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-25"), 1)
        self.assertEqual(
            rest_state(self.db, 1, "2026-03-25")["week_days"],
            ["2026-03-23", "2026-03-24"],
        )
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-27"), 0)
        self.assertEqual(rest_state(self.db, 1, "2026-03-27")["week_used"], 2)

    def test_automatic_unused_allowance_can_restore_an_excluded_day(self):
        set_goal(self.db, 1, "2026-03-23", 10)
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-23','{5}')")
        reschedule_rest(self.db, 1, "2026-03-27", "2026-03-28", "2026-03-27")
        grant_automatic_rest(self.db, "2026-03-28")
        self.assertEqual(grant_automatic_rest(self.db, "2026-03-29"), 1)
        self.assertEqual(progress(self.db, 1, "2026-03-28")["target"], 0)
        self.assertEqual(rest_state(self.db, 1, "2026-03-29")["week_used"], 2)

    def test_concurrent_moves_use_source_only_once_and_reject_attendance(self):
        self.db.execute("INSERT INTO rest_schedules VALUES (1,'2026-03-23','{6}')")
        self.db.execute("INSERT INTO training_attendance VALUES (1,'2026-03-24')")
        with self.assertRaises(RestTrainingConflictError):
            reschedule_rest(self.db, 1, "2026-03-23", "2026-03-29", "2026-03-24")

        def move(target):
            with connect(self.dsn) as db:
                try:
                    reschedule_rest(db, 1, "2026-03-23", "2026-03-29", target)
                    return True
                except ValueError:
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(move, "2026-03-25")
            second = pool.submit(move, "2026-03-26")
            self.assertEqual({first.result(), second.result()}, {True, False})
        state = rest_state(self.db, 1, "2026-03-23")
        self.assertEqual(state["week_used"], 1)
        self.assertNotIn("2026-03-29", state["week_days"])
        self.assertNotIn("2026-03-24", state["destination_days"])

    def test_scheduled_days_and_today_share_quota_without_double_counting(self):
        tuesday = "2026-03-24"
        thursday = "2026-03-26"
        state = set_rest_weekdays(self.db, 1, tuesday, [3])
        self.assertEqual(state["effective_day"], "2026-03-25")
        self.assertEqual(state["week_used"], 1)
        self.assertFalse(state["is_rest_day"])
        state = set_rest_today(self.db, 1, tuesday)
        self.assertEqual(state["week_used"], 2)
        self.assertTrue(state["is_rest_day"])
        self.assertEqual(set_rest_today(self.db, 1, tuesday), state)
        self.assertEqual(set_rest_today(self.db, 1, thursday)["week_used"], 2)
        with self.assertRaises(RestQuotaError):
            set_rest_today(self.db, 1, "2026-03-27")
        self.assertEqual(rest_state(self.db, 2, tuesday)["week_used"], 0)

    def test_changes_cannot_waive_a_past_day_or_overspend_current_week(self):
        set_rest_weekdays(self.db, 1, "2026-03-22", [0, 1])
        set_goal(self.db, 1, "2026-03-23", 20)
        wednesday = "2026-03-25"
        with self.assertRaises(RestQuotaError):
            set_rest_weekdays(self.db, 1, wednesday, [3, 4])
        self.assertEqual(rest_state(self.db, 1, wednesday)["weekdays"], [0, 1])
        self.assertTrue(progress(self.db, 1, "2026-03-23")["is_rest_day"])
        set_rest_weekdays(self.db, 1, wednesday, [])
        self.assertEqual(progress(self.db, 1, wednesday)["target"], 20)
        self.assertEqual(progress(self.db, 1, "2026-03-26")["debt"], 20)
        with self.assertRaises(RestQuotaError):
            set_rest_today(self.db, 1, "2026-03-26")

    def test_edit_can_release_future_days_and_sunday_edit_reserves_next_week(self):
        set_rest_weekdays(self.db, 1, "2026-03-23", [5, 6])
        with self.assertRaises(RestQuotaError):
            set_rest_today(self.db, 1, "2026-03-24")
        set_rest_weekdays(self.db, 1, "2026-03-24", [6])
        self.assertEqual(set_rest_today(self.db, 1, "2026-03-24")["week_used"], 2)
        state = set_rest_weekdays(self.db, 1, "2026-03-29", [0, 1])
        self.assertEqual(state["week_used"], 2)
        self.assertEqual(state["effective_day"], "2026-03-30")
        state = rest_state(self.db, 1, "2026-03-30")
        self.assertEqual(state["week_used"], 2)
        self.assertTrue(state["is_rest_day"])
        with self.assertRaises(RestQuotaError):
            set_rest_today(self.db, 1, "2026-04-01")

    def test_rest_waives_both_targets_and_reps_repay_both_debts(self):
        monday, tuesday, wednesday = "2026-03-23", "2026-03-24", "2026-03-25"
        set_goal(self.db, 1, monday, 20)
        set_goal(self.db, 1, monday, 30, "squat")
        set_rest_today(self.db, 1, tuesday)
        set_goal(self.db, 1, tuesday, 22)
        self.credit(1, tuesday, 12)
        self.credit(2, tuesday, 35, "squat")
        pushup = progress(self.db, 1, tuesday)
        squat = progress(self.db, 1, tuesday, "squat")
        self.assertEqual(pushup["configured_target"], 20)
        self.assertEqual(squat["configured_target"], 30)
        for exercise in (pushup, squat):
            self.assertTrue(exercise["is_rest_day"])
            self.assertEqual((exercise["target"], exercise["remaining"]), (0, 0))
        self.assertEqual((pushup["today"], pushup["debt"]), (12, 8))
        self.assertEqual((squat["today"], squat["debt"]), (35, 0))
        self.assertEqual(progress(self.db, 1, wednesday)["target"], 22)
        self.assertEqual(progress(self.db, 1, wednesday)["debt"], 8)
        self.assertEqual(progress(self.db, 1, wednesday, "squat")["debt"], 0)
        initialize(self.db)
        self.assertEqual(progress(self.db, 1, tuesday), pushup)

    def test_gap_counts_recurring_days_before_and_after_schedule_change(self):
        set_rest_weekdays(self.db, 1, "2026-03-22", [0, 2])
        set_goal(self.db, 1, "2026-03-26", 10)
        state = group_progress(self.db, [1, 2], "2026-04-01")
        self.assertTrue(state[1]["is_rest_day"])
        self.assertEqual(state[1]["debt"], 50)
        self.assertFalse(state[2]["is_rest_day"])
        set_rest_weekdays(self.db, 1, "2026-04-01", [0])
        monday = progress(self.db, 1, "2026-04-06")
        self.assertTrue(monday["is_rest_day"])
        self.assertEqual(monday["debt"], 90)

    def test_competing_edits_cannot_each_spend_the_last_rest_day(self):
        day = "2026-03-24"
        set_rest_weekdays(self.db, 1, "2026-03-23", [3])

        def save(edit):
            with connect(self.dsn) as db:
                try:
                    edit(db)
                except RestQuotaError:
                    return False
                return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            mark_today = pool.submit(save, lambda db: set_rest_today(db, 1, day))
            set_schedule = pool.submit(
                save, lambda db: set_rest_weekdays(db, 1, day, [3, 4])
            )
            self.assertEqual(
                {mark_today.result(), set_schedule.result()}, {True, False}
            )
        self.assertEqual(rest_state(self.db, 1, day)["week_used"], 2)
