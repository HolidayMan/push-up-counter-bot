import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from psycopg.conninfo import make_conninfo

from bot.ledger import (
    RestTrainingConflictError,
    TrainingAttendanceError,
    connect,
    grant_automatic_rest,
    initialize,
    progress,
    ranking,
    rest_state,
    set_goal,
    set_rest_today,
    set_rest_weekdays,
    set_training_attendance,
    set_training_skip,
    set_training_weekdays,
    training_state,
)


class TrainingLedgerTest(unittest.TestCase):
    MONDAY = "2026-03-23"
    TUESDAY = "2026-03-24"
    WEDNESDAY = "2026-03-25"
    THURSDAY = "2026-03-26"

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

    def test_skip_and_undo_restore_goal_and_remove_protection(self):
        set_goal(self.db, 1, self.MONDAY, 20)
        set_training_weekdays(self.db, 1, self.MONDAY, [1])
        set_training_attendance(self.db, 1, self.TUESDAY, True)
        skipped = set_training_skip(self.db, 1, self.TUESDAY, True)
        self.assertTrue(skipped["training_skipped"])
        self.assertFalse(skipped["training_attended"])
        self.assertFalse(progress(self.db, 1, self.TUESDAY)["is_training_day"])
        self.assertEqual(progress(self.db, 1, self.TUESDAY)["remaining"], 20)
        self.assertEqual(set_training_skip(self.db, 1, self.TUESDAY, True), skipped)
        self.assertFalse(
            set_training_skip(self.db, 1, self.TUESDAY, False)["training_skipped"]
        )
        self.assertTrue(progress(self.db, 1, self.TUESDAY)["is_training_day"])
        set_training_skip(self.db, 1, self.TUESDAY, True)
        set_training_attendance(self.db, 1, self.TUESDAY, True)
        self.assertFalse(training_state(self.db, 1, self.TUESDAY)["training_skipped"])
        self.assertEqual(progress(self.db, 1, self.TUESDAY)["remaining"], 0)
        with self.assertRaises(TrainingAttendanceError):
            set_training_skip(self.db, 1, self.MONDAY, True)

    def test_skipped_training_can_receive_automatic_rest(self):
        set_goal(self.db, 1, self.MONDAY, 20)
        set_training_weekdays(self.db, 1, self.MONDAY, [1])
        grant_automatic_rest(self.db, self.TUESDAY)
        set_training_skip(self.db, 1, self.TUESDAY, True)
        self.assertEqual(grant_automatic_rest(self.db, self.WEDNESDAY), 1)
        self.assertEqual(progress(self.db, 1, self.TUESDAY)["target"], 0)
        self.assertEqual(progress(self.db, 1, self.WEDNESDAY)["debt"], 20)

    def test_scheduled_day_without_confirmation_accrues_normal_debt(self):
        set_goal(self.db, 1, self.MONDAY, 20)
        state = set_training_weekdays(self.db, 1, self.MONDAY, [0, 1])
        self.assertEqual(state["effective_day"], self.TUESDAY)
        self.assertFalse(state["is_training_day"])
        with self.assertRaises(TrainingAttendanceError):
            set_training_attendance(self.db, 1, self.MONDAY, True)
        self.assertTrue(
            training_state(self.db, 1, self.TUESDAY)["can_confirm_training"]
        )
        planned = progress(self.db, 1, self.TUESDAY)
        self.assertTrue(planned["is_training_day"])
        self.assertFalse(planned["training_attended"])
        self.assertEqual(
            (planned["target"], planned["remaining"], planned["debt"]), (20, 20, 20)
        )
        self.assertEqual(progress(self.db, 1, self.WEDNESDAY)["debt"], 40)

    def test_confirmation_satisfies_both_goals_and_only_real_overage_repays_debt(self):
        set_goal(self.db, 1, self.MONDAY, 20)
        set_goal(self.db, 1, self.MONDAY, 30, "squat")
        set_training_weekdays(self.db, 1, self.MONDAY, [1])
        state = set_training_attendance(self.db, 1, self.TUESDAY, True)
        self.assertTrue(state["training_attended"])
        self.assertEqual(set_training_attendance(self.db, 1, self.TUESDAY, True), state)
        self.assertEqual(rest_state(self.db, 1, self.TUESDAY)["week_used"], 0)
        self.assertFalse(rest_state(self.db, 1, self.TUESDAY)["can_rest_today"])
        pushup = progress(self.db, 1, self.TUESDAY)
        self.assertEqual(
            (pushup["today"], pushup["debt"], pushup["remaining"]), (0, 20, 0)
        )
        self.credit(1, self.TUESDAY, 12)
        self.credit(2, self.TUESDAY, 35, "squat")
        pushup = progress(self.db, 1, self.TUESDAY)
        squat = progress(self.db, 1, self.TUESDAY, "squat")
        self.assertEqual(
            (pushup["target"], pushup["remaining"], pushup["debt"], pushup["total"]),
            (20, 0, 20, 12),
        )
        self.assertEqual(
            (squat["target"], squat["remaining"], squat["debt"], squat["total"]),
            (30, 0, 25, 35),
        )
        self.assertEqual(progress(self.db, 1, self.WEDNESDAY)["debt"], 20)
        self.assertEqual(progress(self.db, 1, self.WEDNESDAY, "squat")["debt"], 25)
        self.assertEqual(ranking(self.db, self.TUESDAY, 0, daily=True)[0]["score"], 12)
        self.assertEqual(
            ranking(self.db, self.TUESDAY, 0, exercise="squat")[0]["score"], 35
        )
        self.assertEqual(progress(self.db, 2, self.TUESDAY)["total"], 0)

    def test_undo_restores_only_todays_obligation_and_schedule_edit_keeps_today(self):
        set_goal(self.db, 1, self.MONDAY, 20)
        set_training_weekdays(self.db, 1, self.MONDAY, [1])
        set_training_attendance(self.db, 1, self.TUESDAY, True)
        state = set_training_weekdays(self.db, 1, self.TUESDAY, [2])
        self.assertEqual(state["effective_day"], self.WEDNESDAY)
        self.assertTrue(state["training_attended"])
        self.assertTrue(progress(self.db, 1, self.WEDNESDAY)["is_training_day"])
        undo = set_training_attendance(self.db, 1, self.TUESDAY, False)
        self.assertFalse(undo["training_attended"])
        self.assertTrue(undo["can_confirm_training"])
        self.assertEqual(set_training_attendance(self.db, 1, self.TUESDAY, False), undo)
        self.assertEqual(progress(self.db, 1, self.TUESDAY)["remaining"], 20)
        self.assertEqual(progress(self.db, 1, self.WEDNESDAY)["debt"], 40)

    def test_weekday_edits_reject_recurring_overlap_in_either_direction(self):
        set_rest_weekdays(self.db, 1, self.MONDAY, [1])
        with self.assertRaises(RestTrainingConflictError):
            set_training_weekdays(self.db, 1, self.MONDAY, [1, 2])
        training = set_training_weekdays(self.db, 1, self.MONDAY, [0, 2, 3, 4, 5, 6])
        self.assertEqual(training["weekdays"], [0, 2, 3, 4, 5, 6])
        with self.assertRaises(RestTrainingConflictError):
            set_rest_weekdays(self.db, 1, self.TUESDAY, [2])
        self.assertTrue(progress(self.db, 1, self.TUESDAY)["is_rest_day"])
        self.assertFalse(progress(self.db, 1, self.TUESDAY)["is_training_day"])

    def test_rest_override_requires_unconfirmed_training(self):
        set_goal(self.db, 1, self.MONDAY, 20)
        set_training_weekdays(self.db, 1, self.MONDAY, [1, 2])
        set_training_attendance(self.db, 1, self.TUESDAY, True)
        with self.assertRaises(RestTrainingConflictError):
            set_rest_today(self.db, 1, self.TUESDAY)
        set_training_attendance(self.db, 1, self.TUESDAY, False)
        self.assertTrue(set_rest_today(self.db, 1, self.TUESDAY)["is_rest_day"])
        with self.assertRaises(RestTrainingConflictError):
            set_training_attendance(self.db, 1, self.TUESDAY, True)
        self.assertFalse(
            training_state(self.db, 1, self.TUESDAY)["can_confirm_training"]
        )
        self.assertEqual(progress(self.db, 1, self.TUESDAY)["target"], 0)
        self.assertTrue(
            training_state(self.db, 1, self.WEDNESDAY)["can_confirm_training"]
        )

    def test_rest_and_training_actions_serialize(self):
        set_training_weekdays(self.db, 1, self.MONDAY, [1])

        def save(action):
            with connect(self.dsn) as db:
                try:
                    action(db)
                except RestTrainingConflictError:
                    return False
                return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            mark_rest = pool.submit(
                save, lambda db: set_rest_today(db, 1, self.TUESDAY)
            )
            confirm = pool.submit(
                save, lambda db: set_training_attendance(db, 1, self.TUESDAY, True)
            )
            self.assertEqual({mark_rest.result(), confirm.result()}, {True, False})
        state = progress(self.db, 1, self.TUESDAY)
        self.assertNotEqual(state["is_rest_day"], state["training_attended"])
