# Push-up Counter Bot

A Telegram group bot that counts push-ups in video notes and regular videos. The bot imports the pinned [Push-up Counter Engine](https://github.com/HolidayMan/push-up-counter-engine) and runs it in a background thread in the same Python process. Docker Compose runs this application and PostgreSQL 17 on one host. The bot uses long polling. Neither container needs a public port.

## Group setup

1. Add your bot to the group. Make it a group administrator or disable privacy mode in BotFather and re-add the bot so it receives ordinary videos.
2. Copy `.env.example` to `.env`, restrict it with `chmod 600 .env`, and fill in the bot token, signed group ID, a randomly generated database password and the OpenAI API key. The API backend uses selected frames for visual review. Set `COUNTER_BACKEND=offline` to use only local pose and motion analysis.
3. Run `docker compose up -d --build --wait`. The app creates its schema on startup. A new volume starts with no participants, goals or sets. Scoring begins with submissions received from the configured group after first startup.
4. Each participant can set their goal with `/goal 100`. The bot also accepts videos from participants who have not yet set a goal.

| Command | Result |
|---|---|
| `/start`, `/help`, `/menu` | Show controls and usage. |
| `/goal 100` | Set a personal daily target. The first target starts today. Changes start tomorrow. |
| `/me` | Show today's confirmed reps, remaining goal, overdue reps and lifetime total. |
| `/top` | Rank participants by lifetime confirmed reps and show today's subtotal. |

## Counting and storage

A direct video is credited to its sender. A forwarded video is credited to the original Telegram user on the date of the original message. Forwards with a hidden user or a channel as the source receive no credit. Identical Telegram media IDs and identical video bytes are recognized as duplicates. Edited or re-encoded copies can evade those checks.

The bot edits its counting reply with the result. Only confirmed counts contribute to goals and rankings. Daily balances use `BOT_TIMEZONE` (default `Europe/Warsaw`). With a target of 100 and totals of 40, 130 and 130, the closing debt is 60, 30 and 0. Extra reps pay down existing debt and do not offset future goals.

PostgreSQL holds the ledger, goals, polling offset and outbound reply queue on the named volume `pgdata`. The `analysis` volume holds the private engine cache. Downloads use temporary storage. The worker retries technical failures and resumes queued work after a restart. A notification can repeat if Telegram accepts a send immediately before the process loses its response. A database uniqueness constraint prevents double credit.

## Automatic deployment on Linux

GitHub Actions runs the `Tests` job for pull requests targeting `main` and for pushes to `main`. It builds the app image, exercises the Linux pose model and runs the integration tests against a temporary PostgreSQL 17 container. A successful push build can deploy to the `production` environment. Pull requests use dummy configuration and have no deployment step. Branch protection can require the `Tests` check.

The deployment job sends the tested commit SHA through a dedicated SSH identity. The receiver accepts only the current head of public `main`. It serializes deployments, builds from the verified revision, runs the database tests and waits for successful Telegram polling. If the candidate fails to start, it restores the prior app revision. Deployments reuse the same database volume. Keep schema changes backward-compatible with the preceding release.

On a host with Git, Docker Compose, OpenSSH, sudo and flock installed:

1. Clone this repository to `/opt/push-up-counter-bot/app`. Store the populated `.env` in the parent directory with mode 600.
2. Install `deploy/receive-release.sh` as `/usr/local/sbin/pushup-counter-release`, owned by root and executable. Create a dedicated `pushup-deploy` user. Give it a dedicated SSH public key with the authorized_keys options `restrict,command="sudo -n /usr/local/sbin/pushup-counter-release"`. Its only sudoers entry is `pushup-deploy ALL=(root) NOPASSWD: /usr/local/sbin/pushup-counter-release ""`.
3. Configure the GitHub `production` environment to accept only the `main` branch. Set environment secrets `DEPLOY_HOST`, `DEPLOY_KEY` (the dedicated private key) and `DEPLOY_KNOWN_HOSTS` (the matching host and verified SSH host public key). The bot token, API key and database password stay on the server.

Deployment logs are in GitHub Actions. The last successful revision is in `/opt/push-up-counter-bot/running-revision`. To inspect the running stack, use `docker compose --env-file ../.env ps` in the app checkout. After changing credentials or the backend, run `BOT_REVISION=$(cat ../running-revision) docker compose --env-file ../.env up -d --no-build --wait bot` there. Use PostgreSQL's `pg_dump` to back up the ledger.

## Local development

Install Python 3.12, FFmpeg and the packages in `requirements.txt`. Set `TEST_DATABASE_URL` to a development PostgreSQL database whose user can create schemas and run `python -m unittest discover -s tests -v`. Each test creates and removes its own schema. The suite covers group isolation, attribution, duplicate delivery, status edits, restarts, goals, ranking, debt and daylight-saving transitions.
