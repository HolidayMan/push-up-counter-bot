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


class RestTrainingConflictError(ValueError):
    """Recurring weekdays overlap, or today already has a conflicting action."""


class TrainingAttendanceError(ValueError):
    """Training can only be confirmed on a scheduled training day."""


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


def quiet_mode_enabled(db):
    return meta(db, "quiet_mode", "1") == "1"


def set_quiet_mode(db, enabled):
    remember(db, "quiet_mode", int(enabled))


def progress(db, uid, day, exercise="pushup"):
    return group_progress(db, [uid], day, exercise)[uid]


def group_progress(db, uids, day, exercise="pushup"):
    table = sql.Identifier(GOAL_TABLES[exercise])
    kinds = (
        "goal",
        "reps",
        "rest_schedule",
        "rest",
        "training_schedule",
        "attended",
        "rest_excluded",
        "skipped",
    )
    history = {uid: {kind: {} for kind in kinds} for uid in uids}
    for row in db.execute(
        sql.SQL(
            """SELECT uid,day,'goal' AS kind,target AS amount,NULL::smallint[] AS weekdays
               FROM {} WHERE uid=ANY(%s) AND day<=%s
               UNION ALL
               SELECT uid,day,'reps',SUM(reps),NULL FROM credited_sets
               WHERE uid=ANY(%s) AND day<=%s AND exercise=%s GROUP BY uid,day
               UNION ALL
               SELECT uid,day,'rest_schedule',NULL,weekdays FROM rest_schedules
               WHERE uid=ANY(%s) AND day<=%s
               UNION ALL
               SELECT uid,day,'rest',NULL,NULL FROM rest_days WHERE uid=ANY(%s) AND day<=%s
               UNION ALL
               (SELECT DISTINCT ON (uid) uid,day,'training_schedule',NULL,weekdays
                FROM training_schedules WHERE uid=ANY(%s) AND day<=%s ORDER BY uid,day DESC)
               UNION ALL
               SELECT uid,day,'attended',NULL,NULL FROM training_attendance
               WHERE uid=ANY(%s) AND day<=%s
               UNION ALL SELECT uid,day,'rest_excluded',NULL,NULL FROM rest_day_exclusions
               WHERE uid=ANY(%s) AND day<=%s
               UNION ALL SELECT uid,day,'skipped',NULL,NULL FROM training_skips
               WHERE uid=ANY(%s) AND day<=%s"""
        ).format(table),
        (
            uids,
            day,
            uids,
            day,
            exercise,
            uids,
            day,
            uids,
            day,
            uids,
            day,
            uids,
            day,
            uids,
            day,
            uids,
            day,
        ),
    ):
        kind = row["kind"]
        history[row["uid"]][kind][row["day"]] = (
            row["weekdays"] if kind.endswith("_schedule") else row["amount"]
        )
    return {
        uid: _balance(
            data["goal"],
            data["reps"],
            day,
            data["rest_schedule"],
            data["rest"],
            data["training_schedule"],
            data["attended"],
            data["rest_excluded"],
            data["skipped"],
        )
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


def _days_without_recurring_rest(last, end, weekdays):
    """Count days with a target strictly between two event dates."""
    days = max(0, (end - last).days - 1)
    if not weekdays:
        return days
    weeks, remainder = divmod(days, 7)
    return weeks * (7 - len(weekdays)) + sum(
        (last.weekday() + offset) % 7 not in weekdays
        for offset in range(1, remainder + 1)
    )


def _balance(
    goals,
    reps,
    day,
    schedules,
    rest_days,
    training,
    attendance,
    excluded=(),
    skipped=(),
):
    today = reps.get(day, 0)
    configured = balance = 0
    weekdays = ()
    # Without a goal, start at today to report status and credited reps.
    start = min(goals, default=day)
    initial_schedule = max((key for key in schedules if key <= start), default=None)
    if initial_schedule:
        weekdays = schedules[initial_schedule]
    last = date.fromisoformat(start)
    events = {day, *goals, *reps, *schedules, *rest_days, *attendance, *excluded}
    for key in sorted(key for key in events if key >= start):
        current = date.fromisoformat(key)
        balance += _days_without_recurring_rest(last, current, weekdays) * configured
        weekdays = schedules.get(key, weekdays)
        configured = goals.get(key, configured)
        is_rest_day = key not in excluded and (
            key in rest_days or current.weekday() in weekdays
        )
        target = 0 if is_rest_day else configured
        if key == day:
            break
        shortfall = target - reps.get(key, 0)
        if key in attendance and key not in skipped and not is_rest_day:
            shortfall = min(0, shortfall)
        balance = max(0, balance + shortfall)
        last = current
    training_attended = day in attendance and day not in skipped and not is_rest_day
    return dict(
        today=today,
        target=target,
        configured_target=configured,
        goal_configured=bool(goals),
        is_rest_day=is_rest_day,
        is_training_day=current.weekday() in next(iter(training.values()), ())
        and day not in skipped,
        training_skipped=day in skipped,
        training_attended=training_attended,
        total=sum(reps.values()),
        remaining=0 if training_attended else max(0, target - today),
        opening_debt=balance,
        debt=max(0, balance - max(0, today - target)),
    )


def _rest_history(db, uid, today):
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    # Include every effective schedule in the week, including later changes during downtime.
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
            max(sunday, today + timedelta(days=1)).isoformat(),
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
    excluded = {
        date.fromisoformat(row["day"])
        for row in db.execute(
            "SELECT day FROM rest_day_exclusions WHERE uid=%s AND day BETWEEN %s AND %s",
            (
                uid,
                monday.isoformat(),
                max(sunday, today + timedelta(days=1)).isoformat(),
            ),
        )
    }
    return schedules, single_days, excluded


def _weekly_rest(day, schedules, single_days, excluded=()):
    monday = day - timedelta(days=day.weekday())
    result = set()
    for offset in range(7):
        current = monday + timedelta(days=offset)
        schedule = max((key for key in schedules if key <= current), default=None)
        if current not in excluded and (
            current in single_days or offset in schedules.get(schedule, ())
        ):
            result.add(current)
    return result


def _rest_state(today, schedules, single_days, excluded, attended):
    effective = max(schedules, default=None)
    week = _weekly_rest(today, schedules, single_days, excluded)
    return {
        "weekdays": list(schedules.get(effective, ())),
        "effective_day": effective.isoformat() if effective else None,
        "is_rest_day": today in week,
        "rest_today": today in single_days and today not in excluded,
        "week_days": sorted(day.isoformat() for day in week),
        "movable_days": sorted(day.isoformat() for day in week if day >= today),
        "week_used": len(week),
        "week_limit": WEEKLY_REST_LIMIT,
        "can_rest_today": (
            not attended and today not in week and len(week) < WEEKLY_REST_LIMIT
        ),
    }


def rest_state(db, uid, day):
    today = date.fromisoformat(day)
    state = _rest_state(
        today, *_rest_history(db, uid, today), _has_training_attendance(db, uid, day)
    )
    attended = {
        row["day"]
        for row in db.execute(
            "SELECT day FROM training_attendance WHERE uid=%s AND day BETWEEN %s AND %s",
            (uid, day, (today + timedelta(days=6 - today.weekday())).isoformat()),
        )
    }
    state["destination_days"] = [
        value
        for offset in range(7 - today.weekday())
        if (value := (today + timedelta(days=offset)).isoformat())
        not in state["week_days"]
        and value not in attended
    ]
    return state


def _normalize_weekdays(weekdays):
    values = list(weekdays)
    if any(type(value) is not int or value not in range(7) for value in values):
        raise ValueError("Weekdays must be integers from 0 to 6")
    return sorted(set(values))


def _weekday_schedule(db, table, uid, day):
    return db.execute(
        sql.SQL(
            "SELECT day,weekdays FROM {} WHERE uid=%s AND day<=%s ORDER BY day DESC LIMIT 1"
        ).format(sql.Identifier(table)),
        (uid, day),
    ).fetchone() or {"day": None, "weekdays": []}


def _save_weekday_schedule(db, table, uid, day, weekdays):
    db.execute(
        sql.SQL(
            """INSERT INTO {} (uid,day,weekdays) VALUES (%s,%s,%s)
               ON CONFLICT(uid,day) DO UPDATE SET weekdays=excluded.weekdays"""
        ).format(sql.Identifier(table)),
        (uid, day, weekdays),
    )


def _require_distinct_weekdays(db, other_table, uid, effective, weekdays):
    other = _weekday_schedule(db, other_table, uid, effective)
    if set(weekdays).intersection(other["weekdays"]):
        raise RestTrainingConflictError("Recurring rest and training weekdays overlap")


def set_rest_weekdays(db, uid, day, weekdays):
    weekdays = _normalize_weekdays(weekdays)
    if len(weekdays) > WEEKLY_REST_LIMIT:
        raise RestQuotaError("Too many rest days this week")
    today = date.fromisoformat(day)
    effective = today + timedelta(days=1)
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        schedules, single_days, excluded = _rest_history(db, uid, today)
        if weekdays != schedules.get(max(schedules, default=None), []):
            _require_distinct_weekdays(
                db, "training_schedules", uid, effective.isoformat(), weekdays
            )
            schedules[effective] = weekdays
            if (
                len(_weekly_rest(effective, schedules, single_days, excluded))
                > WEEKLY_REST_LIMIT
            ):
                raise RestQuotaError("Too many rest days this week")
            _save_weekday_schedule(
                db, "rest_schedules", uid, effective.isoformat(), weekdays
            )
        return rest_state(db, uid, day)


def _release_completed_rest(db, uid, day, states):
    if not any(s["configured_target"] for s in states) or any(
        s["opening_debt"] or s["today"] < s["configured_target"] for s in states
    ):
        return
    db.execute(
        "INSERT INTO rest_day_exclusions(uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (uid, day),
    )


def reconcile_completed_rest(db, uid, day):
    """Apply a one-date exception under the caller's participant lock."""
    today = date.fromisoformat(day)
    if today in _weekly_rest(today, *_rest_history(db, uid, today)):
        states = [progress(db, uid, day, exercise) for exercise in GOAL_TABLES]
        _release_completed_rest(db, uid, day, states)


def set_rest_today(db, uid, day):
    today = date.fromisoformat(day)
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        if _has_training_attendance(db, uid, day):
            raise RestTrainingConflictError("Training attendance is already confirmed")
        schedules, single_days, excluded = _rest_history(db, uid, today)
        single_days.add(today)
        excluded.discard(today)
        if (
            len(_weekly_rest(today, schedules, single_days, excluded))
            > WEEKLY_REST_LIMIT
        ):
            raise RestQuotaError("Too many rest days this week")
        db.execute(
            "INSERT INTO rest_days (uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (uid, day),
        )
        db.execute(
            "DELETE FROM rest_day_exclusions WHERE uid=%s AND day=%s", (uid, day)
        )
        reconcile_completed_rest(db, uid, day)
        return rest_state(db, uid, day)


def _move_rest(db, uid, source, destination):
    db.execute(
        "INSERT INTO rest_day_exclusions(uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (uid, source.isoformat()),
    )
    db.execute(
        "DELETE FROM rest_days WHERE uid=%s AND day=%s", (uid, source.isoformat())
    )
    db.execute(
        "DELETE FROM rest_day_exclusions WHERE uid=%s AND day=%s",
        (uid, destination.isoformat()),
    )
    db.execute(
        "INSERT INTO rest_days(uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (uid, destination.isoformat()),
    )


def reschedule_rest(db, uid, day, from_day, to_day):
    today, source, destination = map(date.fromisoformat, (day, from_day, to_day))
    monday = today - timedelta(days=today.weekday())
    if any(
        value < today or value - timedelta(days=value.weekday()) != monday
        for value in (source, destination)
    ):
        raise ValueError(
            "Rest moves must stay in the current week and cannot change past dates"
        )
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        schedules, singles, excluded = _rest_history(db, uid, today)
        week = _weekly_rest(today, schedules, singles, excluded)
        if source not in week:
            if source in excluded and (destination in week or destination in singles):
                return rest_state(db, uid, day)
            raise ValueError("Source is not an effective rest day")
        if source == destination:
            return rest_state(db, uid, day)
        if destination in week:
            raise ValueError("Destination is already a rest day")
        if _has_training_attendance(db, uid, to_day):
            raise RestTrainingConflictError("Training attendance is already confirmed")
        _move_rest(db, uid, source, destination)
        reconcile_completed_rest(db, uid, to_day)
        return rest_state(db, uid, day)


def grant_automatic_rest(db, day):
    """Use spare weekly rest on closed missed days, starting at feature activation.

    Materialized rest uses the ordinary ledger everywhere and survives restarts.
    The watermark deliberately leaves pre-activation obligations unchanged.
    """
    today = date.fromisoformat(day)
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(84039262)")
        started = meta(db, "automatic_rest_next_day")
        if not started:
            remember(db, "automatic_rest_next_day", day)
            return 0
        current = date.fromisoformat(started)
        if current >= today:
            return 0
        uids = [
            row["uid"]
            for row in db.execute(
                "SELECT uid FROM people ORDER BY uid FOR NO KEY UPDATE"
            )
        ]
        pending = {
            (row["uid"], row["day"])
            for row in db.execute(
                "SELECT DISTINCT uid,day FROM sets WHERE status='queued' AND day BETWEEN %s AND %s",
                (started, (today - timedelta(days=1)).isoformat()),
            )
        }
        next_day = min((key for _, key in pending), default=day)
        granted = 0
        while current < today:
            key = current.isoformat()
            balances = {
                exercise: group_progress(db, uids, key, exercise)
                for exercise in GOAL_TABLES
            }
            for uid in uids:
                if any(
                    person == uid
                    and queued_day <= key
                    and date.fromisoformat(queued_day)
                    >= current - timedelta(days=current.weekday())
                    for person, queued_day in pending
                ):
                    continue
                states = [balances[exercise][uid] for exercise in GOAL_TABLES]
                if states[0]["is_rest_day"]:
                    _release_completed_rest(db, uid, key, states)
                    continue
                if any(
                    state["is_training_day"] or state["training_attended"]
                    for state in states
                ) or not any(state["remaining"] > 0 for state in states):
                    continue
                schedules, single_days, excluded = _rest_history(db, uid, current)
                week = _weekly_rest(current, schedules, single_days, excluded)
                candidates = sorted(value for value in week if value >= today)
                if candidates:
                    _move_rest(db, uid, candidates[0], current)
                    granted += 1
                    continue
                if len(week) >= WEEKLY_REST_LIMIT:
                    continue
                db.execute(
                    "DELETE FROM rest_day_exclusions WHERE uid=%s AND day=%s",
                    (uid, key),
                )
                db.execute(
                    "INSERT INTO rest_days(uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (uid, key),
                )
                granted += 1
            current += timedelta(days=1)
        remember(db, "automatic_rest_next_day", next_day)
        return granted


def _has_training_attendance(db, uid, day):
    return (
        db.execute(
            "SELECT 1 FROM training_attendance WHERE uid=%s AND day=%s", (uid, day)
        ).fetchone()
        is not None
    )


def training_state(db, uid, day):
    today = date.fromisoformat(day)
    tomorrow = (today + timedelta(days=1)).isoformat()
    latest = _weekday_schedule(db, "training_schedules", uid, tomorrow)
    current = (
        _weekday_schedule(db, "training_schedules", uid, day)
        if latest["day"] == tomorrow
        else latest
    )
    is_training_day = today.weekday() in current["weekdays"]
    is_rest_day = today in _weekly_rest(today, *_rest_history(db, uid, today))
    skipped = (
        db.execute(
            "SELECT 1 FROM training_skips WHERE uid=%s AND day=%s", (uid, day)
        ).fetchone()
        is not None
    )
    attended = (
        _has_training_attendance(db, uid, day) and not is_rest_day and not skipped
    )
    return {
        "weekdays": latest["weekdays"],
        "effective_day": latest["day"],
        "is_training_day": is_training_day,
        "training_attended": attended,
        "training_skipped": skipped,
        "can_confirm_training": is_training_day and not is_rest_day and not attended,
    }


def set_training_weekdays(db, uid, day, weekdays):
    weekdays = _normalize_weekdays(weekdays)
    effective = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        latest = _weekday_schedule(db, "training_schedules", uid, effective)
        if weekdays != latest["weekdays"]:
            _require_distinct_weekdays(db, "rest_schedules", uid, effective, weekdays)
            _save_weekday_schedule(db, "training_schedules", uid, effective, weekdays)
        return training_state(db, uid, day)


def set_training_skip(db, uid, day, skipped):
    if type(skipped) is not bool:
        raise ValueError("Skipped must be a boolean")
    today = date.fromisoformat(day)
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        if skipped:
            schedule = _weekday_schedule(db, "training_schedules", uid, day)
            if today.weekday() not in schedule["weekdays"]:
                raise TrainingAttendanceError("Today is not a scheduled training day")
            if today in _weekly_rest(today, *_rest_history(db, uid, today)):
                raise RestTrainingConflictError("Today is a rest day")
            db.execute(
                "DELETE FROM training_attendance WHERE uid=%s AND day=%s", (uid, day)
            )
            db.execute(
                "INSERT INTO training_skips(uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (uid, day),
            )
        else:
            db.execute("DELETE FROM training_skips WHERE uid=%s AND day=%s", (uid, day))
        return training_state(db, uid, day)


def set_training_attendance(db, uid, day, attended):
    if type(attended) is not bool:
        raise ValueError("Attendance must be a boolean")
    today = date.fromisoformat(day)
    with db.transaction():
        db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
        if attended:
            if today in _weekly_rest(today, *_rest_history(db, uid, today)):
                raise RestTrainingConflictError("Today is a rest day")
            current = _weekday_schedule(db, "training_schedules", uid, day)
            if today.weekday() not in current["weekdays"]:
                raise TrainingAttendanceError("Today is not a scheduled training day")
            db.execute("DELETE FROM training_skips WHERE uid=%s AND day=%s", (uid, day))
            db.execute(
                "INSERT INTO training_attendance (uid,day) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (uid, day),
            )
        else:
            db.execute(
                "DELETE FROM training_attendance WHERE uid=%s AND day=%s", (uid, day)
            )
        return training_state(db, uid, day)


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


def post(
    db,
    chat,
    text,
    *,
    buttons=None,
    reply=None,
    topic=None,
    track_status=False,
    react=False,
):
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
        """INSERT INTO outbox(payload,status_for,react) VALUES (%s,%s,%s)
           ON CONFLICT(status_for) DO UPDATE SET payload=excluded.payload, react=excluded.react, failed=0""",
        (json.dumps(data), reply if track_status else None, react),
    )


