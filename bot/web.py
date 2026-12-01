"""Authenticated, same-origin HTTP service for the Telegram Mini App."""

import hashlib
import hmac
import json
import logging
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

from .ledger import (
    GOAL_TABLES,
    RestQuotaError,
    connect,
    progress,
    rest_state,
    set_goal,
    set_rest_today,
    set_rest_weekdays,
)
from .telegram import TelegramError

STATIC_ROOT = Path(__file__).with_name("static")
STATIC_FILES = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/miniapp.css": ("miniapp.css", "text/css"),
    "/miniapp.js": ("miniapp.js", "text/javascript"),
}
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
        """SELECT s.mid,s.sent,s.day,s.topic,s.status,s.reps,s.estimate,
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
                "status": status,
                "video_url": message_link(group, row["mid"], row["topic"]),
            }
        )
    if len(rows) > HISTORY_SIZE:
        last = history[-1]
        return history, f"{last['sent']}:{last['id']}"
    return history, None


# Match the effective-dated ledger schedule for historical dates.
REST_DAY_SQL = sql.SQL(
    """(EXISTS (SELECT 1 FROM rest_days r WHERE r.uid={uid} AND r.day={day}::text)
        OR COALESCE((
            SELECT (EXTRACT(ISODOW FROM {day})::int - 1) = ANY(s.weekdays)
            FROM rest_schedules s
            WHERE s.uid={uid} AND s.day<={day}::text ORDER BY s.day DESC LIMIT 1
        ),false))"""
)


def _ranking(db, exercise, start, end):
    # Five consecutive days span at most two quota weeks, so at least one is a training day.
    rows = db.execute(
        sql.SQL(
            """WITH spans AS (
                   SELECT uid,day::date AS from_day,target,
                       LEAD(day::date,1,%s::date+1) OVER (PARTITION BY uid ORDER BY day) AS to_day
                   FROM {goals} WHERE day<=%s
               ), scores AS (
                   SELECT uid,SUM(reps) AS reps FROM credited_sets
                   WHERE exercise=%s AND day BETWEEN %s AND %s GROUP BY uid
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
               SELECT p.uid AS id,p.name,COALESCE(s.reps,0) AS reps
               FROM participants JOIN people p USING(uid) LEFT JOIN scores s USING(uid)
               ORDER BY reps DESC,p.name,p.uid LIMIT 100"""
        ).format(
            goals=sql.Identifier(GOAL_TABLES[exercise]),
            rest_day=REST_DAY_SQL.format(uid=sql.SQL("g.uid"), day=sql.SQL("d.day")),
        ),
        (end, end, exercise, start, end, start, start),
    )
    return [dict(row, rank=rank) for rank, row in enumerate(rows, 1)]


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
                   SELECT SUM(reps) AS reps FROM credited_sets
                   WHERE uid=%s AND exercise=%s AND day BETWEEN %s AND %s
               )
               SELECT COALESCE((SELECT reps FROM activity),0) AS period_done,
                   COALESCE(SUM(g.target::bigint),0)::bigint AS period_target
               FROM spans g
               CROSS JOIN LATERAL generate_series(
                   0, g.to_day-GREATEST(g.from_day,%s::date)-1
               ) AS days(offset_days)
               CROSS JOIN LATERAL (
                   SELECT g.to_day-1-days.offset_days AS day
               ) d
               WHERE g.target>0 AND NOT {rest_day}"""
        ).format(
            goals=sql.Identifier(GOAL_TABLES[exercise]),
            rest_day=REST_DAY_SQL.format(uid=sql.SQL("g.uid"), day=sql.SQL("d.day")),
        ),
        (end, uid, end, uid, exercise, start, end, start),
    ).fetchone()


def _period_rest_days(db, uid, start, end):
    if start == "0001-01-01":
        return []
    rows = db.execute(
        sql.SQL(
            """SELECT d.day::text AS day
               FROM (SELECT %s::bigint AS uid,%s::date AS first_day,%s::date AS last_day) u
               CROSS JOIN LATERAL generate_series(0,u.last_day-u.first_day) AS days(offset_days)
               CROSS JOIN LATERAL (SELECT u.first_day+days.offset_days AS day) d
               WHERE {rest_day} ORDER BY d.day"""
        ).format(
            rest_day=REST_DAY_SQL.format(uid=sql.SQL("u.uid"), day=sql.SQL("d.day"))
        ),
        (uid, start, end),
    )
    return [row["day"] for row in rows]


