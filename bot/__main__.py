"""Local long-polling service. Run one instance per bot token."""

import hashlib
import json
import logging
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .analysis import best_effort_count
from .handlers import handle
from .ledger import (
    complete,
    connect,
    grant_automatic_rest,
    initialize,
    meta,
    remember,
    reserve_bytes,
)
from .telegram import Telegram, TelegramError

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("BOT_DATA_DIR", ROOT / ".local")).resolve()


def analyze_job(api, job, backend, cache, database):
    with tempfile.TemporaryDirectory(dir=DATA) as directory:
        path = Path(directory) / "video.mp4"
        api.download(job["file_id"], path)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        with closing(connect(database)) as db:
            if existing_result := reserve_bytes(db, job, digest):
                return existing_result
        return best_effort_count(path, backend, cache)


def deliver(api, db):
    for row in db.execute(
        """SELECT o.id,o.payload,o.status_for,o.react,s.status_message_id FROM outbox o
           LEFT JOIN sets s ON s.mid=o.status_for
           WHERE o.ready<=%s AND o.failed=0 ORDER BY o.id LIMIT 6""",
        (time.time(),),
    ).fetchall():
        payload = json.loads(row["payload"])
        status_id = row["status_message_id"]
        try:
            if status_id:
                api.call(
                    "editMessageText",
                    chat_id=payload["chat_id"],
                    message_id=status_id,
                    text=payload["text"],
                )
            elif row["react"]:
                api.call(
                    "setMessageReaction",
                    chat_id=payload["chat_id"],
                    message_id=row["status_for"],
                    reaction=[{"type": "emoji", "emoji": "👍"}],
                )
            else:
                sent = api.call("sendMessage", **payload)
                if row["status_for"] is not None:
                    status_id = sent["message_id"]
        except TelegramError as exc:
            if status_id and exc.status == 400:
                if "message is not modified" in exc.description:
                    with db.transaction():
                        db.execute("DELETE FROM outbox WHERE id=%s", (row["id"],))
                    continue
                if "message to edit not found" in exc.description:
                    with db.transaction():
                        db.execute(
                            "UPDATE sets SET status_message_id=NULL WHERE mid=%s",
                            (row["status_for"],),
                        )
                    continue
            terminal = exc.status in (400, 403)
            with db.transaction():
                db.execute(
                    "UPDATE outbox SET ready=%s,failed=%s WHERE id=%s",
                    (time.time() + max(5, exc.delay), int(terminal), row["id"]),
                )
            logging.warning("Notification delivery failed: status %s", exc.status)
            if not terminal:
                break
        else:
            with db.transaction():
                if status_id and not row["status_message_id"]:
                    db.execute(
                        "UPDATE sets SET status_message_id=%s WHERE mid=%s",
                        (status_id, row["status_for"]),
                    )
                db.execute("DELETE FROM outbox WHERE id=%s", (row["id"],))