def reserve_bytes(db, job, digest):
    """Claim the downloaded bytes before inference, including after a worker restart."""
    try:
        with db.transaction():
            saved = db.execute(
                "UPDATE sets SET sha256=%s WHERE mid=%s AND status='queued'",
                (digest, job["mid"]),
            )
            if not saved.rowcount:
                return {"status": "cancelled"}
    except psycopg.errors.UniqueViolation:
        return {"status": "duplicate"}
    return None


def delete_own_set(db, chat_id, user_id, set_id):
    """Remove an owner's submission while retaining update replay protection."""
    with db.transaction():
        owned = db.execute(
            "SELECT mid FROM sets WHERE mid=%s AND uid=%s FOR UPDATE",
            (set_id, user_id),
        ).fetchone()
        if not owned:
            return False
        # Serialize with completion before removing its credits and pending reply.
        # Workers only update queued rows, so a deleted job cannot be resurrected.
        db.execute(
            "INSERT INTO seen(key) VALUES(%s) ON CONFLICT DO NOTHING",
            (f"m:{chat_id}:{set_id}",),
        )
        db.execute("DELETE FROM outbox WHERE status_for=%s", (set_id,))
        db.execute("DELETE FROM squat_credits WHERE mid=%s", (set_id,))
        db.execute("DELETE FROM sets WHERE mid=%s", (set_id,))
        return True


