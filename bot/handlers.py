"""Handle one Telegram update and acknowledge it only after committing its effects."""

import hmac
import time
from datetime import datetime

from .ledger import meta, post, progress, remember, set_goal

MENU = [
    [
        {"text": "Мой прогресс", "callback_data": "me"},
        {"text": "Лидеры", "callback_data": "top:0"},
    ],
    [{"text": "Дневная цель", "callback_data": "goal"}],
]
HELP = (
    "Пришли видеокружок или видео с отжиманиями. Я запишу подтверждённые повторы.\n"
    "/goal 100 — задать свою цель\n/me — прогресс и долг\n/top — таблица участников"
)


def stats_text(db, uid, day):
    s = progress(db, uid, day)
    parts = [f"Сегодня: {s['today']}. Всего: {s['total']}."]
    if s["target"]:
        parts += [
            f"Цель: {s['target']}. "
            + (
                f"Осталось сегодня: {s['remaining']}."
                if s["remaining"]
                else "Цель выполнена."
            ),
            f"Долг за прошлые дни: {s['debt']}.",
        ]
    else:
        parts.append("Дневная цель пока не задана. Пример: /goal 100")
    return "\n".join(parts)


def leaderboard(db, day, page):
    rows = db.execute(
        """SELECT p.name,COALESCE(SUM(s.reps),0) AS total,
        COALESCE(SUM(CASE WHEN s.day=? THEN s.reps END),0) AS today
        FROM people p LEFT JOIN sets s ON p.uid=s.uid AND s.status='counted' AND s.day<=?
        GROUP BY p.uid ORDER BY total DESC,today DESC,p.name,p.uid LIMIT 16 OFFSET ?""",
        (day, day, page * 15),
    ).fetchall()
    lines = ["Лидеры · всего / сегодня"]
    lines += [
        f"{page * 15 + i}. {r['name']} — {r['total']} / {r['today']}"
        for i, r in enumerate(rows[:15], 1)
    ]
    pages = []
    if page:
        pages.append({"text": "←", "callback_data": f"top:{page - 1}"})
    if len(rows) > 15:
        pages.append({"text": "→", "callback_data": f"top:{page + 1}"})
    return "\n".join(lines), ([pages] if pages else []) + MENU


def handle(db, update, *, mode, group, code, zone, username):
    callback = update.get("callback_query", {})
    msg = callback.get("message") or update.get("message") or {}
    chat = msg.get("chat", {})
    actor = callback.get("from") or msg.get("from") or {}
    uid, cid = actor.get("id"), chat.get("id")
    with db:
        remember(db, "offset", update["update_id"] + 1)
        remember(db, "last_update", int(time.time()))
        if (
            not uid
            or actor.get("is_bot")
            or not cid
            or (not callback and msg.get("sender_chat"))
        ):
            return
        words = (msg.get("text") or "").split()
        cmd, _, mention = (words[0].lower() if words else "").partition("@")
        if mention and mention != username.lower():
            return
        if mode == "private":
            if chat["type"] != "private" or uid != cid:
                return
            owner = meta(db, "owner")
            if (
                not owner
                and cmd == "/start"
                and len(words) == 2
                and code
                and hmac.compare_digest(words[1].encode(), code.encode())
            ):
                remember(db, "owner", uid)
                owner = str(uid)
            if owner != str(uid):
                if cmd == "/start":
                    post(db, cid, "Для привязки открой личную ссылку с тестового Mac.")
                return
        elif chat["type"] not in {"group", "supergroup"} or group != cid:
            return
        key = "c:" + callback["id"] if callback else f"m:{cid}:{msg['message_id']}"
        if not db.execute("INSERT OR IGNORE INTO seen VALUES(?)", (key,)).rowcount:
            return
        video = msg.get("video_note") or msg.get("video")
        if (
            not callback
            and not video
            and cmd not in {"/start", "/help", "/menu", "/goal", "/me", "/top"}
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
                (file_unique_id=? OR file_id=?) AND status NOT IN ('error','needs_origin')
                ORDER BY (status='awaiting_origin') ASC LIMIT 1""",
                (unique, video["file_id"]),
            ).fetchone()
            if previous and (previous["status"] != "awaiting_origin" or not origin):
                text = (
                    "Этот тестовый ролик ждёт пересылки с видимым автором."
                    if previous["status"] == "awaiting_origin"
                    else "Этот ролик уже принят. Повторного начисления нет."
                )
                post(db, cid, text, reply=msg["message_id"], topic=topic)
                return
        name = " ".join(
            (author.get(k) or "").strip() for k in ("first_name", "last_name")
        ).strip()
        db.execute(
            "INSERT OR REPLACE INTO people VALUES(?,?)",
            (author["id"], " ".join((name or str(author["id"])).split())[:100]),
        )
        if submission:
            db.execute(
                """INSERT INTO sets(mid,uid,sent,day,file_id,topic,submitted_by,received_at,
                          origin_kind,file_unique_id) VALUES(?,?,?,?,?,?,?,?,?,?)""",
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
        buttons = MENU
        if action == "me":
            answer = stats_text(db, uid, day)
        elif action == "top" or (
            isinstance(action, str)
            and action.startswith("top:")
            and action[4:].isdigit()
            and len(action) < 12
        ):
            answer, buttons = leaderboard(
                db, day, int(action[4:]) if ":" in action else 0
            )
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
        post(db, cid, answer, buttons=buttons, topic=topic)
        return callback.get("id")
