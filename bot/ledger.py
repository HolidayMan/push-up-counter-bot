"""Transactional input, work queue and per-participant daily balances."""

import json
import time
from datetime import date, timedelta
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

GOAL_TABLES = {"pushup": "goals", "squat": "squat_goals"}
WEEKLY_REST_LIMIT = 2


class RestQuotaError(ValueError):
    """The proposed rest days would exceed the weekly allowance."""


def connect(dsn=""):
    return psycopg.connect(dsn, autocommit=True, row_factory=dict_row)


def initialize(db):
    with db.transaction():
        db.execute(Path(__file__).with_name("schema.sql").read_text())


def remember(db, key, value):
    db.execute(
        "INSERT INTO meta VALUES (%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def meta(db, key, default=""):
    row = db.execute("SELECT value FROM meta WHERE key=%s", (key,)).fetchone()
    return row["value"] if row else default


def progress(db, uid, day, exercise="pushup"):
    return group_progress(db, [uid], day, exercise)[uid]


def group_progress(db, uids, day, exercise="pushup"):
    table = sql.Identifier(GOAL_TABLES[exercise])
    history = {
        uid: {"goal": {}, "reps": {}, "schedule": {}, "rest": {}} for uid in uids
    }
    for row in db.execute(
        sql.SQL(
            """SELECT uid,day,'goal' AS kind,target AS amount,NULL::smallint[] AS weekdays
               FROM {} WHERE uid=ANY(%s) AND day<=%s
               UNION ALL
               SELECT uid,day,'reps',SUM(reps),NULL FROM credited_sets
               WHERE uid=ANY(%s) AND day<=%s AND exercise=%s GROUP BY uid,day
               UNION ALL
               SELECT uid,day,'schedule',NULL,weekdays FROM rest_schedules
               WHERE uid=ANY(%s) AND day<=%s
               UNION ALL
               SELECT uid,day,'rest',NULL,NULL FROM rest_days WHERE uid=ANY(%s) AND day<=%s"""
        ).format(table),
        (uids, day, uids, day, exercise, uids, day, uids, day),
    ):
        kind = row["kind"]
        history[row["uid"]][kind][row["day"]] = (
            row["weekdays"] if kind == "schedule" else row["amount"]
        )
    return {
        uid: _balance(data["goal"], data["reps"], day, data["schedule"], data["rest"])
        for uid, data in history.items()
    }


def ranking(db, day, page, *, daily=False, exercise="pushup"):
    score_day = sql.SQL("s.day = %s" if daily else "s.day <= %s")
    return db.execute(
        sql.SQL(
            """SELECT p.uid,p.name,COALESCE(SUM(s.reps),0) AS score
               FROM people p LEFT JOIN credited_sets s
                 ON p.uid=s.uid AND s.exercise=%s AND {}
               GROUP BY p.uid ORDER BY score DESC,p.name,p.uid LIMIT 16 OFFSET %s"""
        ).format(score_day),
        (exercise, day, page * 15),
    ).fetchall()


def _training_days_after(last, end, weekdays):
    """Count training days strictly between two event dates."""
    days = max(0, (end - last).days - 1)
    if not weekdays:
        return days
    weeks, remainder = divmod(days, 7)
    return weeks * (7 - len(weekdays)) + sum(
        (last.weekday() + offset) % 7 not in weekdays
        for offset in range(1, remainder + 1)
    )


def _balance(goals, reps, day, schedules, rest_days):
    today = reps.get(day, 0)
    configured = balance = 0
    weekdays = ()
    # With no goal, only today's rest status is relevant to the balance.
    start = min(goals, default=day)
    initial_schedule = max((key for key in schedules if key <= start), default=None)
    if initial_schedule:
        weekdays = schedules[initial_schedule]
    last = date.fromisoformat(start)
    events = {day, *goals, *reps, *schedules, *rest_days}
    for key in sorted(key for key in events if key >= start):
        current = date.fromisoformat(key)
        balance += _training_days_after(last, current, weekdays) * configured
        weekdays = schedules.get(key, weekdays)
        configured = goals.get(key, configured)
        is_rest_day = key in rest_days or current.weekday() in weekdays
        target = 0 if is_rest_day else configured
        if key == day:
            break
        balance = max(0, balance + target - reps.get(key, 0))
        last = current
    return dict(
        today=today,
        target=target,
        configured_target=configured,
        goal_configured=bool(goals),
        is_rest_day=is_rest_day,
        total=sum(reps.values()),
        remaining=max(0, target - today),
        debt=max(0, balance - max(0, today - target)),
    )


def _rest_history(db, uid, today):
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    tomorrow = today + timedelta(days=1)
    # Include the latest schedule before this week and any change during it.
    rows = db.execute(
        """(SELECT day,weekdays FROM rest_schedules WHERE uid=%s AND day<%s
            ORDER BY day DESC LIMIT 1)
           UNION ALL
           SELECT day,weekdays FROM rest_schedules WHERE uid=%s AND day BETWEEN %s AND %s
           UNION ALL
           SELECT day,NULL FROM rest_days WHERE uid=%s AND day BETWEEN %s AND %s""",
        (
            uid,
            monday.isoformat(),
            uid,
            monday.isoformat(),
            tomorrow.isoformat(),
            uid,
            monday.isoformat(),
            sunday.isoformat(),
        ),
    )
    schedules, single_days = {}, set()
    for row in rows:
        day = date.fromisoformat(row["day"])
        if row["weekdays"] is None:
            single_days.add(day)
        else:
            schedules[day] = row["weekdays"]
    return schedules, single_days


def _weekly_rest(day, schedules, single_days):
    monday = day - timedelta(days=day.weekday())
    result = set()
    for offset in range(7):
        current = monday + timedelta(days=offset)
        schedule = max((key for key in schedules if key <= current), default=None)
        if current in single_days or offset in schedules.get(schedule, ()):
            result.add(current)
    return result


def _rest_state(today, schedules, single_days):
    effective = max(schedules, default=None)
    week = _weekly_rest(today, schedules, single_days)
    return {
        "weekdays": list(schedules.get(effective, ())),
        "effective_day": effective.isoformat() if effective else None,
        "is_rest_day": today in week,
        "rest_today": today in single_days,
        "week_used": len(week),
        "week_limit": WEEKLY_REST_LIMIT,
        "can_rest_today": today not in week and len(week) < WEEKLY_REST_LIMIT,
    }


def rest_state(db, uid, day):
    today = date.fromisoformat(day)
    return _rest_state(today, *_rest_history(db, uid, today))


def set_rest_weekdays(db, uid, day, weekdays):
    if any(type(value) is not int or value not in range(7) for value in weekdays):
        raise ValueError("Rest weekdays must be integers from 0 to 6")
    weekdays = sorted(set(weekdays))
    if len(weekdays) > WEEKLY_REST_LIMIT:
        raise RestQuotaError("Too many rest days this week")
    today = date.fromisoformat(day)
    effective = today + timedelta(days=1)
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        schedules, single_days = _rest_history(db, uid, today)
        if weekdays != schedules.get(max(schedules, default=None), []):
            schedules[effective] = weekdays
            if len(_weekly_rest(effective, schedules, single_days)) > WEEKLY_REST_LIMIT:
                raise RestQuotaError("Too many rest days this week")
            db.execute(
                """INSERT INTO rest_schedules (uid,day,weekdays) VALUES (%s,%s,%s)
                   ON CONFLICT(uid,day) DO UPDATE SET weekdays=excluded.weekdays""",
                (uid, effective.isoformat(), weekdays),
            )
        return _rest_state(today, schedules, single_days)


def set_rest_today(db, uid, day):
    today = date.fromisoformat(day)
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        schedules, single_days = _rest_history(db, uid, today)
        single_days.add(today)
        if len(_weekly_rest(today, schedules, single_days)) > WEEKLY_REST_LIMIT:
            raise RestQuotaError("Too many rest days this week")
        db.execute(
            "INSERT INTO rest_days (uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (uid, day),
        )
        return _rest_state(today, schedules, single_days)


def set_goal(db, uid, day, target, exercise="pushup"):
    table = sql.Identifier(GOAL_TABLES[exercise])
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        existing = db.execute(
            sql.SQL("SELECT 1 FROM {} WHERE uid=%s AND day<=%s LIMIT 1").format(table),
            (uid, day),
        ).fetchone()
        effective = (
            (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            if existing
            else day
        )
        db.execute(
            sql.SQL(
                """INSERT INTO {} (uid,day,target) VALUES(%s,%s,%s)
                   ON CONFLICT(uid,day) DO UPDATE SET target=excluded.target"""
            ).format(table),
            (uid, effective, target),
        )
    return effective


def post(db, chat, text, *, buttons=None, reply=None, topic=None, track_status=False):
    data = {"chat_id": chat, "text": text}
    if buttons:
        data["reply_markup"] = {"inline_keyboard": buttons}
    if reply:
        data["reply_parameters"] = {
            "message_id": reply,
            "allow_sending_without_reply": True,
        }
    if topic:
        data["message_thread_id"] = topic
    db.execute(
        """INSERT INTO outbox(payload,status_for) VALUES (%s,%s)
           ON CONFLICT(status_for) DO UPDATE SET payload=excluded.payload, failed=0""",
        (json.dumps(data), reply if track_status else None),
    )


def reserve_bytes(db, job, digest):
    """Claim the downloaded bytes before inference, including after a worker restart."""
    try:
        with db.transaction():
            db.execute(
                "UPDATE sets SET sha256=%s WHERE mid=%s AND status='queued'",
                (digest, job["mid"]),
            )
    except psycopg.errors.UniqueViolation:
        return {"status": "duplicate"}
    return None


def complete(db, job, result, chat):
    status = result.get("status")
    reps = result.get("count")
    estimate = result.get("estimate")
    if status == "error" and job["attempts"] >= 2 and job["estimate"] is not None:
        # A previously measured set still has an estimate if its old file cannot be retrieved.
        result = json.loads(job["detail"] or "{}")
        estimate = job["estimate"]
        status = "estimated"
    if status == "estimated":
        reps = estimate
    exercise = result.get("exercise", "pushup")
    if status in {"counted", "estimated"} and (
        type(reps) is not int or reps < 0 or exercise not in ("pushup", "squat")
    ):
        status = "error"
    if status not in {
        "counted",
        "estimated",
        "unresolved",
        "error",
        "duplicate",
    }:
        status = "error"
    credited = status in {"counted", "estimated"}
    squat_credit = credited and exercise == "squat"
    stored_status = status
    if squat_credit:
        stored_status = "unresolved"
    elif credited:
        stored_status = "counted"
    with db.transaction():
        if status == "error" and job["attempts"] < 2:
            db.execute(
                "UPDATE sets SET attempts=attempts+1,ready=%s WHERE mid=%s AND status='queued'",
                (time.time() + 30 * (job["attempts"] + 1), job["mid"]),
            )
            return
        saved = db.execute(
            """UPDATE sets SET status=%s,reps=%s,estimate=%s,detail=%s,attempts=attempts+1
                              WHERE mid=%s AND status='queued'""",
            (
                stored_status,
                reps if credited and not squat_credit else None,
                estimate if status == "estimated" and not squat_credit else None,
                json.dumps(
                    {
                        k: result[k]
                        for k in (
                            "exercise",
                            "exercise_variant",
                            "end_times_s",
                            "quorum",
                            "reason",
                            "sample_counts",
                            "method",
                        )
                        if k in result
                    }
                ),
                job["mid"],
            ),
        )
        if saved.rowcount:
            if squat_credit:
                db.execute(
                    "INSERT INTO squat_credits (mid,reps,estimated) VALUES(%s,%s,%s)",
                    (job["mid"], reps, status == "estimated"),
                )
            exercise_label = "приседаний" if squat_credit else "отжиманий"
            estimate_label = " приседаний" if squat_credit else ""
            label = {
                "counted": f"Засчитано {exercise_label}: {reps}.",
                "error": "Не удалось обработать видео.",
                "duplicate": "Этот ролик уже принят. Повторного начисления нет.",
                "estimated": f"Засчитано{estimate_label} по оценке: {reps}.",
                "unresolved": "Уверенно посчитать повторы не удалось. В зачёт ничего не добавлено.",
            }[status]
            if job["origin_kind"] == "forward" and credited:
                name = db.execute(
                    "SELECT name FROM people WHERE uid=%s", (job["uid"],)
                ).fetchone()["name"]
                label += f" Участник: {name}."
            post(
                db, chat, label, reply=job["mid"], topic=job["topic"], track_status=True
            )
