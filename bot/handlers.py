"""Handle one Telegram update and acknowledge it only after committing its effects."""

import re
import time
from datetime import datetime

from .corrections import correct_set
from .ledger import (
    group_progress,
    post,
    progress,
    ranking,
    reconcile_completed_rest,
    remember,
    set_goal,
)

EXERCISES = {"pushup": "Отжимания", "squat": "Приседания"}
MENU = [
    [
        {"text": "Мой прогресс", "callback_data": "me"},
        {"text": "Дневные цели", "callback_data": "goal"},
    ],
    [
        {"text": "Лидеры", "callback_data": "top:0"},
        {"text": "Дневной прогресс", "callback_data": "daily:0"},
    ],
]
GOAL_HELP = (
    "Для отжиманий: /goal 100. Для приседаний: /goal squat 100.\n"
    "Обе цели: /goal pushup 50 squat 100.\n"
    "Отключить цель: /goal pushup off или /goal squat off.\n"
    "Перейти на приседания: /goal pushup off squat 100."
)
HELP = (
    "Пришли видеокружок или видео с отжиманиями либо приседаниями. "
    "Я посчитаю повторы и запишу результат.\n"
    + GOAL_HELP
    + "\n/me — прогресс и долг\n/top — лидеры за всё время\n/daily — дневной прогресс группы"
)


def reps_keyboard(username, has_main_web_app):
    launch_param = "startapp" if has_main_web_app else "start"
    return [
        [
            {
                "text": "Открыть REPS",
                "url": f"https://t.me/{username}?{launch_param}=reps",
            }
        ]
    ]


def stats_text(db, uid, day, exercise=None):
    if exercise is None:
        return "\n\n".join(stats_text(db, uid, day, key) for key in EXERCISES)
    s = progress(db, uid, day, exercise)
    today = f"Сегодня: {s['today']}"
    if s["is_rest_day"]:
        parts = [f"{today}.", "День отдыха."]
    elif s["training_attended"]:
        status = (
            "Цель выполнена тренировкой." if s["target"] else "Тренировка подтверждена."
        )
        parts = [f"{today}.", status]
    elif s["target"]:
        parts = [
            f"{today} из {s['target']}.",
            f"Осталось сегодня: {s['remaining']}."
            if s["remaining"]
            else "Цель выполнена.",
        ]
    else:
        status = (
            "Цель отключена."
            if s["goal_configured"]
            else "Дневная цель пока не задана."
        )
        parts = [f"{today}.", status]
    if s["is_training_day"] and not s["is_rest_day"] and not s["training_attended"]:
        parts.append("Тренировка по расписанию. Отметить посещение можно в REPS.")
    if s["target"] or s["debt"]:
        parts.append(f"Долг за прошлые дни: {s['debt']}.")
    parts.append(f"Всего: {s['total']}.")
    return "\n".join([EXERCISES[exercise], *parts])


def ranking_action(view, exercise, page):
    if exercise == "pushup":
        return f"{view}:{page}"
    return f"{view}:{exercise}:{page}"


def leaderboard(db, day, page, view="top", exercise="pushup"):
    daily = view == "daily"
    rows = ranking(db, day, page, daily=daily, exercise=exercise)
    balances = group_progress(db, [row["uid"] for row in rows[:15]], day, exercise)
    title = "Дневной прогресс" if daily else "Лидеры за всё время"
    lines = [f"{title} · {EXERCISES[exercise]}"]
    for rank, row in enumerate(rows[:15], page * 15 + 1):
        s = balances[row["uid"]]
        if daily:
            info = f"сегодня {s['today']}"
            if s["target"] and not s["training_attended"]:
                info += f" из {s['target']} · осталось {s['remaining']}"
        else:
            info = f"всего {s['total']}"
            if s["target"] and not s["training_attended"]:
                info += f" · осталось сегодня {s['remaining']}"
            if s["target"] or s["debt"]:
                info += f" · долг за прошлые дни {s['debt']}"
        if s["is_rest_day"]:
            info += " · день отдыха"
        elif s["training_attended"]:
            info += " · тренировка засчитана"
        elif not s["target"]:
            info += " · цель отключена" if s["goal_configured"] else " · цель не задана"
        lines.append(f"{rank}. {row['name']} — {info}")
    pages = []
    if page:
        pages.append(
            {"text": "←", "callback_data": ranking_action(view, exercise, page - 1)}
        )
    if len(rows) > 15:
        pages.append(
            {"text": "→", "callback_data": ranking_action(view, exercise, page + 1)}
        )
    exercises = [
        {"text": label, "callback_data": ranking_action(view, key, 0)}
        for key, label in EXERCISES.items()
    ]
    return "\n".join(lines), ([pages] if pages else []) + [exercises] + MENU