def serve(api, db, group, zone, backend):
    def is_admin(chat, uid):
        try:
            member = api.call("getChatMember", chat_id=chat, user_id=uid)
        except TelegramError as exc:
            if exc.status in (400, 403):
                return False
            raise
        return member["status"] in {"creator", "administrator"}

    me = api.call("getMe")
    identity = f"{me['id']}/{group}/{zone.key}"
    if meta(db, "identity", identity) != identity:
        raise RuntimeError(
            "The database belongs to another bot, chat or timezone; use a different database."
        )
    with db.transaction():
        remember(db, "identity", identity)
        # Re-evaluate historical uncredited estimates with their original attribution.
        db.execute(
            "UPDATE sets SET status='queued', ready=0, attempts=0 WHERE status='estimated' AND estimate>=0"
        )
    cutoff = int(meta(db, "started_at", 0))
    if not cutoff:
        cutoff = int(time.time())
        with db.transaction():
            remember(db, "started_at", cutoff)
    username = me["username"]
    logging.info(
        "Connected as @%s for group polling with the %s engine", username, backend
    )
    miniapp_url = os.getenv("MINIAPP_URL", "").strip()
    command_revision = "4:reps" if miniapp_url else "4"
    if miniapp_url:
        from .web import start_web

        start_web(api, group, zone, port=18765)
    has_main_web_app = me.get("has_main_web_app", False)
    next_main_web_app_refresh = time.monotonic() + 60
    next_web_menu_attempt = 0
    next_menu_attempt = 0
    next_rest_attempt = 0
    future = job = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        while True:
            if miniapp_url and time.monotonic() >= next_main_web_app_refresh:
                delay = 60
                try:
                    has_main_web_app = api.call("getMe").get("has_main_web_app", False)
                except TelegramError as exc:
                    delay = max(delay, exc.delay)
                    logging.warning(
                        "Mini App status unavailable: status %s", exc.status
                    )
                next_main_web_app_refresh = time.monotonic() + delay
            if miniapp_url and time.time() >= next_web_menu_attempt:
                try:
                    api.call(
                        "setChatMenuButton",
                        menu_button={
                            "type": "web_app",
                            "text": "REPS",
                            "web_app": {"url": miniapp_url},
                        },
                    )
                    next_web_menu_attempt = float("inf")
                except TelegramError as exc:
                    next_web_menu_attempt = time.time() + max(60, exc.delay)
                    logging.warning("Mini App menu unavailable: status %s", exc.status)
            if (
                meta(db, "commands_revision") != command_revision
                and time.time() >= next_menu_attempt
            ):
                commands = [
                    {"command": name, "description": description}
                    for name, description in (
                        ("me", "Мой прогресс по упражнениям"),
                        ("goal", "Дневные цели по упражнениям"),
                        ("top", "Лидеры за всё время по упражнениям"),
                        ("daily", "Дневной прогресс группы по упражнениям"),
                        ("menu", "Кнопки и подсказки"),
                    )
                ]
                if miniapp_url:
                    commands.insert(
                        0, {"command": "reps", "description": "Открыть REPS"}
                    )
                try:
                    api.call(
                        "setMyCommands",
                        scope={"type": "chat", "chat_id": group},
                        commands=commands,
                    )
                except TelegramError as exc:
                    next_menu_attempt = time.time() + max(300, exc.delay)
                else:
                    with db.transaction():
                        remember(db, "commands_revision", command_revision)
            if future and future.done():
                try:
                    result = future.result()
                except Exception as exc:
                    logging.warning("Analysis failed: %s", type(exc).__name__)
                    result = {"status": "error", "reason": type(exc).__name__}
                complete(
                    db,
                    job,
                    result,
                    group,
                )
                future = None
            if future is None:
                job = db.execute(
                    "SELECT * FROM sets WHERE status='queued' AND ready<=%s ORDER BY sent,mid LIMIT 1",
                    (time.time(),),
                ).fetchone()
                if job:
                    future = pool.submit(
                        analyze_job,
                        api,
                        dict(job),
                        backend,
                        DATA / "judges",
                        "",
                    )
            deliver(api, db)
            offset = (
                int(meta(db, "offset", 0))
                if time.time() - int(meta(db, "last_update", 0)) < 6 * 86400
                else 0
            )
            try:
                updates = api.call(
                    "getUpdates",
                    offset=offset,
                    timeout=2 if future else 10,
                    allowed_updates=["message", "callback_query"],
                )
                for update in updates:
                    if update.get("message", {}).get("date", cutoff) < cutoff:
                        with db.transaction():
                            remember(db, "offset", update["update_id"] + 1)
                            remember(db, "last_update", int(time.time()))
                        continue
                    cb = handle(
                        db,
                        update,
                        group=group,
                        is_admin=is_admin,
                        zone=zone,
                        username=username,
                        miniapp_url=miniapp_url,
                        has_main_web_app=has_main_web_app,
                    )
                    if cb:
                        try:
                            api.call("answerCallbackQuery", callback_query_id=cb)
                        except TelegramError:
                            pass
                # Drain Telegram's backlog before deciding which closed days were missed.
                if len(updates) < 100 and time.monotonic() >= next_rest_attempt:
                    grant_automatic_rest(db, datetime.now(zone).date().isoformat())
                    next_rest_attempt = time.monotonic() + 60
                Path("/tmp/pushups-last-poll").touch()
            except TelegramError as exc:
                logging.warning("Polling failed: status %s", exc.status)
                if exc.status in (401, 404):
                    raise
                time.sleep(max(exc.delay, 5))


def main():
    os.umask(0o077)
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    group = int(os.environ["GROUP_CHAT_ID"])
    if group >= 0:
        raise ValueError("GROUP_CHAT_ID must be a signed Telegram group ID")
    zone = ZoneInfo(os.getenv("BOT_TIMEZONE", "Europe/Warsaw"))
    backend = os.getenv("COUNTER_BACKEND", "api")
    if backend not in ("api", "offline"):
        raise ValueError("Invalid COUNTER_BACKEND")
    if backend == "api" and not os.getenv("OPENAI_API_KEY"):
        raise ValueError("The API backend requires OPENAI_API_KEY")
    api = Telegram(os.environ["TELEGRAM_BOT_TOKEN"])
    with closing(connect()) as db:
        if not db.execute(
            "SELECT pg_try_advisory_lock(84039261) AS acquired"
        ).fetchone()["acquired"]:
            raise RuntimeError("Another worker owns this database")
        initialize(db)
        serve(api, db, group, zone, backend)


if __name__ == "__main__":
    main()