def correct_estimate(db, chat, status_id, uid, reps, is_admin, reply, topic):
    """Replace the original exercise credit inside the update transaction."""
    row = db.execute(
        """SELECT s.*, c.estimated AS squat_estimated, p.name
           FROM sets s JOIN people p USING(uid) LEFT JOIN squat_credits c USING(mid)
           WHERE s.status_message_id=%s FOR UPDATE OF s""",
        (status_id,),
    ).fetchone()
    if not row:
        return
    detail = json.loads(row["detail"] or "{}")
    squat = row["squat_estimated"] is not None
    if row["status"] != ("unresolved" if squat else "counted"):
        return
    if not (
        row["squat_estimated"]
        or row["estimate"] is not None
        or "corrected_by" in detail
    ):
        return
    if uid != row["uid"] and not (is_admin and is_admin(chat, uid)):
        post(
            db,
            chat,
            "Исправить количество может автор подхода или администратор группы.",
            reply=reply,
            topic=topic,
        )
        return
    detail["corrected_by"] = uid
    db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (row["uid"],))
    if squat:
        db.execute(
            "UPDATE squat_credits SET reps=%s,estimated=false WHERE mid=%s",
            (reps, row["mid"]),
        )
    db.execute(
        """UPDATE sets SET reps=%s, estimate=NULL, detail=%s WHERE mid=%s""",
        (None if squat else reps, json.dumps(detail), row["mid"]),
    )
    reconcile_completed_rest(db, row["uid"], row["day"])
    label = "приседаний" if squat else "отжиманий"
    text = f"Засчитано {label}: {reps}. Исправлено."
    if row["origin_kind"] == "forward":
        text += f" Участник: {row['name']}."
    post(db, chat, text, reply=row["mid"], topic=row["topic"], track_status=True)