def goal_targets(args):
    if len(args) == 1:
        args = ["pushup", *args]
    if len(args) not in (2, 4):
        return {}
    targets = {}
    for exercise, value in zip(args[::2], args[1::2]):
        if exercise not in EXERCISES or exercise in targets:
            return {}
        if value == "off":
            value = "0"
        if not (value.isascii() and value.isdigit() and len(value) <= 6):
            return {}
        targets[exercise] = int(value)
    return targets


def goal_reply(db, uid, day, args):
    targets = goal_targets(args)
    if not targets:
        return stats_text(db, uid, day) + "\n\n" + GOAL_HELP
    lines = []
    for exercise, target in targets.items():
        effective = set_goal(db, uid, day, target, exercise)
        label = EXERCISES[exercise]
        if target:
            lines.append(f"{label} · Дневная цель — {target}. Действует с {effective}.")
        else:
            lines.append(f"{label} · Дневная цель отключена с {effective}.")
    reconcile_completed_rest(db, uid, day)
    return "\n".join(lines)


def handle(
    db,
    update,
    *,
    group,
    zone,
    username,
    miniapp_url="",
    has_main_web_app=False,
):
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
        if miniapp_url and chat["type"] == "private" and cid == uid and cmd == "/start":
            if db.execute(
                "INSERT INTO seen VALUES(%s) ON CONFLICT DO NOTHING",
                (f"m:{cid}:{msg['message_id']}",),
            ).rowcount:
                post(
                    db,
                    cid,
                    "Здесь можно посмотреть тренировки и изменить свои цели.",
                    buttons=[
                        [{"text": "Открыть REPS", "web_app": {"url": miniapp_url}}]
                    ],
                )
            return
        if chat["type"] not in {"group", "supergroup"} or group != cid:
            return
        key = "c:" + callback["id"] if callback else f"m:{cid}:{msg['message_id']}"
        if not db.execute(
            "INSERT INTO seen VALUES(%s) ON CONFLICT DO NOTHING", (key,)
        ).rowcount:
            return
        video = msg.get("video_note") or msg.get("video")
        topic = msg.get("message_thread_id") if msg.get("is_topic_message") else None
        target = msg.get("reply_to_message") or {}
        if callback and (callback.get("data") or "").startswith("manual:"):
            choice = re.fullmatch(
                r"manual:([0-9]{1,16}):(pushup|squat)", callback["data"]
            )
            if choice:
                correct_set(
                    db,
                    cid,
                    uid,
                    status_id=msg["message_id"],
                    choice_id=int(choice[1]),
                    exercise=choice[2],
                )
            return callback["id"]
        if (
            not callback
            and not video
            and not msg.get("forward_origin")
            and target.get("message_id")
        ):
            match = re.fullmatch(
                r"([0-9]{1,6})(?:\s+(отжимани(?:й|я|е)|приседани(?:й|я|е)))?",
                (msg.get("text") or "").strip().lower(),
            )
            if match:
                kind = match[2]
                exercise = (
                    ("pushup" if kind.startswith("отжим") else "squat")
                    if kind
                    else None
                )
                correct_set(
                    db,
                    cid,
                    uid,
                    status_id=target["message_id"],
                    reps=int(match[1]),
                    exercise=exercise,
                    reply_id=msg["message_id"],
                )
                return
        if cmd == "/reps" and not video:
            if miniapp_url:
                post(
                    db,
                    cid,
                    "REPS · Дневник тренировок",
                    buttons=reps_keyboard(username, has_main_web_app),
                    topic=topic,
                )
            else:
                post(db, cid, "REPS пока недоступен.", topic=topic)
            return
        if (
            not callback
            and not video
            and cmd
            not in {"/start", "/help", "/menu", "/goal", "/me", "/top", "/daily"}
        ):
            return
        received = int(time.time()) if callback else msg["date"]
        stamp = received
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
                (file_unique_id=%s OR file_id=%s) AND status NOT IN ('error','duplicate') LIMIT 1""",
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
            return
        action = callback.get("data") if callback else cmd.lstrip("/")
        view, *params = (action or "").split(":")
        if not callback:
            params = [arg.lower() for arg in words[1:]]
        exercise = None
        if params and params[0] in EXERCISES:
            exercise, *params = params
        buttons = MENU
        if view == "me" and not params:
            answer = stats_text(db, uid, day, exercise)
        elif view in ("top", "daily") and (
            not params
            or (
                callback
                and len(params) == 1
                and params[0].isascii()
                and params[0].isdigit()
                and len(params[0]) <= 7
            )
        ):
            page = int(params[0]) if params else 0
            answer, buttons = leaderboard(db, day, page, view, exercise or "pushup")
        elif action == "goal":
            answer = goal_reply(db, uid, day, [arg.lower() for arg in words[1:]])
        else:
            answer = HELP
        if view in ("me", "goal"):
            requester = f"@{actor['username']}" if actor.get("username") else name
            answer = f"{requester}\n{answer}"
        if miniapp_url:
            buttons = buttons + reps_keyboard(username, has_main_web_app)
        post(db, cid, answer, buttons=buttons, topic=topic)
        return callback.get("id")
