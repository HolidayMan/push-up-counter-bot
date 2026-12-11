"""Authenticated HTTP service for the Telegram Mini App."""

import calendar
import hashlib
import hmac
import json
import logging
import os
import re
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Thread
from urllib.parse import parse_qsl

from psycopg import sql

from . import benchmark_export
from .corrections import correct_set, pending_reviews
from .ledger import (
    GOAL_TABLES,
    RestQuotaError,
    RestTrainingConflictError,
    TrainingAttendanceError,
    connect,
    delete_own_set,
    progress,
    quiet_mode_enabled,
    recognition_detail,
    reconcile_completed_rest,
    reschedule_rest,
    rest_state,
    set_goal,
    set_quiet_mode,
    set_rest_today,
    set_rest_weekdays,
    set_training_attendance,
    set_training_skip,
    set_training_weekdays,
    training_state,
)
from .telegram import TelegramError

STATIC_ROOT = Path(__file__).with_name("static")
STATIC_FILES = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/miniapp.css": ("miniapp.css", "text/css"),
    "/miniapp.js": ("miniapp.js", "text/javascript"),
}
PAGES_ORIGIN = "https://holidayman.github.io"
PAGES_FRONTEND = PAGES_ORIGIN + "/push-up-counter-bot/"
VIDEO_PATH = re.compile(r"/api/video/([1-9][0-9]{0,15})")
DELETE_SET_PATH = re.compile(r"/api/sets/([1-9][0-9]{0,15})/delete")
QUIET_MODE_PATH = "/api/admin/quiet-mode"
CORS_HEADERS = {"authorization", "content-type"}
HISTORY_SIZE = 100
MAX_INIT_DATA_AGE = 3600
MAX_VIDEO_BYTES = 20 * 1024 * 1024
VIDEO_CHUNK_BYTES = 64 * 1024
VIDEO_STREAM_SECONDS = 60


class RequestError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status


def _unique_pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("Duplicate field")
        values[key] = value
    return values


def _query(value):
    return _unique_pairs(
        parse_qsl(
            value,
            keep_blank_values=True,
            strict_parsing=True,
            errors="strict",
            max_num_fields=24,
        )
    )


def _user_id(value):
    return type(value) is int and 0 < value < 2**52


def _admin_user_id():
    configured = os.getenv("ADMIN_TELEGRAM_USER_ID", "")
    if re.fullmatch(r"[0-9]{1,16}", configured):
        value = int(configured)
        if _user_id(value):
            return value
    return None