def dashboard(db, group, user, today, query):
    exercise = query.get("exercise", "pushup")
    if exercise not in GOAL_TABLES:
        raise RequestError(400, "invalid_exercise")
    start, end = _period(query, today)
    day = today.isoformat()
    viewer = {"id": user["id"], "name": _name(user)}
    uid = viewer["id"]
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
            period_fulfilled=min(period["period_done"], period["period_target"]),
        )
    history, next_history = _history(
        db, group, uid, start, end, query.get("history_before")
    )
    first_day = db.execute(
        """SELECT LEAST((SELECT MIN(day) FROM sets),(SELECT MIN(day) FROM goals),
                        (SELECT MIN(day) FROM squat_goals),
                        (SELECT MIN(day) FROM rest_days WHERE day<=%s),
                        (SELECT MIN(day) FROM rest_schedules
                            WHERE day<=%s AND cardinality(weekdays)>0)) AS day""",
        (day, day),
    ).fetchone()["day"]
    return {
        "day": day,
        "user": viewer,
        "member": member,
        "start": first_day if start == "0001-01-01" else start,
        "end": end,
        "first_day": first_day,
        "exercises": exercises,
        "rest": rest_state(db, uid, day),
        "period_rest_days": _period_rest_days(db, uid, start, end),
        "history": history,
        "next_history": next_history,
        "chart": _chart(db, uid, end),
        "ranking": _ranking(db, exercise, start, end),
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
    if single:
        return dict(saved[exercise], exercise=exercise)
    return {"goals": saved}


def save_rest(db, user, day, payload):
    if not isinstance(payload, dict):
        raise RequestError(400, "invalid_rest")
    weekdays = payload.get("weekdays")
    schedule = payload.keys() == {"weekdays"} and isinstance(weekdays, list)
    if not schedule and not (payload.keys() == {"today"} and payload["today"] is True):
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
            return set_rest_today(db, uid, day)
    except RestQuotaError:
        raise RequestError(409, "rest_quota_reached") from None
    except ValueError:
        raise RequestError(400, "invalid_rest") from None


class MiniAppHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, _format, *_args):
        # Request lines and headers can contain private Telegram data.
        pass

    def _headers(self, status, length, content_type, *, streaming=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(length))
        if streaming:
            self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _send(self, status, body, content_type):
        self._headers(status, len(body), content_type + "; charset=utf-8")
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, data):
        self._send(status, json.dumps(data).encode(), "application/json")

    def _body(self):
        if self.headers.get("Transfer-Encoding"):
            raise RequestError(400, "invalid_body")
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "expected_json")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,4}", lengths[0]):
            raise RequestError(400, "invalid_body")
        if not 0 < int(lengths[0]) <= 2048:
            raise RequestError(413, "invalid_body")
        return json.loads(
            self.rfile.read(int(lengths[0])), object_pairs_hook=_unique_pairs
        )

    def _video(self, mid):
        if not self.server.video_slots.acquire(blocking=False):
            raise RequestError(503, "video_busy")
        try:
            # The worker checks the ledger's bot and group identity before starting HTTP.
            with closing(self.server.connect_db()) as db:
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
        if self.command in ("GET", "HEAD") and path in STATIC_FILES:
            name, content_type = STATIC_FILES[path]
            try:
                body = (STATIC_ROOT / name).read_bytes()
            except FileNotFoundError:
                raise RequestError(404, "not_found") from None
            self._send(200, body, content_type)
            return
        dashboard_request = self.command == "GET" and path == "/api/dashboard"
        goal_request = self.command == "POST" and path == "/api/goals"
        rest_request = self.command == "POST" and path == "/api/rest"
        video_request = (
            re.fullmatch(r"/api/video/([1-9][0-9]{0,15})", path)
            if self.command == "GET" and not query
            else None
        )
        if not (dashboard_request or goal_request or rest_request or video_request):
            raise RequestError(404, "not_found")
        auth = self.headers.get_all("Authorization", [])
        if len(auth) != 1:
            raise RequestError(401, "invalid_init_data")
        user = authorize(self.server.api, self.server.group, auth[0])
        if video_request:
            self._video(int(video_request[1]))
            return
        today = datetime.now(self.server.zone).date()
        if dashboard_request:
            with closing(self.server.connect_db()) as db, db.transaction():
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                result = dashboard(db, self.server.group, user, today, _query(query))
        else:
            if query:
                raise RequestError(
                    400, "invalid_rest" if rest_request else "invalid_goal"
                )
            payload = self._body()
            with closing(self.server.connect_db()) as db:
                save = save_rest if rest_request else save_goals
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


class MiniAppServer(ThreadingHTTPServer):
    def __init__(self, address, api, group, zone, connect_db):
        self.api = api
        self.group = group
        self.zone = zone
        self.connect_db = connect_db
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
    server = MiniAppServer((host, port), api, group, zone, connect_db)
    Thread(target=server.serve_forever, name="mini-app", daemon=True).start()
    return server
