"""Transactional input, work queue and per-participant daily balances."""

import json
import sqlite3
import time
from datetime import date, timedelta


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS seen(key TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS people(uid INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS goals(uid INTEGER, day TEXT, target INTEGER NOT NULL,
            PRIMARY KEY(uid,day));
        CREATE TABLE IF NOT EXISTS sets(mid INTEGER PRIMARY KEY, uid INTEGER NOT NULL,
            sent INTEGER NOT NULL, day TEXT NOT NULL, file_id TEXT NOT NULL, topic INTEGER,
            status TEXT NOT NULL DEFAULT 'queued', reps INTEGER, estimate INTEGER, detail TEXT,
            attempts INTEGER NOT NULL DEFAULT 0, ready REAL NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS user_day ON sets(uid, day);
        CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, payload TEXT NOT NULL,
            ready REAL NOT NULL DEFAULT 0, failed INTEGER DEFAULT 0);
    """)
    columns = {row["name"] for row in db.execute("PRAGMA table_info(sets)")}
    with db:
        db.execute("BEGIN")
        for name, kind in (
            ("submitted_by", "INTEGER"),
            ("received_at", "INTEGER"),
            ("origin_kind", "TEXT"),
            ("file_unique_id", "TEXT"),
            ("sha256", "TEXT"),
            ("status_message_id", "INTEGER"),
        ):
            if name not in columns:
                db.execute(f"ALTER TABLE sets ADD COLUMN {name} {kind}")
        if "status_for" not in {
            row["name"] for row in db.execute("PRAGMA table_info(outbox)")
        }:
            db.execute("ALTER TABLE outbox ADD COLUMN status_for INTEGER")
            db.execute("CREATE UNIQUE INDEX outbox_status_for ON outbox(status_for)")
            db.execute("""UPDATE outbox SET status_for=json_extract(payload,'$.reply_parameters.message_id')
                          WHERE json_extract(payload,'$.text')='Видео получено. Считаю повторы.'
                          AND json_extract(payload,'$.reply_parameters.message_id') IN
                              (SELECT mid FROM sets WHERE status='queued')""")
        for field in ("file_unique_id", "sha256"):
            db.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS active_{field} ON sets({field})
                           WHERE {field} IS NOT NULL AND status IN ('queued','counted','estimated','unresolved')""")
    return db


def remember(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, str(value)))


def meta(db, key, default=""):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def progress(db, uid, day):
    goals = dict(
        db.execute(
            "SELECT day,target FROM goals WHERE uid=? AND day<=? ORDER BY day",
            (uid, day),
        )
    )
    reps = dict(
        db.execute(
            """SELECT day,sum(reps) FROM sets WHERE uid=? AND status='counted'
                             AND day<=? GROUP BY day""",
            (uid, day),
        )
    )
    today = reps.get(day, 0)
    target = balance = 0
    if goals:
        start = min(goals)
        # Jump between changes; missing calendar days still accrue their target.
        last = date.fromisoformat(start)
        for key in sorted({day, *goals, *(k for k in reps if k >= start)}):
            current = date.fromisoformat(key)
            balance += max(0, (current - last).days - 1) * target
            target = goals.get(key, target)
            if key == day:
                break
            balance = max(0, balance + target - reps.get(key, 0))
            last = current
    return dict(
        today=today,
        target=target,
        total=sum(reps.values()),
        remaining=max(0, target - today),
        debt=max(0, balance - max(0, today - target)),
    )


def set_goal(db, uid, day, target):
    active = db.execute(
        "SELECT 1 FROM goals WHERE uid=? AND day<=?", (uid, day)
    ).fetchone()
    effective = (
        (date.fromisoformat(day) + timedelta(days=1)).isoformat() if active else day
    )
    db.execute("INSERT OR REPLACE INTO goals VALUES(?,?,?)", (uid, effective, target))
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
        """INSERT INTO outbox(payload,status_for) VALUES (?,?)
           ON CONFLICT(status_for) DO UPDATE SET payload=excluded.payload, failed=0""",
        (json.dumps(data), reply if track_status else None),
    )


def reserve_bytes(db, job, digest):
    """Claim the downloaded bytes before inference, including after a worker restart."""
    with db:
        try:
            db.execute(
                "UPDATE sets SET sha256=? WHERE mid=? AND status='queued'",
                (digest, job["mid"]),
            )
        except sqlite3.IntegrityError:
            return {"status": "duplicate"}
        historic = db.execute(
            "SELECT reps,detail FROM sets WHERE sha256=? AND status='awaiting_origin'",
            (digest,),
        ).fetchone()
        if historic:
            if job["origin_kind"] != "forward":
                return {"status": "needs_origin"}
            return {
                **json.loads(historic[1] or "{}"),
                "status": "counted",
                "count": historic[0],
            }
    return None


def complete(db, job, result, chat):
    status = result.get("status")
    reps = result.get("count")
    if status == "counted" and (type(reps) is not int or reps < 0):
        status = "error"
    if status not in {
        "counted",
        "estimated",
        "unresolved",
        "error",
        "duplicate",
        "needs_origin",
    }:
        status = "error"
    with db:
        if status == "error" and job["attempts"] < 2:
            db.execute(
                "UPDATE sets SET attempts=attempts+1,ready=? WHERE mid=? AND status='queued'",
                (time.time() + 30 * (job["attempts"] + 1), job["mid"]),
            )
            return
        saved = db.execute(
            """UPDATE sets SET status=?,reps=?,estimate=?,detail=?,attempts=attempts+1
                              WHERE mid=? AND status='queued'""",
            (
                status,
                reps if status == "counted" else None,
                result.get("estimate"),
                json.dumps(
                    {
                        k: result[k]
                        for k in ("exercise_variant", "end_times_s", "quorum", "reason")
                        if k in result
                    }
                ),
                job["mid"],
            ),
        )
        if saved.rowcount:
            label = {
                "counted": f"Засчитано отжиманий: {reps}.",
                "error": "Не удалось обработать видео.",
                "duplicate": "Этот ролик уже принят. Повторного начисления нет.",
                "needs_origin": "Этот тестовый ролик ждёт пересылки с видимым автором.",
                "estimated": f"Предварительная оценка: {result.get('estimate')}. В зачёт не вошла.",
                "unresolved": "Уверенно посчитать повторы не удалось. В зачёт ничего не добавлено.",
            }[status]
            if job["origin_kind"] == "forward" and status == "counted":
                name = db.execute(
                    "SELECT name FROM people WHERE uid=?", (job["uid"],)
                ).fetchone()[0]
                label += f" Участник: {name}."
            post(
                db, chat, label, reply=job["mid"], topic=job["topic"], track_status=True
            )