def authenticate(init_data, token, *, now=None):
    """Return a verified Telegram identity for fresh, unambiguous init data."""
    try:
        if len(init_data) > 8192:
            raise ValueError
        fields = _query(init_data)
        supplied = fields.pop("hash")
        if not re.fullmatch(r"[a-f0-9]{64}", supplied):
            raise ValueError
        if any(
            not re.fullmatch(r"[A-Za-z0-9_]+", key) or "\n" in value or "\r" in value
            for key, value in fields.items()
        ):
            raise ValueError
        check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        key = hmac.digest(b"WebAppData", token.encode(), hashlib.sha256)
        expected = hmac.new(key, check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            raise ValueError
        now = time.time() if now is None else now
        auth_date = fields["auth_date"]
        if not re.fullmatch(r"[0-9]{1,12}", auth_date):
            raise ValueError
        if not -30 <= now - int(auth_date) <= MAX_INIT_DATA_AGE:
            raise ValueError
        user = json.loads(fields["user"], object_pairs_hook=_unique_pairs)
        if not isinstance(user, dict) or not _user_id(user.get("id")):
            raise ValueError
        if user.get("is_bot") is True:
            raise ValueError
        return user
    except (ValueError, KeyError, RecursionError):
        raise RequestError(401, "invalid_init_data") from None


def authorize(api, group, auth_header):
    prefix, _, init_data = auth_header.partition(" ")
    if prefix.lower() != "tma":
        raise RequestError(401, "invalid_init_data")
    user = authenticate(init_data, api.token)
    try:
        membership = api.call("getChatMember", chat_id=group, user_id=user["id"])
    except TelegramError:
        raise RequestError(503, "membership_unavailable") from None
    if not isinstance(membership, dict):
        raise RequestError(503, "membership_unavailable")
    identity = membership.get("user")
    if not isinstance(identity, dict) or identity.get("id") != user["id"]:
        raise RequestError(503, "membership_unavailable")
    status = membership.get("status")
    if status in ("creator", "administrator", "member") or (
        status == "restricted" and membership.get("is_member") is True
    ):
        return user
    raise RequestError(403, "group_membership_required")


def message_link(group, mid, topic):
    chat_id = str(group)
    if not chat_id.startswith("-100") or len(chat_id) < 6:
        return None
    path = f"{topic}/{mid}" if topic else str(mid)
    return f"https://t.me/c/{chat_id[4:]}/{path}"


def _name(user):
    name = " ".join(
        user[key]
        for key in ("first_name", "last_name")
        if isinstance(user.get(key), str)
    )
    return " ".join(name.split())[:100] or str(user["id"])


def _period(query, today):
    period = query.get("period", "all")
    anchor = query.get("date", today.isoformat())
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", anchor):
        raise RequestError(400, "invalid_date")
    try:
        anchor = date.fromisoformat(anchor)
    except ValueError:
        raise RequestError(400, "invalid_date") from None
    if anchor > today or anchor < date(1970, 1, 1):
        raise RequestError(400, "invalid_date")
    if period == "day":
        return anchor.isoformat(), anchor.isoformat()
    if period == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start.isoformat(), min(start + timedelta(days=6), today).isoformat()
    if period == "all":
        return "0001-01-01", today.isoformat()
    raise RequestError(400, "invalid_period")


def _history(db, group, uid, start, end, cursor):
    before = (2**63 - 1, 2**63 - 1)
    if cursor:
        if not re.fullmatch(r"[0-9]{1,19}:[0-9]{1,19}", cursor):
            raise RequestError(400, "invalid_history_cursor")
        before = tuple(map(int, cursor.split(":")))
        if any(value >= 2**63 for value in before):
            raise RequestError(400, "invalid_history_cursor")
    rows = db.execute(
        """SELECT s.mid,s.sent,s.day,s.topic,s.status,s.reps,s.estimate,s.detail,
                  c.reps AS squat_reps,c.estimated AS squat_estimated
           FROM sets s LEFT JOIN squat_credits c ON s.mid=c.mid AND s.status='unresolved'
           WHERE s.uid=%s AND s.day BETWEEN %s AND %s AND (s.sent,s.mid)<(%s,%s)
           ORDER BY s.sent DESC,s.mid DESC LIMIT %s""",
        (uid, start, end, *before, HISTORY_SIZE + 1),
    ).fetchall()
    history = []
    for row in rows[:HISTORY_SIZE]:
        status = row["status"]
        exercise = reps = None
        estimated = False
        if row["squat_reps"] is not None:
            exercise, reps = "squat", row["squat_reps"]
            estimated = row["squat_estimated"]
            status = "estimated" if estimated else "counted"
        elif status == "counted":
            exercise, reps = "pushup", row["reps"]
            estimated = row["estimate"] is not None
            if estimated:
                status = "estimated"
        history.append(
            {
                "id": row["mid"],
                "sent": row["sent"],
                "day": row["day"],
                "exercise": exercise,
                "reps": reps,
                "estimated": estimated,
                "manual": "corrected_by" in recognition_detail(row["detail"]),
                "status": status,
                "video_url": message_link(group, row["mid"], row["topic"]),
            }
        )
    if len(rows) > HISTORY_SIZE:
        last = history[-1]
        return history, f"{last['sent']}:{last['id']}"
    return history, None


# Match the effective-dated ledger schedules for historical dates.
SCHEDULED_DAY_SQL = sql.SQL(
    """COALESCE((
        SELECT (EXTRACT(ISODOW FROM {day})::int - 1) = ANY(s.weekdays)
        FROM {schedules} s
        WHERE s.uid={uid} AND s.day<={day}::text ORDER BY s.day DESC LIMIT 1
    ),false)"""
)


def _rest_day_sql(uid, day):
    return sql.SQL(
        """(NOT EXISTS (SELECT 1 FROM rest_day_exclusions x
                WHERE x.uid={uid} AND x.day={day}::text)
            AND (EXISTS (SELECT 1 FROM rest_days r WHERE r.uid={uid} AND r.day={day}::text)
            OR {scheduled}))"""
    ).format(
        uid=uid,
        day=day,
        scheduled=SCHEDULED_DAY_SQL.format(
            schedules=sql.Identifier("rest_schedules"), uid=uid, day=day
        ),
    )


def _training_day_sql(uid, day):
    return sql.SQL(
        """({scheduled} AND NOT EXISTS (SELECT 1 FROM training_skips x
            WHERE x.uid={uid} AND x.day={day}::text))"""
    ).format(
        uid=uid,
        day=day,
        scheduled=SCHEDULED_DAY_SQL.format(
            schedules=sql.Identifier("training_schedules"), uid=uid, day=day
        ),
    )


def _daily_goals(db, uids, end, *, history=False, today=None, raw=False, exercise=None):
    """Fetch independent daily goal progress for all requested participants at once."""
    rows = db.execute(
        sql.SQL(
            """WITH requested AS (
                   SELECT unnest(%s::bigint[]) AS uid
               ), goal_rows AS (
                   SELECT uid,day,target,'pushup' AS exercise FROM goals JOIN requested USING(uid)
                   UNION ALL SELECT uid,day,target,'squat' FROM squat_goals JOIN requested USING(uid)
               ), dates AS (
                   SELECT u.uid,d.day::date AS day
                   FROM requested u
                   CROSS JOIN LATERAL generate_series(
                       CASE WHEN %s THEN (SELECT MIN(day)::date FROM goal_rows
                           WHERE uid=u.uid AND target>0) ELSE %s::date END,
                       %s::date,interval '1 day'
                   ) d(day)
               ), activity AS (
                   SELECT uid,day,exercise,SUM(reps) AS reps FROM credited_sets
                   WHERE uid=ANY(%s) AND day BETWEEN %s AND %s GROUP BY uid,day,exercise
               )
               SELECT d.uid,d.day::text AS day,{rest_day} AS rest,{training_day} AS training,
                   EXISTS(SELECT 1 FROM training_attendance t
                       WHERE t.uid=d.uid AND t.day=d.day::text
                       AND NOT EXISTS (SELECT 1 FROM training_skips x
                           WHERE x.uid=t.uid AND x.day=t.day)) AS attended,
                   COALESCE(SUM(g.target),0)::bigint AS target,
                   COALESCE(SUM(a.reps),0)::bigint AS actual,
                   COALESCE(SUM(LEAST(g.target,COALESCE(a.reps,0))),0)::bigint AS done
               FROM dates d
               LEFT JOIN LATERAL (
                   SELECT DISTINCT ON (exercise) exercise,target FROM goal_rows
                   WHERE uid=d.uid AND day<=d.day::text AND exercise=ANY(%s)
                   ORDER BY exercise,day DESC
               ) g ON g.target>0
               LEFT JOIN activity a ON a.uid=d.uid AND a.day=d.day::text
                   AND a.exercise=g.exercise
               GROUP BY d.uid,d.day ORDER BY d.uid,d.day"""
        ).format(
            rest_day=_rest_day_sql(uid=sql.SQL("d.uid"), day=sql.SQL("d.day")),
            training_day=_training_day_sql(sql.SQL("d.uid"), sql.SQL("d.day")),
        ),
        (
            uids,
            history,
            end,
            end,
            uids,
            "0001-01-01" if history else end,
            end,
            [exercise] if exercise else list(GOAL_TABLES),
        ),
    )
    result = {uid: [] for uid in uids}
    streaks = dict.fromkeys(uids, 0)
    for row in rows:
        uid = row["uid"]
        target = 0 if row["rest"] else row["target"]
        done = 0 if row["rest"] else row["done"]
        if row["rest"]:
            status = "rest"
        elif not target:
            status = "none"
        elif row["attended"] or done >= target:
            status = "complete"
            streaks[uid] += 1
        elif row["day"] >= (today or end):
            status = "pending"
        else:
            status = "missed"
            streaks[uid] = 0
        result[uid].append(
            dict(
                day=row["day"],
                status=status,
                done=done,
                target=target,
                actual=0 if row["rest"] else row["actual"],
                streak=streaks[uid],
            )
        )
        if raw:
            result[uid][-1].update(
                training=row["training"],
                attended=row["attended"],
                has_goal=row["target"] > 0,
            )
    if history and not raw:
        result = {uid: days[-7:] for uid, days in result.items()}
    return result


def _streaks(db, uids, today, month=None):
    histories = _daily_goals(db, uids, today, history=True, today=today, raw=True)
    result = {}
    for uid, history in histories.items():
        days, freezes, block = 0, 2, 0
        statuses = {}
        for item in history:
            status = item["status"]
            if status == "complete":
                days += 1
                block += 1
                if block == 10:
                    freezes += 1
                    block = 0
            elif status == "rest":
                block = 0
            elif item["training"] and item["target"]:
                status = "training"
                block = 0
            elif status == "missed":
                block = 0
                if freezes:
                    freezes -= 1
                    status = "frozen"
                else:
                    days = 0
            elif status == "none":
                block = 0
            statuses[item["day"]] = status
        current = (
            history[-1]
            if history and history[-1]["day"] == today
            else {"done": 0, "actual": 0, "target": 0, "status": "none"}
        )
        state = dict(
            days=days,
            freezes=freezes,
            progress=current["done"] / current["target"] if current["target"] else 0,
            complete=current["status"] == "complete",
            first_day=history[0]["day"] if history else None,
            calendar=[],
            today_goal={
                key: current[key] for key in ("done", "actual", "target", "status")
            },
        )
        state["today_goal"]["streak"] = days if current.get("has_goal") else None
        if month and current.get("has_goal"):
            first = date.fromisoformat(month + "-01")
            length = calendar.monthrange(first.year, first.month)[1]
            schedule = _period_calendar(
                db, uid, first.isoformat(), first.replace(day=length).isoformat()
            )
            for number in range(1, length + 1):
                day = first.replace(day=number).isoformat()
                training = day in schedule["period_training_days"]
                status = statuses.get(day, "none")
                if day in schedule["period_rest_days"]:
                    status = "rest"
                elif training and status == "none":
                    status = "training"
                state["calendar"].append(
                    dict(day=day, status=status, training=training)
                )
        result[uid] = state
    return result


def _ranking(db, exercise, start, end, sort_by, today, *, day_view):
    combined = exercise == "all"
    exercises = list(GOAL_TABLES) if combined else [exercise]
    goals = sql.SQL(" UNION ALL ").join(
        sql.SQL("SELECT {exercise} AS exercise,uid,day,target FROM {table}").format(
            exercise=sql.Literal(key), table=sql.Identifier(GOAL_TABLES[key])
        )
        for key in exercises
    )
    secondary = "squat" if sort_by == "pushup" else "pushup"
    # Five consecutive days span at most two quota weeks, so at least one is a training day.
    rows = db.execute(
        sql.SQL(
            """WITH goal_rows AS ({goals}), spans AS (
                   SELECT uid,day::date AS from_day,target,
                       LEAD(day::date,1,%s::date+1) OVER (
                           PARTITION BY exercise,uid ORDER BY day
                       ) AS to_day
                   FROM goal_rows WHERE day<=%s
               ), scores AS (
                   SELECT uid,
                       SUM(reps) FILTER (WHERE exercise='pushup') AS pushup,
                       SUM(reps) FILTER (WHERE exercise='squat') AS squat
                   FROM credited_sets
                   WHERE exercise=ANY(%s) AND day BETWEEN %s AND %s GROUP BY uid
               ), participants AS (
                   SELECT uid FROM scores
                   UNION
                   SELECT g.uid FROM spans g
                   WHERE g.target>0 AND g.to_day>%s::date AND EXISTS (
                       SELECT 1 FROM generate_series(
                           0, LEAST(4,g.to_day-GREATEST(g.from_day,%s::date)-1)
                       ) AS days(offset_days)
                       CROSS JOIN LATERAL (
                           SELECT g.to_day-1-days.offset_days AS day
                       ) d
                       WHERE NOT {rest_day}
                   )
               )
               SELECT p.uid AS id,p.name,
                   COALESCE(s.pushup,0) AS pushup,COALESCE(s.squat,0) AS squat
               FROM participants JOIN people p USING(uid) LEFT JOIN scores s USING(uid)
               ORDER BY {primary} DESC,{secondary} DESC,p.name,p.uid LIMIT 100"""
        ).format(
            goals=goals,
            primary=sql.Identifier(sort_by),
            secondary=sql.Identifier(secondary),
            rest_day=_rest_day_sql(uid=sql.SQL("g.uid"), day=sql.SQL("d.day")),
        ),
        (end, end, exercises, start, end, start, start),
    )
    rows = list(rows)
    uids = [row["id"] for row in rows]
    streaks = _streaks(db, uids, today)
    if day_view:
        goals = _daily_goals(
            db, uids, end, today=today, exercise=None if combined else exercise
        )
    ranking = []
    for rank, row in enumerate(rows, 1):
        uid = row["id"]
        entry = dict(
            id=uid, name=row["name"], rank=rank, today_goal=streaks[uid]["today_goal"]
        )
        if combined:
            entry.update(pushup=row["pushup"], squat=row["squat"])
        else:
            entry["reps"] = row[exercise]
        if day_view:
            goal = goals[uid][0]
            entry["day_goal"] = {
                key: goal[key] for key in ("day", "status", "target", "done")
            }
            entry["day_goal"]["actual"] = sum(row[key] for key in exercises)
        ranking.append(entry)
    return ranking


def _chart(db, uid, end):
    last = date.fromisoformat(end)
    days = [(last - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
    points = {day: {"day": day, "pushup": 0, "squat": 0} for day in days}
    for row in db.execute(
        """SELECT day,exercise,SUM(reps) AS reps FROM credited_sets
           WHERE uid=%s AND day BETWEEN %s AND %s GROUP BY day,exercise""",
        (uid, days[0], days[-1]),
    ):
        points[row["day"]][row["exercise"]] = row["reps"]
    return list(points.values())


def _period_progress(db, uid, exercise, start, end):
    return db.execute(
        sql.SQL(
            """WITH spans AS (
                   SELECT uid,day::date AS from_day,target,
                       LEAD(day::date,1,%s::date+1) OVER (ORDER BY day) AS to_day
                   FROM {goals} WHERE uid=%s AND day<=%s
               ), activity AS (
                   SELECT day,SUM(reps) AS reps FROM credited_sets
                   WHERE uid=%s AND exercise=%s AND day BETWEEN %s AND %s GROUP BY day
               ), targets AS (
                   SELECT g.uid,d.day,g.target
                   FROM spans g
                   CROSS JOIN LATERAL generate_series(
                       0, g.to_day-GREATEST(g.from_day,%s::date)-1
                   ) AS days(offset_days)
                   CROSS JOIN LATERAL (SELECT g.to_day-1-days.offset_days AS day) d
                   WHERE g.target>0 AND NOT {rest_day}
               ), totals AS (
                   SELECT COALESCE(SUM(target),0) AS target,
                          COALESCE(SUM(GREATEST(0,target-COALESCE(a.reps,0)))
                              FILTER (WHERE t.day IS NOT NULL),0)::bigint AS fulfilled_at_training
                   FROM targets g
                   LEFT JOIN training_attendance t ON t.uid=g.uid AND t.day=g.day::text
                       AND NOT EXISTS (SELECT 1 FROM training_skips x
                           WHERE x.uid=t.uid AND x.day=t.day)
                   LEFT JOIN activity a ON a.day=t.day
               ), repetitions AS (
                   SELECT COALESCE(SUM(reps),0)::bigint AS done FROM activity
               )
               SELECT done AS period_done,target AS period_target,
                   LEAST(done+fulfilled_at_training,target) AS period_fulfilled
               FROM totals CROSS JOIN repetitions"""
        ).format(
            goals=sql.Identifier(GOAL_TABLES[exercise]),
            rest_day=_rest_day_sql(uid=sql.SQL("g.uid"), day=sql.SQL("d.day")),
        ),
        (end, uid, end, uid, exercise, start, end, start),
    ).fetchone()


def _period_calendar(db, uid, start, end):
    rows = ()
    if start != "0001-01-01":
        rows = db.execute(
            sql.SQL(
                """SELECT d.day::text AS day,
                       {rest_day} AS rest, {training_day} AS training,
                       t.day IS NOT NULL AS attended
                   FROM (SELECT %s::bigint AS uid,%s::date AS first_day,%s::date AS last_day) u
                   CROSS JOIN LATERAL generate_series(0,u.last_day-u.first_day) AS days(offset_days)
                   CROSS JOIN LATERAL (SELECT u.first_day+days.offset_days AS day) d
                   LEFT JOIN training_attendance t ON t.uid=u.uid AND t.day=d.day::text
                       AND NOT EXISTS (SELECT 1 FROM training_skips x
                           WHERE x.uid=t.uid AND x.day=t.day)
                   ORDER BY d.day"""
            ).format(
                rest_day=_rest_day_sql(uid=sql.SQL("u.uid"), day=sql.SQL("d.day")),
                training_day=_training_day_sql(sql.SQL("u.uid"), sql.SQL("d.day")),
            ),
            (uid, start, end),
        ).fetchall()
    return {
        "period_rest_days": [row["day"] for row in rows if row["rest"]],
        "period_training_days": [row["day"] for row in rows if row["training"]],
        "period_training_attendance": [row["day"] for row in rows if row["attended"]],
    }


def dashboard(db, group, user, today, query):
    exercise = query.get("exercise", "pushup")
    if exercise != "all" and exercise not in GOAL_TABLES:
        raise RequestError(400, "invalid_exercise")
    sort_by = query.get("sort", "pushup") if exercise == "all" else exercise
    if sort_by not in GOAL_TABLES:
        raise RequestError(400, "invalid_sort")
    start, end = _period(query, today)
    day = today.isoformat()
    month = query.get("streak_month", day[:7])
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
            raise ValueError
        date.fromisoformat(month + "-01")
    except ValueError:
        raise RequestError(400, "invalid_streak_month") from None
    viewer = {"id": user["id"], "name": _name(user)}
    uid = viewer["id"]
    is_admin = uid == _admin_user_id()
    if "member" in query:
        member_id = query["member"]
        if not re.fullmatch(r"[0-9]{1,16}", member_id) or not _user_id(int(member_id)):
            raise RequestError(400, "invalid_member")
        uid = int(member_id)
    if uid == viewer["id"]:
        member = viewer
    else:
        member = db.execute(
            "SELECT uid AS id,name FROM people WHERE uid=%s", (uid,)
        ).fetchone()
        if not member:
            raise RequestError(404, "member_not_found")
    exercises = {}
    for key, table in GOAL_TABLES.items():
        stats = progress(db, uid, day, key)
        scheduled = db.execute(
            sql.SQL(
                "SELECT day,target FROM {} WHERE uid=%s AND day>%s ORDER BY day LIMIT 1"
            ).format(sql.Identifier(table)),
            (uid, day),
        ).fetchone()
        period = _period_progress(db, uid, key, start, end)
        exercises[key] = dict(
            stats,
            **period,
            done=stats["today"],
            scheduled=scheduled,
        )
    history, next_history = _history(
        db, group, uid, start, end, query.get("history_before")
    )
    first_day = db.execute(
        """SELECT LEAST((SELECT MIN(day) FROM sets),(SELECT MIN(day) FROM goals),
                        (SELECT MIN(day) FROM squat_goals),
                        (SELECT MIN(day) FROM rest_days WHERE day<=%s),
                        (SELECT MIN(day) FROM rest_schedules
                            WHERE day<=%s AND cardinality(weekdays)>0),
                        (SELECT MIN(day) FROM training_schedules
                            WHERE day<=%s AND cardinality(weekdays)>0)) AS day""",
        (day, day, day),
    ).fetchone()["day"]
    viewer_streak = _streaks(db, [viewer["id"]], day, month)[viewer["id"]]
    if viewer_streak.pop("today_goal")["streak"] is None:
        viewer_streak = None
    return {
        **(
            {"benchmark": benchmark_export.settings(db, uid)}
            if uid == viewer["id"] and query.get("benchmark_settings") == "1"
            else {}
        ),
        "review_sets": pending_reviews(db, uid) if uid == viewer["id"] else [],
        "viewer_streak": viewer_streak,
        "day": day,
        "user": viewer,
        "member": member,
        "is_admin": is_admin,
        "start": first_day if start == "0001-01-01" else start,
        "end": end,
        "first_day": first_day,
        "exercises": exercises,
        "rest": rest_state(db, uid, day),
        "training": training_state(db, uid, day),
        **_period_calendar(db, uid, start, end),
        "history": history,
        "next_history": next_history,
        "chart": _chart(db, uid, end),
        "ranking": _ranking(
            db,
            exercise,
            start,
            end,
            sort_by,
            day,
            day_view=query.get("period") == "day",
        ),
        "goal_days": _daily_goals(db, [uid], end, history=True, today=day)[uid],
    }


ADMIN_STATUS_SQL = """
    CASE
        WHEN c.estimated OR s.estimate IS NOT NULL AND s.status='counted'
            THEN 'estimated'
        WHEN c.mid IS NOT NULL OR s.status='counted' THEN 'confirmed'
        ELSE s.status
    END
"""
ADMIN_REASONS = {
    "mixed_exercises",
    "unreadable_video",
    "engine_dependency_or_provider_error",
    "TelegramError",
    "OSError",
    "RuntimeError",
    "ValueError",
    "TimeoutError",
    "TimeoutExpired",
    "CalledProcessError",
}


def _admin_submission(row, group):
    detail = recognition_detail(row["detail"])
    quorum = detail.get("quorum")
    votes = quorum.get("votes") if isinstance(quorum, dict) else None
    if not isinstance(votes, dict):
        votes = {}
    reason = detail.get("reason")
    if isinstance(reason, str) and reason.startswith("unreadable_video:"):
        reason = "unreadable_video"
    exercise = row["exercise"] or detail.get("exercise")
    manual = "corrected_by" in detail
    confidence = None if manual else detail.get("count_confidence")
    return {
        "id": row["mid"],
        "person": row["name"],
        "sent": row["sent"],
        "received_at": row["received_at"],
        "status": row["status"],
        "exercise": exercise if exercise in ("pushup", "squat") else None,
        "reps": row["reps"] if row["status"] in ("confirmed", "estimated") else None,
        "reason": reason
        if isinstance(reason, str) and reason in ADMIN_REASONS
        else None,
        "manual": manual,
        "count_confidence": confidence if confidence in ("high", "limited") else None,
        "votes": {
            name: count
            for name in ("pose", "motion", "vision")
            if type(count := votes.get(name)) is int and 0 <= count < 2**31
        },
        "video_url": message_link(group, row["mid"], row["topic"]),
    }


def admin_overview(db, group, today, zone):
    start = today - timedelta(days=6)
    next_day = today + timedelta(days=1)
    since, until = (
        datetime.combine(day, datetime.min.time(), zone).timestamp()
        for day in (start, next_day)
    )
    queue = db.execute(
        """SELECT count(*) AS pending, count(*) FILTER (WHERE attempts>0) AS retries
           FROM sets WHERE status='queued'"""
    ).fetchone()
    outbox = db.execute(
        """SELECT count(*) FILTER (WHERE failed=0) AS pending,
                  count(*) FILTER (WHERE failed<>0) AS failed FROM outbox"""
    ).fetchone()
    processing = dict.fromkeys(
        ("confirmed", "estimated", "unresolved", "error", "duplicate"), 0
    )
    for row in db.execute(
        f"""SELECT {ADMIN_STATUS_SQL} AS outcome, count(*) AS total
            FROM sets s LEFT JOIN squat_credits c ON s.mid=c.mid AND s.status='unresolved'
            WHERE s.received_at >= %s AND s.received_at < %s GROUP BY outcome""",
        (int(since), int(until)),
    ):
        if row["outcome"] in processing:
            processing[row["outcome"]] = row["total"]
    recent = db.execute(
        f"""SELECT s.mid,s.sent,s.received_at,s.topic,p.name,s.detail,
                   {ADMIN_STATUS_SQL} AS status,
                   CASE WHEN c.mid IS NOT NULL THEN 'squat'
                        WHEN s.status IN ('counted','estimated') THEN 'pushup' END AS exercise,
                   COALESCE(c.reps,s.reps,s.estimate) AS reps
            FROM sets s JOIN people p ON s.uid=p.uid
            LEFT JOIN squat_credits c ON s.mid=c.mid AND s.status='unresolved'
            ORDER BY s.received_at DESC,s.mid DESC LIMIT 25"""
    )
    revision = os.getenv("BOT_REVISION", "")
    return {
        "timezone": zone.key,
        "quiet_mode": quiet_mode_enabled(db),
        "revision": revision
        if re.fullmatch(r"(?:dev|[0-9a-f]{7,64})", revision)
        else None,
        "queue": queue,
        "outbox": outbox,
        "processing": dict(processing, start=start.isoformat(), end=today.isoformat()),
        "recent": [_admin_submission(row, group) for row in recent],
    }


def save_goals(db, user, day, payload):
    if not isinstance(payload, dict):
        raise RequestError(400, "invalid_goal")
    single = payload.keys() == {"exercise", "target"}
    if single and isinstance(payload["exercise"], str):
        requested = {payload["exercise"]: payload["target"]}
    elif payload.keys() == {"goals"} and isinstance(payload["goals"], dict):
        requested = payload["goals"]
    else:
        raise RequestError(400, "invalid_goal")
    if not requested or any(
        key not in GOAL_TABLES or type(target) is not int or not 0 <= target <= 999999
        for key, target in requested.items()
    ):
        raise RequestError(400, "invalid_goal")
    uid = user["id"]
    with db.transaction():
        db.execute(
            "INSERT INTO people VALUES(%s,%s) ON CONFLICT(uid) DO NOTHING",
            (uid, _name(user)),
        )
        saved = {}
        for exercise, target in requested.items():
            effective = set_goal(db, uid, day, target, exercise)
            saved[exercise] = {"day": effective, "target": target}
        reconcile_completed_rest(db, uid, day)
    if single:
        return dict(saved[exercise], exercise=exercise)
    return {"goals": saved}


def save_rest(db, user, day, payload):
    if not isinstance(payload, dict):
        raise RequestError(400, "invalid_rest")
    weekdays = payload.get("weekdays")
    schedule = payload.keys() == {"weekdays"} and isinstance(weekdays, list)
    move = payload.keys() == {"from_day", "to_day"}
    if move:
        for key in ("from_day", "to_day"):
            if not isinstance(payload[key], str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}", payload[key]
            ):
                raise RequestError(400, "invalid_rest")
    if (
        not schedule
        and not move
        and not (payload.keys() == {"today"} and payload["today"] is True)
    ):
        raise RequestError(400, "invalid_rest")
    uid = user["id"]
    try:
        with db.transaction():
            db.execute(
                "INSERT INTO people VALUES(%s,%s) ON CONFLICT(uid) DO NOTHING",
                (uid, _name(user)),
            )
            if schedule:
                return set_rest_weekdays(db, uid, day, weekdays)
            if move:
                return reschedule_rest(
                    db, uid, day, payload["from_day"], payload["to_day"]
                )
            return set_rest_today(db, uid, day)
    except RestTrainingConflictError:
        raise RequestError(409, "rest_training_conflict") from None
    except RestQuotaError:
        raise RequestError(409, "rest_quota_reached") from None
    except ValueError:
        raise RequestError(400, "invalid_rest") from None


def save_training(db, user, day, payload):
    if not isinstance(payload, dict):
        raise RequestError(400, "invalid_training")
    weekdays = payload.get("weekdays")
    schedule = payload.keys() == {"weekdays"} and isinstance(weekdays, list)
    skip = payload.keys() == {"skipped"} and type(payload["skipped"]) is bool
    if (
        not schedule
        and not skip
        and not (payload.keys() == {"attended"} and type(payload["attended"]) is bool)
    ):
        raise RequestError(400, "invalid_training")
    uid = user["id"]
    try:
        with db.transaction():
            db.execute(
                "INSERT INTO people VALUES(%s,%s) ON CONFLICT(uid) DO NOTHING",
                (uid, _name(user)),
            )
            if schedule:
                return set_training_weekdays(db, uid, day, weekdays)
            if skip:
                return set_training_skip(db, uid, day, payload["skipped"])
            return set_training_attendance(db, uid, day, payload["attended"])
    except RestTrainingConflictError:
        raise RequestError(409, "rest_training_conflict") from None
    except TrainingAttendanceError:
        raise RequestError(409, "training_attendance_unavailable") from None
    except ValueError:
        raise RequestError(400, "invalid_training") from None


MUTATIONS = {
    "/api/goals": (save_goals, "invalid_goal"),
    "/api/rest": (save_rest, "invalid_rest"),
    "/api/training": (save_training, "invalid_training"),
}


class MiniAppHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, _format, *_args):
        # Request lines and headers can contain private Telegram data.
        pass

    def _headers(
        self, status, length, content_type, *, streaming=False, extra_headers=()
    ):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(length))
        if self.path.partition("?")[0].startswith("/api/"):
            vary = "Origin"
            if self.command == "OPTIONS":
                vary += (
                    ", Access-Control-Request-Method, Access-Control-Request-Headers"
                )
            self.send_header("Vary", vary)
            if self.headers.get_all("Origin", []) == [PAGES_ORIGIN]:
                self.send_header("Access-Control-Allow-Origin", PAGES_ORIGIN)
        if streaming:
            self.send_header("X-Accel-Buffering", "no")
        for name, value in extra_headers:
            self.send_header(name, value)
        self.end_headers()

    def _send(self, status, body, content_type):
        self._headers(status, len(body), content_type + "; charset=utf-8")
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, data):
        self._send(status, json.dumps(data).encode(), "application/json")

    def _body(self, limit=2048):
        if self.headers.get("Transfer-Encoding"):
            raise RequestError(400, "invalid_body")
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "expected_json")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,7}", lengths[0]):
            raise RequestError(400, "invalid_body")
        if not 0 < int(lengths[0]) <= limit:
            raise RequestError(413, "invalid_body")
        return json.loads(
            self.rfile.read(int(lengths[0])), object_pairs_hook=_unique_pairs
        )

    def _video(self, mid=None, *, benchmark_hash=None):
        if not self.server.video_slots.acquire(blocking=False):
            raise RequestError(503, "video_busy")
        try:
            # The worker checks the ledger's bot and group identity before starting HTTP.
            with closing(self.server.connect_db()) as db:
                if benchmark_hash is not None:
                    row = benchmark_export.eligible(db, benchmark_hash)
                else:
                    row = db.execute(
                        "SELECT file_id FROM sets WHERE mid=%s", (mid,)
                    ).fetchone()
            if not row:
                raise RequestError(404, "video_not_found")
            try:
                response = self.server.api.open_file(row["file_id"])
            except TelegramError:
                raise RequestError(502, "video_unavailable") from None
            with response:
                length = response.headers.get("Content-Length", "")
                if not re.fullmatch(r"[0-9]{1,9}", length):
                    raise RequestError(502, "video_unavailable")
                remaining = int(length)
                if not 0 < remaining <= MAX_VIDEO_BYTES:
                    raise RequestError(413, "video_too_large")
                self._headers(200, remaining, "video/mp4", streaming=True)
                deadline = time.monotonic() + VIDEO_STREAM_SECONDS
                try:
                    while remaining and time.monotonic() < deadline:
                        chunk = response.read1(min(VIDEO_CHUNK_BYTES, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (OSError, HTTPException):
                    # The client can fall back to the original Telegram message.
                    pass
        finally:
            self.server.video_slots.release()

    def _handle(self):
        path, _, query = self.path.partition("?")
        if self.command in ("GET", "HEAD") and path == "/healthz":
            self._json(200, {"status": "ok"})
            return
        if self.command in ("GET", "HEAD") and path in STATIC_FILES:
            if self.server.public_frontend:
                if path not in ("/", "/index.html"):
                    raise RequestError(404, "not_found")
                self._headers(
                    302,
                    0,
                    "text/plain",
                    extra_headers=(("Location", self.server.public_frontend),),
                )
                return
            name, content_type = STATIC_FILES[path]
            try:
                body = (STATIC_ROOT / name).read_bytes()
            except FileNotFoundError:
                raise RequestError(404, "not_found") from None
            self._send(200, body, content_type)
            return
        if path.startswith("/api/benchmark/"):
            if (
                self.command != "GET"
                or query
                or not benchmark_export.authorized(
                    self.headers.get_all("Authorization", [])
                )
            ):
                raise RequestError(404, "not_found")
            if path == "/api/benchmark/manifest":
                with closing(self.server.connect_db()) as db:
                    self._json(200, benchmark_export.eligible(db))
            elif media := re.fullmatch(r"/api/benchmark/media/([a-f0-9]{64})", path):
                self._video(benchmark_hash=media[1])
            else:
                raise RequestError(404, "not_found")
            return
        dashboard_request = self.command == "GET" and path == "/api/dashboard"
        consent_request = (
            self.command == "POST" and path == "/api/benchmark-consent" and not query
        )
        admin_request = self.command == "GET" and path == "/api/admin"
        review_request = self.command == "POST" and path == "/api/review"
        quiet_mode_request = self.command == "POST" and path == QUIET_MODE_PATH
        mutation = MUTATIONS.get(path) if self.command == "POST" else None
        delete_request = (
            DELETE_SET_PATH.fullmatch(path) if self.command == "POST" else None
        )
        video_request = (
            VIDEO_PATH.fullmatch(path) if self.command == "GET" and not query else None
        )
        if not (
            dashboard_request
            or admin_request
            or quiet_mode_request
            or consent_request
            or review_request
            or mutation
            or video_request
            or delete_request
        ):
            raise RequestError(404, "not_found")
        auth = self.headers.get_all("Authorization", [])
        if len(auth) != 1:
            raise RequestError(401, "invalid_init_data")
        user = authorize(self.server.api, self.server.group, auth[0])
        if video_request:
            self._video(int(video_request[1]))
            return
        today = datetime.now(self.server.zone).date()
        if admin_request or quiet_mode_request:
            if user["id"] != _admin_user_id():
                raise RequestError(403, "admin_required")
            if query:
                raise RequestError(400, "invalid_request")
            if quiet_mode_request:
                payload = self._body()
                if (
                    not isinstance(payload, dict)
                    or payload.keys() != {"quiet_mode"}
                    or type(payload["quiet_mode"]) is not bool
                ):
                    raise RequestError(400, "invalid_quiet_mode")
                with closing(self.server.connect_db()) as db:
                    set_quiet_mode(db, payload["quiet_mode"])
                result = payload
            else:
                with closing(self.server.connect_db()) as db, db.transaction():
                    db.execute(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                    )
                    result = admin_overview(
                        db, self.server.group, today, self.server.zone
                    )
        elif dashboard_request:
            with closing(self.server.connect_db()) as db, db.transaction():
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                result = dashboard(db, self.server.group, user, today, _query(query))
        elif consent_request:
            payload = self._body(limit=262144)
            try:
                with closing(self.server.connect_db()) as db:
                    benchmark_export.save(db, user["id"], payload)
            except benchmark_export.StaleConsent:
                raise RequestError(409, "consent_changed") from None
            result = {"saved": True}
        elif review_request:
            payload = self._body()
            if (
                query
                or not isinstance(payload, dict)
                or payload.keys() != {"id", "reps", "exercise"}
                or not _user_id(payload["id"])
            ):
                raise RequestError(400, "invalid_review")
            with closing(self.server.connect_db()) as db:
                outcome = correct_set(
                    db,
                    self.server.group,
                    user["id"],
                    mid=payload["id"],
                    reps=payload["reps"],
                    exercise=payload["exercise"],
                )
            if outcome == "invalid":
                raise RequestError(400, "invalid_review")
            if outcome == "unavailable":
                raise RequestError(404, "set_not_found")
            if outcome != "saved":
                raise RequestError(409, "already_reviewed")
            result = {"saved": True}
        elif delete_request:
            if query or self._body() != {}:
                raise RequestError(400, "invalid_set_delete")
            with closing(self.server.connect_db()) as db:
                reply = db.execute(
                    "SELECT status_message_id FROM sets WHERE mid=%s AND uid=%s",
                    (int(delete_request[1]), user["id"]),
                ).fetchone()
                deleted = delete_own_set(
                    db, self.server.group, user["id"], int(delete_request[1])
                )
            if not deleted:
                raise RequestError(404, "set_not_found")
            try:
                removed = (
                    self.server.api.call(
                        "deleteMessage",
                        chat_id=self.server.group,
                        message_id=int(delete_request[1]),
                    )
                    is True
                )
            except TelegramError:
                removed = False
            if removed and reply and reply["status_message_id"]:
                try:
                    self.server.api.call(
                        "deleteMessage",
                        chat_id=self.server.group,
                        message_id=reply["status_message_id"],
                    )
                except TelegramError:
                    pass
            result = {"deleted": True, "telegram_deleted": removed}
        else:
            save, invalid = mutation
            if query:
                raise RequestError(400, invalid)
            payload = self._body()
            with closing(self.server.connect_db()) as db:
                result = save(db, user, today.isoformat(), payload)
        if dashboard_request:
            result["timezone"] = self.server.zone.key
        self._json(200, result)

    def do_GET(self):
        try:
            self._handle()
        except RequestError as error:
            self._json(error.status, {"error": str(error)})
        except (ValueError, RecursionError):
            self._json(400, {"error": "invalid_request"})
        except (ConnectionError, TimeoutError):
            pass
        except Exception as error:
            logging.warning("Mini App request failed: %s", type(error).__name__)
            self._json(503, {"error": "service_unavailable"})

    do_HEAD = do_POST = do_GET

    def do_OPTIONS(self):
        path, _, _ = self.path.partition("?")
        if (
            path in (QUIET_MODE_PATH, "/api/review", "/api/benchmark-consent")
            or path in MUTATIONS
            or DELETE_SET_PATH.fullmatch(path)
        ):
            method = "POST"
        elif path in ("/api/dashboard", "/api/admin") or VIDEO_PATH.fullmatch(path):
            method = "GET"
        else:
            self._json(404, {"error": "not_found"})
            return
        requested = self.headers.get("Access-Control-Request-Headers", "")
        requested = (
            {name.strip().lower() for name in requested.split(",")}
            if requested
            else set()
        )
        if (
            self.headers.get_all("Origin", []) != [PAGES_ORIGIN]
            or self.headers.get_all("Access-Control-Request-Method", []) != [method]
            or not requested <= CORS_HEADERS
        ):
            self._json(403, {"error": "cors_preflight_denied"})
            return
        self._headers(
            204,
            0,
            "text/plain",
            extra_headers=(
                ("Access-Control-Allow-Methods", method),
                ("Access-Control-Allow-Headers", "Authorization, Content-Type"),
            ),
        )


class MiniAppServer(ThreadingHTTPServer):
    def __init__(self, address, api, group, zone, connect_db, public_frontend):
        self.api = api
        self.group = group
        self.zone = zone
        self.connect_db = connect_db
        self.public_frontend = public_frontend
        self._slots = BoundedSemaphore(16)
        self.video_slots = BoundedSemaphore(3)
        super().__init__(address, MiniAppHandler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, _request, _client_address):
        logging.warning("Mini App could not complete an HTTP request")


def start_web(api, group, zone, *, port, host="0.0.0.0", connect_db=connect):
    public_frontend = os.getenv("MINIAPP_PUBLIC_FRONTEND", "").strip()
    if public_frontend and public_frontend != PAGES_FRONTEND:
        raise ValueError("Invalid MINIAPP_PUBLIC_FRONTEND")
    server = MiniAppServer((host, port), api, group, zone, connect_db, public_frontend)
    Thread(target=server.serve_forever, name="mini-app", daemon=True).start()
    return server
