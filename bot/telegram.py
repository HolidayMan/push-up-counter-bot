"""Small HTTPS client for the Telegram Bot API. Exceptions never include tokens."""

import json
import shutil
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


class TelegramError(Exception):
    def __init__(self, status, delay=0, description=""):
        self.description = description.lower()
        self.status, self.delay = status, delay
        super().__init__(f"Telegram request failed ({status})")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Telegram:
    def __init__(self, token):
        self.token = token

    def call(self, method, **params):
        req = Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(req, timeout=40) as response:
                obj = json.load(response)
        except HTTPError as exc:
            try:
                body = json.load(exc)
            except ValueError:
                body = {}
            raise TelegramError(
                exc.code,
                body.get("parameters", {}).get("retry_after", 0),
                body.get("description", ""),
            ) from None
        except (URLError, OSError, ValueError):
            raise TelegramError(0) from None
        if not obj.get("ok"):
            raise TelegramError(
                obj.get("error_code", 0), description=obj.get("description", "")
            )
        return obj["result"]

    def open_file(self, file_id, *, timeout=10):
        info = self.call("getFile", file_id=file_id)
        value = info.get("file_path") if isinstance(info, dict) else None
        if not isinstance(value, str) or not value:
            raise TelegramError(0)
        remote = PurePosixPath(value)
        if remote.is_absolute() or ".." in remote.parts:
            raise TelegramError(0)
        try:
            return build_opener(_NoRedirect()).open(
                f"https://api.telegram.org/file/bot{self.token}/{quote(str(remote))}",
                timeout=timeout,
            )
        except HTTPError as exc:
            exc.close()
            raise TelegramError(exc.code) from None
        except (URLError, OSError, ValueError):
            raise TelegramError(0) from None

    def download(self, file_id, path):
        try:
            with (
                self.open_file(file_id, timeout=60) as response,
                path.open("wb") as file,
            ):
                shutil.copyfileobj(response, file)
        except (URLError, OSError):
            raise TelegramError(0) from None
