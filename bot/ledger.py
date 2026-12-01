"""Transactional input, work queue and per-participant daily balances."""

import json
import time
from datetime import date, timedelta
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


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


def progress(db, uid, day):
    return group_progress(db, [uid], day)[uid]


def group_progress(db, uids, day):
    goals = {uid: {} for uid in uids}
    reps = {uid: {} for uid in uids}
    for row in db.execute(
        "SELECT uid,day,target FROM goals WHERE uid=ANY(%s) AND day<=%s",
        (uids, day),
    ):
        goals[row["uid"]][row["day"]] = row["target"]
    for row in db.execute(
        """SELECT uid,day,sum(reps) AS total FROM sets
           WHERE uid=ANY(%s) AND status='counted' AND day<=%s GROUP BY uid,day""",
        (uids, day),
    ):
        reps[row["uid"]][row["day"]] = row["total"]
    return {uid: _balance(goals[uid], reps[uid], day) for uid in uids}


def _balance(goals, reps, day):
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
        "SELECT 1 FROM goals WHERE uid=%s AND day<=%s", (uid, day)
    ).fetchone()
    effective = (
        (date.fromisoformat(day) + timedelta(days=1)).isoformat() if active else day
    )
    db.execute(
        "INSERT INTO goals VALUES(%s,%s,%s) ON CONFLICT(uid,day) DO UPDATE SET target=excluded.target",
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
    if status in {"counted", "estimated"} and (type(reps) is not int or reps < 0):
        status = "error"
    if status not in {
        "counted",
        "estimated",
        "unresolved",
        "error",
        "duplicate",
    }:
        status = "error"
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
                "counted" if status == "estimated" else status,
                reps if status in {"counted", "estimated"} else None,
                estimate if status == "estimated" else None,
                json.dumps(
                    {
                        k: result[k]
                        for k in (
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
            label = {
                "counted": f"Засчитано отжиманий: {reps}.",
                "error": "Не удалось обработать видео.",
                "duplicate": "Этот ролик уже принят. Повторного начисления нет.",
                "estimated": f"Засчитано по оценке: {reps}.",
                "unresolved": "Уверенно посчитать повторы не удалось. В зачёт ничего не добавлено.",
            }[status]
            if job["origin_kind"] == "forward" and status in {"counted", "estimated"}:
                name = db.execute(
                    "SELECT name FROM people WHERE uid=%s", (job["uid"],)
                ).fetchone()["name"]
                label += f" Участник: {name}."
            post(
                db, chat, label, reply=job["mid"], topic=job["topic"], track_status=True
            )