def _unresolved_reason(result):
    reason = result.get("reason")
    if reason == "mixed_exercises":
        return "распознавание нашло признаки и отжиманий, и приседаний"
    if reason == "partial_squat_coverage":
        return "по видео удалось распознать только часть приседаний"

    visibility = result.get("visibility") or {}
    if visibility.get("activity_context") == "other_visible_activity" or (
        (result.get("evidence") or {}).get("timeline", {}).get("activity") == "other"
    ):
        return "распознавание определило в кадре другую активность"
    if result.get("method") == "incomplete_visibility" or (
        visibility.get("status") == "classified"
        and visibility.get("coverage") in {"possible_hidden_reps", "indeterminate"}
    ):
        return "движение видно недостаточно хорошо для надёжного подсчёта"

    votes = (result.get("quorum") or {}).get("votes") or {}
    readings = [
        (label, votes[method])
        for method, label in (
            ("pose", "по позе"),
            ("motion", "по движению"),
            ("vision", "при проверке кадров"),
        )
        if type(votes.get(method)) is int and votes[method] >= 0
    ]
    if len({count for _, count in readings}) > 1:
        counts = ", ".join(f"{label} — {count}" for label, count in readings)
        return f"способы подсчёта дали разные результаты ({counts})"
    return "не удалось надёжно распознать упражнение или посчитать повторы"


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
    confirmations = (result.get("quorum") or {}).get("confirmations")
    high_confidence = (
        status == "counted"
        and reps > 0
        and (
            exercise == "pushup"
            and type(confirmations) is int
            and confirmations >= 2
            or exercise == "squat"
            and (
                result.get("bilateral_pose_agreement") is True
                or result.get("pose_motion_agreement") is True
            )
        )
        and not result.get("technical_errors")
    )
    squat_credit = credited and exercise == "squat"
    detail = {
        key: result[key]
        for key in (
            "exercise",
            "exercise_variant",
            "end_times_s",
            "bottom_times_s",
            "classification_source",
            "motion_fallback",
            "bilateral_pose_agreement",
            "pose_motion_agreement",
            "quorum",
            "reason",
            "sample_counts",
            "method",
        )
        if key in result
    }
    if credited:
        detail["count_confidence"] = "high" if high_confidence else "limited"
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
                json.dumps(detail),
                job["mid"],
            ),
        )
        if saved.rowcount:
            if squat_credit:
                db.execute(
                    "INSERT INTO squat_credits (mid,reps,estimated) VALUES(%s,%s,%s)",
                    (job["mid"], reps, status == "estimated"),
                )
            if credited:
                db.execute(
                    "SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE",
                    (job["uid"],),
                )
                reconcile_completed_rest(db, job["uid"], job["day"])
                exercise_label = "приседаний" if squat_credit else "отжиманий"
                label = f"Засчитано {exercise_label}: {reps}."
                if status == "estimated":
                    label += (
                        " Количество приблизительное. Чтобы исправить, ответьте числом."
                    )
            elif status == "unresolved":
                label = f"Подход не засчитан: {_unresolved_reason(result)}."
            elif status == "duplicate":
                label = "Этот ролик уже принят. Повторного начисления нет."
            else:
                reason = result.get("reason")
                if isinstance(reason, str) and reason.startswith("unreadable_video:"):
                    label = "Подход не засчитан: не удалось прочитать видео."
                else:
                    label = "Подход не засчитан: возникла ошибка при обработке видео."
            if job["origin_kind"] == "forward" and credited:
                name = db.execute(
                    "SELECT name FROM people WHERE uid=%s", (job["uid"],)
                ).fetchone()["name"]
                label += f" Участник: {name}."
            post(
                db,
                chat,
                label,
                reply=job["mid"],
                topic=job["topic"],
                track_status=True,
                react=high_confidence and quiet_mode_enabled(db),
            )
