"""Local long-polling service. Run one instance per bot token."""

import fcntl
import hashlib
import json
import logging
import os
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

from .handlers import handle
from .ledger import complete, connect, meta, remember, reserve_bytes
from .telegram import Telegram, TelegramError

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("BOT_DATA_DIR", ROOT / ".local")).resolve()


def analyze_job(api, job, backend, cache, database):
    from pushup_counter import count_video

    with tempfile.TemporaryDirectory(dir=DATA) as directory:
        path = Path(directory) / "video.mp4"
        api.download(job["file_id"], path)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        with closing(sqlite3.connect(database)) as db:
            if existing_result := reserve_bytes(db, job, digest):
                return existing_result
        result = count_video(path, backend=backend, cache_dir=cache)
        if result.get("technical_errors") and result["status"] != "counted":
            return {"status": "error", "reason": "engine_dependency_or_provider_error"}
        return result


def deliver(api, db):
    for row in db.execute(
        """SELECT o.id,o.payload,o.status_for,s.status_message_id FROM outbox o
           LEFT JOIN sets s ON s.mid=o.status_for
           WHERE o.ready<=? AND o.failed=0 ORDER BY o.id LIMIT 6""",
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
            else:
                sent = api.call("sendMessage", **payload)
                if row["status_for"] is not None:
                    status_id = sent["message_id"]
        except TelegramError as exc:
            if status_id and exc.status == 400:
                if "message is not modified" in exc.description:
                    with db:
                        db.execute("DELETE FROM outbox WHERE id=?", (row["id"],))
                    continue
                if "message to edit not found" in exc.description:
                    with db:
                        db.execute(
                            "UPDATE sets SET status_message_id=NULL WHERE mid=?",
                            (row["status_for"],),
                        )
                    continue
            terminal = exc.status in (400, 403)
            with db:
                db.execute(
                    "UPDATE outbox SET ready=?,failed=? WHERE id=?",
                    (time.time() + max(5, exc.delay), int(terminal), row["id"]),
                )
            logging.warning("Reply delivery failed: status %s", exc.status)
            if not terminal:
                break
        else:
            with db:
                if status_id and not row["status_message_id"]:
                    db.execute(
                        "UPDATE sets SET status_message_id=? WHERE mid=?",
                        (status_id, row["status_for"]),
                    )
                db.execute("DELETE FROM outbox WHERE id=?", (row["id"],))


def serve(api, db, mode, group, code, zone, backend):
    me = api.call("getMe")
    identity = f"{me['id']}/{mode}/{group if mode == 'group' else ''}/{zone.key}"
    if meta(db, "identity", identity) != identity:
        raise RuntimeError(
            "The database belongs to another bot, chat or timezone; use a different data directory."
        )
    with db:
        remember(db, "identity", identity)
    username = me["username"]
    logging.info("Connected as @%s in %s mode", username, mode)
    if mode == "private":
        (DATA / "open-bot.url").write_text(
            f"[InternetShortcut]\nURL=https://t.me/{username}?start={code}\n"
        )
    next_menu_attempt = 0
    future = job = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        while True:
            menu_chat = group if mode == "group" else meta(db, "owner")
            if (
                menu_chat
                and not meta(db, "commands_v1")
                and time.time() >= next_menu_attempt
            ):
                commands = [
                    {"command": name, "description": description}
                    for name, description in (
                        ("me", "Мой прогресс и долг"),
                        ("goal", "Задать дневную цель"),
                        ("top", "Таблица лидеров"),
                        ("menu", "Кнопки и подсказки"),
                    )
                ]
                try:
                    api.call(
                        "setMyCommands",
                        scope={"type": "chat", "chat_id": int(menu_chat)},
                        commands=commands,
                    )
                except TelegramError as exc:
                    next_menu_attempt = time.time() + max(300, exc.delay)
                else:
                    with db:
                        remember(db, "commands_v1", 1)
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
                    group if mode == "group" else int(meta(db, "owner")),
                )
                future = None
            if future is None:
                job = db.execute(
                    "SELECT * FROM sets WHERE status='queued' AND ready<=? ORDER BY sent,mid LIMIT 1",
                    (time.time(),),
                ).fetchone()
                if job:
                    future = pool.submit(
                        analyze_job,
                        api,
                        dict(job),
                        backend,
                        DATA / "judges",
                        DATA / f"{mode}.sqlite3",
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
                    cb = handle(
                        db,
                        update,
                        mode=mode,
                        group=group,
                        code=code,
                        zone=zone,
                        username=username,
                    )
                    if cb:
                        try:
                            api.call("answerCallbackQuery", callback_query_id=cb)
                        except TelegramError:
                            pass
            except TelegramError as exc:
                logging.warning("Polling failed: status %s", exc.status)
                if exc.status in (401, 404):
                    raise
                time.sleep(max(exc.delay, 5))


def main():
    os.umask(0o077)
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    mode = os.getenv("BOT_MODE", "private")
    group = int(os.environ["GROUP_CHAT_ID"]) if mode == "group" else None
    if mode not in ("private", "group"):
        raise ValueError("Invalid BOT_MODE")
    zone = ZoneInfo(os.getenv("BOT_TIMEZONE", "Europe/Warsaw"))
    backend = os.getenv("COUNTER_BACKEND", "codex")
    if backend not in ("api", "codex", "offline"):
        raise ValueError("Invalid COUNTER_BACKEND")
    lock = (DATA / "worker.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    db = connect(DATA / f"{mode}.sqlite3")
    code = ""
    if mode == "private":
        pairing = DATA / "pairing-code"
        if not pairing.exists():
            import secrets

            pairing.write_text(secrets.token_urlsafe(16))
        code = pairing.read_text().strip()
    logging.info("Starting %s worker; waiting for bot credentials", mode)
    while True:
        path = DATA / "token"
        token = os.getenv("TELEGRAM_BOT_TOKEN") or (
            path.read_text().strip() if path.exists() else ""
        )
        if not token:
            time.sleep(3)
            continue
        try:
            serve(Telegram(token), db, mode, group, code, zone, backend)
        except TelegramError as exc:
            logging.warning("Connection failed: status %s", exc.status)
            time.sleep(max(exc.delay, 10))


if __name__ == "__main__":
    main()
