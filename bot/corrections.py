"""Owner-entered counts for existing submissions in the configured group."""

import json
import time

from psycopg import errors, sql

from .ledger import post, recognition_detail, reconcile_completed_rest

LABELS = {"pushup": "отжиманий", "squat": "приседаний"}
# Errors release the duplicate guards so that a failed video can be resubmitted.
# Only restore one with a durable duplicate key and no active replacement.
REVIEWABLE = """
    (s.status='unresolved' OR (s.status='error'
        AND (s.sha256 IS NOT NULL OR s.file_unique_id IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM sets other WHERE other.mid<>s.mid
            AND other.status IN ('queued','counted','estimated','unresolved')
            AND (other.file_id=s.file_id OR other.file_unique_id=s.file_unique_id
                 OR other.sha256=s.sha256))))
    AND NOT EXISTS (SELECT 1 FROM squat_credits c WHERE c.mid=s.mid)
"""


def pending_reviews(db, uid):
    return db.execute(
        f"""SELECT s.mid AS id,s.sent,s.day FROM sets s WHERE s.uid=%s AND {REVIEWABLE}
            ORDER BY s.sent DESC,s.mid DESC""",
        (uid,),
    ).fetchall()


def correct_set(
    db,
    chat,
    uid,
    *,
    mid=None,
    status_id=None,
    reps=None,
    exercise=None,
    reply_id=None,
    choice_id=None,
):
    """A Mini App request may resolve a refusal; only a new Telegram reply may revise a credit."""
    if (mid is not None or exercise is not None) and exercise not in (
        "pushup",
        "squat",
    ):
        return "invalid"
    if choice_id is None and (type(reps) is not int or not 0 <= reps <= 999999):
        return "invalid"
    web = mid is not None
    key = sql.Identifier("mid" if web else "status_message_id")
    with db.transaction():
        row = db.execute(
            sql.SQL("""SELECT s.*,p.name FROM sets s JOIN people p USING(uid)
            WHERE s.{}=%s AND s.uid=%s FOR UPDATE OF s""").format(key),
            (mid if web else status_id, uid),
        ).fetchone()
        if not row:
            return "unavailable"
        mid = row["mid"]
        # Read dependent credit after the row lock, including a concurrent writer's commit.
        squat = db.execute(
            "SELECT reps,estimated FROM squat_credits WHERE mid=%s", (mid,)
        ).fetchone()
        current = "squat" if squat else "pushup" if row["status"] == "counted" else None
        old = squat["reps"] if squat else row["reps"]
        detail = recognition_detail(row["detail"])
        if (
            not current
            and not db.execute(
                f"SELECT 1 FROM sets s WHERE s.mid=%s AND {REVIEWABLE}", (mid,)
            ).fetchone()
        ):
            return "unavailable"
        pending = detail.get("manual_choice", {})
        if choice_id is not None:
            if current or choice_id != pending.get("reply_id"):
                return "stale"
            reps = pending["reps"]
        elif reply_id is not None:
            if reply_id <= detail.get("last_manual_reply", 0):
                return "stale"
            detail["last_manual_reply"] = reply_id
        if current and web:
            return (
                "saved"
                if detail.get("corrected_by") == uid
                and exercise == current
                and reps == old
                else "stale"
            )
        if current and exercise and current != exercise:
            post(
                db,
                chat,
                "Упражнение уже записано. Чтобы изменить число повторов, ответьте числом на результат бота.",
                reply=reply_id,
                topic=row["topic"],
            )
            return "invalid"
        exercise = current or exercise
        if exercise is None:
            _ask_exercise(db, chat, row, detail, reply_id, reps)
            return "choose"

        detail.pop("manual_choice", None)
        if detail.get("corrected_by") == uid and current == exercise and old == reps:
            db.execute(
                "UPDATE sets SET detail=%s WHERE mid=%s", (json.dumps(detail), mid)
            )
            return "saved"
        return _record_count(
            db, chat, row, detail, squat, exercise, reps, reply_id or choice_id
        )


def _ask_exercise(db, chat, row, detail, reply_id, reps):
    mid = row["mid"]
    detail["manual_choice"] = {"reply_id": reply_id, "reps": reps}
    db.execute("UPDATE sets SET detail=%s WHERE mid=%s", (json.dumps(detail), mid))
    post(
        db,
        chat,
        f"Какое упражнение записать? Повторов: {reps}.",
        buttons=[
            [
                {"text": label, "callback_data": f"manual:{reply_id}:{key}"}
                for key, label in (
                    ("pushup", "Отжимания"),
                    ("squat", "Приседания"),
                )
            ]
        ],
        reply=mid,
        topic=row["topic"],
        track_status=True,
    )


def _record_count(db, chat, row, detail, squat, exercise, reps, reply_id):
    mid, uid = row["mid"], row["uid"]
    change = {
        "source": "telegram" if reply_id is not None else "mini_app",
        "by": uid,
        "at": int(time.time()),
        "previous": squat["reps"] if squat else row["reps"],
        "new": reps,
        "exercise": exercise,
        "previous_status": row["status"],
        "previous_estimated": squat["estimated"]
        if squat
        else row["estimate"] is not None,
        "previous_confidence": detail.pop("count_confidence", None),
    }
    if reply_id is not None:
        change["reply_id"] = reply_id
    detail.setdefault("manual_changes", []).append(change)
    detail["corrected_by"] = uid
    db.execute("SELECT uid FROM people WHERE uid=%s FOR NO KEY UPDATE", (uid,))
    try:
        with db.transaction():
            db.execute(
                """UPDATE sets SET status=%s,reps=%s,estimate=NULL,detail=%s WHERE mid=%s""",
                (
                    "unresolved" if exercise == "squat" else "counted",
                    None if exercise == "squat" else reps,
                    json.dumps(detail),
                    mid,
                ),
            )
    except errors.UniqueViolation:
        # A replacement video claimed the failed submission's media first.
        return "unavailable"
    if exercise == "squat":
        db.execute(
            """INSERT INTO squat_credits(mid,reps,estimated) VALUES(%s,%s,false)
            ON CONFLICT(mid) DO UPDATE SET reps=excluded.reps,estimated=false""",
            (mid, reps),
        )
    reconcile_completed_rest(db, uid, row["day"])
    text = f"Записано {LABELS[exercise]}: {reps}. По данным автора."
    if row["origin_kind"] == "forward":
        text += f" Участник: {row['name']}."
    post(db, chat, text, buttons=[], reply=mid, topic=row["topic"], track_status=True)
    return "saved"
