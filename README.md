# Push-up Counter Bot

A local Telegram bot that records confirmed push-ups from video notes and regular videos. It uses the [Push-up Counter Engine](https://github.com/HolidayMan/push-up-counter-engine) for inference and SQLite for the ledger.

## Private trial

1. Install Python 3.12, FFmpeg and FFprobe. Create a virtual environment and run `python -m pip install -r requirements.txt`.
2. Download the pose model following the engine's installation instructions. Set `PUSHUP_POSE_MODEL` to its absolute path.
3. Create a bot with [BotFather](https://t.me/BotFather). Set `TELEGRAM_BOT_TOKEN` in the worker environment or use `Connect.command` on macOS to store the token in the private local data directory.
4. Sign in to the local Codex CLI for the default visual backend. Alternatively set `COUNTER_BACKEND=api` and `OPENAI_API_KEY`, or select `offline` to run entirely on CPU. With the Codex or API backend, the engine sends selected visual evidence to the model.
5. Start the worker with `python -m bot`. When connected, the private pairing link is in `.local/open-bot.url`. Open the link in Telegram and press Start. The first user with the pairing code claims the trial; only that private account can submit sets, change its goal and view progress.

The Mac test instance runs as a per-user launch agent named `local.pushup-counter.telegram-test`. It restarts at login. Long polling requires the Mac to be awake and online. Use `launchctl print gui/$(id -u)/local.pushup-counter.telegram-test` to inspect its status. The service log is in `.local/service.log`.

## Commands

| Command | Result |
|---|---|
| `/start`, `/help`, `/menu` | Show controls and usage. |
| `/goal 100` | Set a personal daily target. The first target starts today. Changes start tomorrow. |
| `/me` | Show today's confirmed reps, progress toward today's goal, outstanding debt from previous days and lifetime reps. |
| `/top` | Rank participants by lifetime confirmed reps and show today's subtotal. Use the arrow buttons to page through the group. |

The date of a set comes from Telegram's original message timestamp in `BOT_TIMEZONE` (default `Europe/Warsaw`). A missed day accrues the full daily target. Reps first satisfy today's target, then reduce older debt. Surplus beyond that carries no credit into future days. With a target of 100 and daily totals of 40, 130 and 130, the closing debt is 60, 30 and 0. During the current day, the display separates the remaining daily target from overdue reps. Before setting a goal, a participant still accumulates confirmed reps.

## Storage and delivery

The worker durably queues messages before advancing the Telegram offset. In both private and group mode, a direct video is credited to its sender. A forwarded video is credited to the original sender identified by Telegram, on the date of the original message. Forwards with a hidden sender or a channel/chat origin receive no credit. The bot replies to each accepted video with a short counting status and edits that reply with the result. If the result is ready before the status goes out, it sends just the result. A single background worker downloads and analyzes queued videos while polling continues. Downloaded videos use temporary storage. The ledger stores the credited user and the submitter separately. Within each ledger, Telegram’s stable media ID detects repeated forwards before download. A SHA-256 digest detects identical video bytes under a different media ID before inference. A re-encoded or edited copy can evade these checks. Estimates and unresolved results are recorded separately and add no points. Processing failures are retried up to three times. Outbound replies use a SQLite outbox; an interrupted delivery can repeat a notification without repeating a credit.

The database, model cache, pairing code, credentials and logs live under `.local/` (override with `BOT_DATA_DIR`). Back up SQLite using its backup API or stop the service before copying the directory. All states for a single deployment must use the same persistent disk.

## Group mode

Stop the private polling worker before starting another instance with the same token. Set `BOT_MODE=group`, `GROUP_CHAT_ID` to the signed Telegram Bot API chat ID and restart the worker with the same configuration. Add the bot to the group with privacy mode disabled or as an administrator so it receives ordinary video messages. The worker accepts updates only from the configured group. Private and group trials have separate ledgers. A Linux host with persistent storage can use the same command and environment. A Lambda deployment would need a webhook, an external queue and durable shared storage.

## Tests

Run `python -m unittest discover -s tests -v`. The tests cover private pairing, group isolation, forward attribution, media deduplication, leaderboard ordering, goal changes, missed days, delayed results, daily debt and daylight-saving transitions.
