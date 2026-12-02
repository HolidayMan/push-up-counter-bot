import json
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from psycopg.conninfo import make_conninfo

from bot.ledger import (
    complete,
    connect,
    delete_own_set,
    initialize,
    progress,
    ranking,
    reserve_bytes,
    set_goal,
)


class ExerciseLedgerTest(unittest.TestCase):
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

    def queue(self, mid, uid, day):
        return self.db.execute(
            """INSERT INTO sets(mid,uid,day,file_id,sent,received_at,submitted_by,origin_kind)
               VALUES (%s,%s,%s,%s,0,0,%s,'direct') RETURNING *""",
            (mid, uid, day, str(mid), uid),
        ).fetchone()

    def test_delete_own_set_removes_both_exercise_credits_and_keeps_replay_guard(self):
        day = "2026-03-28"
        for mid, exercise in ((1, "pushup"), (2, "squat")):
            job = self.queue(mid, 1, day)
            complete(
                self.db,
                job,
                {"status": "counted", "exercise": exercise, "count": 12},
                -42,
            )
            self.assertFalse(delete_own_set(self.db, -42, 2, mid))
            self.assertEqual(progress(self.db, 1, day, exercise)["total"], 12)
            self.assertTrue(delete_own_set(self.db, -42, 1, mid))
            self.assertFalse(delete_own_set(self.db, -42, 1, mid))
            self.assertEqual(progress(self.db, 1, day, exercise)["total"], 0)
            self.assertIsNotNone(
                self.db.execute(
                    "SELECT key FROM seen WHERE key=%s", (f"m:-42:{mid}",)
                ).fetchone()
            )
        self.assertEqual(self.db.execute("SELECT * FROM outbox").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT * FROM squat_credits").fetchall(), [])

    def test_delete_pending_set_cancels_worker_and_releases_media_guards(self):
        day = "2026-03-28"
        job = self.queue(1, 1, day)
        self.db.execute("UPDATE sets SET file_unique_id='media' WHERE mid=1")
        self.assertIsNone(reserve_bytes(self.db, job, "digest"))
        self.assertTrue(delete_own_set(self.db, -42, 1, 1))
        self.assertEqual(reserve_bytes(self.db, job, "digest"), {"status": "cancelled"})
        for attempts in (0, 2):
            for result in (
                {"status": "error"},
                {"status": "counted", "exercise": "pushup", "count": 10},
                {"status": "estimated", "exercise": "squat", "estimate": 15},
            ):
                complete(self.db, dict(job, attempts=attempts), result, -42)
        self.assertEqual(self.db.execute("SELECT * FROM sets").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT * FROM outbox").fetchall(), [])
        replacement = self.queue(2, 2, day)
        self.db.execute("UPDATE sets SET file_unique_id='media' WHERE mid=2")
        self.assertIsNone(reserve_bytes(self.db, replacement, "digest"))
        complete(self.db, replacement, {"status": "counted", "count": 10}, -42)
        self.assertEqual(progress(self.db, 2, day)["total"], 10)

    def test_delete_rolls_back_all_changes_on_failure(self):
        job = self.queue(1, 1, "2026-03-28")
        complete(
            self.db, job, {"status": "counted", "exercise": "squat", "count": 8}, -42
        )
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.assertTrue(delete_own_set(self.db, -42, 1, 1))
                raise RuntimeError("rollback")
        self.assertEqual(progress(self.db, 1, "2026-03-28", "squat")["total"], 8)
        self.assertEqual(
            self.db.execute("SELECT count(*) AS n FROM outbox").fetchone()["n"], 1
        )
        self.assertEqual(self.db.execute("SELECT * FROM seen").fetchall(), [])

    def test_delete_serializes_with_inflight_completion(self):
        job = self.queue(1, 1, "2026-03-28")

        def delete():
            with connect(self.dsn) as db:
                return delete_own_set(db, -42, 1, 1)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.db.transaction():
                self.db.execute("SELECT mid FROM sets WHERE mid=1 FOR UPDATE")
                deletion = pool.submit(delete)
                complete(
                    self.db,
                    job,
                    {"status": "counted", "exercise": "squat", "count": 8},
                    -42,
                )
            self.assertTrue(deletion.result(timeout=5))
        self.assertEqual(self.db.execute("SELECT * FROM sets").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT * FROM squat_credits").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT * FROM outbox").fetchall(), [])

    def test_goal_replacement_preserves_debt_by_exercise(self):
        first = "2026-03-28"
        second = "2026-03-29"
        third = "2026-03-30"
        self.assertEqual(set_goal(self.db, 1, first, 20), first)
        self.assertEqual(set_goal(self.db, 1, first, 30, "squat"), first)
        self.assertEqual(set_goal(self.db, 1, first, 40, "squat"), second)
        self.assertEqual(set_goal(self.db, 1, first, 0), second)
        complete(
            self.db,
            self.queue(1, 1, second),
            {"status": "counted", "exercise": "squat", "count": 60},
            -42,
        )
        self.assertEqual(progress(self.db, 1, first)["target"], 20)
        self.assertEqual(progress(self.db, 1, first, "squat")["target"], 30)
        pushups = progress(self.db, 1, third)
        squats = progress(self.db, 1, third, "squat")
        self.assertTrue(pushups["goal_configured"])
        self.assertFalse(progress(self.db, 2, third)["goal_configured"])
        self.assertEqual(
            (pushups["target"], pushups["total"], pushups["debt"]), (0, 0, 20)
        )
        self.assertEqual(
            (squats["target"], squats["total"], squats["debt"]), (40, 60, 10)
        )

    def test_rankings_and_retried_estimate_remain_rollback_compatible(self):
        first = "2026-03-28"
        second = "2026-03-29"
        self.queue(1, 1, first)
        self.db.execute("UPDATE sets SET status='counted',reps=25 WHERE mid=1")
        self.db.execute("INSERT INTO goals VALUES(1,%s,100)", (first,))
        initialize(self.db)
        self.assertEqual(progress(self.db, 1, second)["debt"], 75)
        self.assertEqual(progress(self.db, 1, second, "squat")["total"], 0)
        estimate = self.queue(2, 1, first)
        self.queue(3, 2, second)
        complete(
            self.db,
            self.db.execute("SELECT * FROM sets WHERE mid=3").fetchone(),
            {"status": "counted", "exercise": "squat", "count": 8},
            -42,
        )

        def credit_estimate():
            with connect(self.dsn) as db:
                complete(
                    db,
                    estimate,
                    {"status": "estimated", "exercise": "squat", "estimate": 12},
                    -42,
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            for attempt in (pool.submit(credit_estimate), pool.submit(credit_estimate)):
                attempt.result()
        self.assertEqual(
            [row["uid"] for row in ranking(self.db, second, 0, exercise="squat")],
            [1, 2],
        )
        self.assertEqual(
            [
                row["uid"]
                for row in ranking(self.db, second, 0, daily=True, exercise="squat")
            ],
            [2, 1],
        )
        self.assertEqual(progress(self.db, 1, second, "squat")["total"], 12)
        self.assertEqual(progress(self.db, 1, second)["total"], 25)
        legacy = self.db.execute(
            "SELECT reps FROM sets WHERE status='counted'"
        ).fetchall()
        self.assertEqual(legacy, [{"reps": 25}])
        payload = self.db.execute(
            "SELECT payload FROM outbox WHERE status_for=2"
        ).fetchone()["payload"]
        self.assertEqual(
            json.loads(payload)["text"],
            "Засчитано приседаний: 12. Количество приблизительное. Чтобы исправить, ответьте числом.",
        )
