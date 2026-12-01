"""Handle one Telegram update and acknowledge it only after committing its effects."""

import time
from datetime import datetime

from .ledger import group_progress, post, progress, remember, set_goal

MENU = [
    [
        {"text": "Мой прогресс", "callback_data": "me"},
        {"text": "Дневная цель", "callback_data": "goal"},
    ],
    [
        {"text": "Лидеры", "callback_data": "top:0"},
        {"text": "Дневной прогресс", "callback_data": "daily:0"},
    ],
]
HELP = (
    "Пришли видеокружок или видео с отжиманиями. Я посчитаю повторы и запишу результат.\n"
    "/goal 100 — задать свою цель\n/me — прогресс и долг\n/top — лидеры за всё время\n/daily — дневной прогресс группы"
)


def stats_text(db, uid, day):
    s = progress(db, uid, day)
    today = f"Сегодня: {s['today']}"
    if s["target"]:
        parts = [
            f"{today} из {s['target']}.",
            f"Осталось сегодня: {s['remaining']}."
            if s["remaining"]
            else "Цель выполнена.",
            f"Долг за прошлые дни: {s['debt']}.",
        ]
    else:
        parts = [f"{today}.", "Дневная цель пока не задана."]
    parts.append(f"Всего: {s['total']}.")
    return "\n".join(parts)


def leaderboard(db, day, page, view="top"):
    daily = view == "daily"
    if daily:
        score_day = "s.day = %s"
    else:
        score_day = "s.day <= %s"
    rows = db.execute(
        f"""SELECT p.uid,p.name,COALESCE(SUM(s.reps),0) AS score
            FROM people p LEFT JOIN sets s ON p.uid=s.uid AND s.status='counted' AND {score_day}
            GROUP BY p.uid ORDER BY score DESC,p.name,p.uid LIMIT 16 OFFSET %s""",
        (day, page * 15),
    ).fetchall()
    balances = group_progress(db, [row["uid"] for row in rows[:15]], day)
    lines = ["Дневной прогресс" if daily else "Лидеры за всё время"]
    for rank, row in enumerate(rows[:15], page * 15 + 1):
        s = balances[row["uid"]]
        if daily:
            info = f"сегодня {s['today']}"
            if s["target"]:
                info += f" из {s['target']} · осталось {s['remaining']}"
        else:
            info = f"всего {s['total']}"
            if s["target"]:
                info += f" · осталось сегодня {s['remaining']} · долг за прошлые дни {s['debt']}"
        if not s["target"]:
            info += " · цель не задана"
        lines.append(f"{rank}. {row['name']} — {info}")
    pages = []
    if page:
        pages.append({"text": "←", "callback_data": f"{view}:{page - 1}"})
    if len(rows) > 15:
        pages.append({"text": "→", "callback_data": f"{view}:{page + 1}"})
    return "\n".join(lines), ([pages] if pages else []) + MENU


def handle(db, update, *, group, zone, username):
    callback = update.get("callback_query", {})
    msg = callback.get("message") or update.get("message") or {}
    chat = msg.get("chat", {})
    actor = callback.get("from") or msg.get("from") or {}
    uid, cid = actor.get("id"), chat.get("id")
    with db.transaction():
        remember(db, "offset", update["update_id"] + 1)
        remember(db, "last_update", int(time.time()))
        if (
            not uid
            or actor.get("is_bot")
            or not cid
            or (not callback and msg.get("sender_chat"))
        ):
            return
        words = [] if callback else (msg.get("text") or "").split()
        cmd, _, mention = (words[0].lower() if words else "").partition("@")
        if mention and mention != username.lower():
            return
        if chat["type"] not in {"group", "supergroup"} or group != cid:
            return
        key = "c:" + callback["id"] if callback else f"m:{cid}:{msg['message_id']}"
        if not db.execute(
            "INSERT INTO seen VALUES(%s) ON CONFLICT DO NOTHING", (key,)
        ).rowcount:
            return
        video = msg.get("video_note") or msg.get("video")
        if (
            not callback
            and not video
            and cmd
            not in {"/start", "/help", "/menu", "/goal", "/me", "/top", "/daily"}
        ):
            return
        received = int(time.time()) if callback else msg["date"]
        stamp = received
        topic = msg.get("message_thread_id") if msg.get("is_topic_message") else None
        submission = video and not callback
        author = actor
        origin = msg.get("forward_origin") if submission else None
        if origin is not None:
            author = origin.get("sender_user") or {}
            if (
                origin.get("type") != "user"
                or not author.get("id")
                or author.get("is_bot")
            ):
                post(
                    db,
                    cid,
                    "Telegram не указал аккаунт автора этой пересылки. Подход не засчитан.",
                    reply=msg["message_id"],
                    topic=topic,
                )
                return
            stamp = origin["date"]
        day = datetime.fromtimestamp(stamp, zone).date().isoformat()
        if submission:
            unique = video.get("file_unique_id")
            previous = db.execute(
                """SELECT status FROM sets WHERE
                (file_unique_id=%s OR file_id=%s) AND status <> 'error' LIMIT 1""",
                (unique, video["file_id"]),
            ).fetchone()
            if previous:
                text = "Этот ролик уже принят. Повторного начисления нет."
                post(db, cid, text, reply=msg["message_id"], topic=topic)
                return
        name = " ".join(
            (author.get(k) or "").strip() for k in ("first_name", "last_name")
        ).strip()
        name = " ".join((name or str(author["id"])).split())[:100]
        db.execute(
            "INSERT INTO people VALUES(%s,%s) ON CONFLICT(uid) DO UPDATE SET name=excluded.name",
            (author["id"], name),
        )
        if submission:
            db.execute(
                """INSERT INTO sets(mid,uid,sent,day,file_id,topic,submitted_by,received_at,
                          origin_kind,file_unique_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    msg["message_id"],
                    author["id"],
                    stamp,
                    day,
                    video["file_id"],
                    topic,
                    uid,
                    received,
                    "forward" if origin else "direct",
                    unique,
                ),
            )
            post(
                db,
                cid,
                "Считаю повторы…",
                track_status=True,
                reply=msg["message_id"],
                topic=topic,
            )
            return
        action = callback.get("data") if callback else cmd.lstrip("/")
        view, _, page = (action or "").partition(":")
        buttons = MENU
        if action == "me":
            answer = stats_text(db, uid, day)
        elif view in ("top", "daily") and (
            action == view or (page.isascii() and page.isdigit() and len(page) <= 7)
        ):
            answer, buttons = leaderboard(db, day, int(page or "0"), view)
        elif action == "goal":
            if (
                not callback
                and len(words) == 2
                and words[1].isascii()
                and words[1].isdigit()
                and 0 < len(words[1]) <= 6
                and int(words[1]) > 0
            ):
                target = int(words[1])
                effective = set_goal(db, uid, day, target)
                answer = f"Дневная цель — {target}. Действует с {effective}."
            else:
                answer = (
                    stats_text(db, uid, day)
                    + "\nЧтобы задать цель, отправь /goal и число, например /goal 100."
                )
        else:
            answer = HELP
        if action in ("me", "goal"):
            requester = f"@{actor['username']}" if actor.get("username") else name
            answer = f"{requester}\n{answer}"
        post(db, cid, answer, buttons=buttons, topic=topic)
        return callback.get("id")
