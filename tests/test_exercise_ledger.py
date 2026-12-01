import json
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from psycopg.conninfo import make_conninfo

from bot.ledger import complete, connect, initialize, progress, ranking, set_goal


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
            json.loads(payload)["text"], "Засчитано приседаний по оценке: 12."
        )
