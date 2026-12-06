# Push-up Counter Bot

A Telegram group bot that counts push-ups and squats in video notes and regular videos. The bot imports the pinned [Push-up Counter Engine](https://github.com/HolidayMan/push-up-counter-engine) and runs it in a background thread in the same Python process. Docker Compose runs this application and PostgreSQL 17 on one host. The bot uses long polling. Neither container needs a public port.

## Group setup

1. Add your bot to the group. Make it a group administrator or disable privacy mode in BotFather and re-add the bot so it receives ordinary videos.
2. Copy `.env.example` to `.env`, restrict it with `chmod 600 .env`, and fill in the bot token, signed group ID, a randomly generated database password and the OpenAI API key. The API backend uses selected frames for visual review. Set `OPENAI_VISION_MODEL` to choose a model for this step. An unset or blank value uses `gpt-6.1-terra`. See the [accuracy and cost benchmark](docs/visual-model-benchmark.md) for the comparison. Set `COUNTER_BACKEND=offline` to use only local pose and motion analysis.

   Compose prefers Flex for Terra. Set `PUSHUP_REVIEW_SERVICE_TIER=default` and recreate the bot container to use Standard directly. A Flex capacity or unsupported-tier rejection permits one Standard request within the original review timeout. The API-reported tier and token counts appear in the bot log when available. [Flex processing](https://developers.openai.com/api/docs/guides/flex-processing)
3. Run `docker compose up -d --build --wait`. The app creates its schema on startup. A new volume starts with no participants, goals or sets. Scoring begins with submissions received from the configured group after first startup.
4. Each participant can set their goal with `/goal 100`. The bot also accepts videos from participants who have not yet set a goal.

| Command | Result |
|---|---|
| `/reps` | Get a compact REPS launch button that can be pinned in the group. |
| `/start`, `/help`, `/menu` | Show controls and usage. |
| `/goal 100` | Set a personal daily push-up target. The first target starts today. Changes start tomorrow. |
| `/goal pushup 50 squat 100` | Set both targets in one command. Each exercise has its own effective date and debt. |
| `/goal pushup 0 squat 100` | Switch to a squat goal. Past push-up debt can still be repaid. |
| `/me` | Show today's credited reps, remaining goal, overdue reps and lifetime total. |
| `/top` | Rank participants by lifetime credited reps and show today's remaining reps and overdue reps separately. |
| `/daily` | Rank participants by today's credited reps and show reps remaining toward the current daily goal. |

Use `/goal squat 100` to change only the squat target. Use `/daily squat` or `/top squat` for squat rankings. The exercise buttons switch tables.

Reply directly to the bot’s result with 0–999999 repetitions. Only the attributed athlete can revise the count, including on forwarded videos. A known exercise keeps its original date and type. On an uncredited video, reply with a number and tap **Отжимания** or **Приседания** on the edited result, or include the exercise in the reply (for example, `40 отжиманий`). The bot replaces the amount and labels the result as entered by the athlete. A reaction alone has no text result to reply to.

The Mini App home shows **Подходы на проверку** when the viewer has uncredited videos, including older submissions without a linked bot reply. Enter the count and exercise to resolve the original set. Open items appear newest first, regardless of the selected statistics period.

For private opt-in regression fixtures, see the [benchmark export and runner setup](docs/consented-benchmark.md).

## Telegram Mini App

Set `ADMIN_TELEGRAM_USER_ID` in the private environment file to the numeric Telegram ID of the owner. The owner sees a read-only operations screen with queue health and recent recognition results. An empty value disables access.

Open **REPS** in the bot’s private chat menu or use **Открыть REPS** on a group menu reply to launch the app directly in the group context. The dashboard, group rankings, set history and personal goals use the same PostgreSQL ledger as the commands. Membership in the configured group is required. Video playback starts on request and streams the selected Telegram file through the bot. Workout media is never archived on the host. The video analysis worker uses temporary storage during recognition.

For quick access from the group, check that the Main Mini App is enabled in BotFather, send `/reps` in the group and pin the reply. Members can open the pinned message at the top of the chat and tap **Открыть REPS**. They can also pick `/reps` from the group's bot command menu.

To correct a set credited to you, open its detail, select **Удалить подход** and confirm. REPS updates totals and debt, removes playback and allows the video to be submitted again by its author. The bot also requests deletion of the submitted group copy. Telegram requires deletion rights and generally limits this to messages less than 48 hours old.

Set `MINIAPP_URL` to the public HTTPS origin and reverse proxy it to the bot's loopback port (`MINIAPP_HOST_PORT`, default 18765). Enable the bot’s Main Mini App in BotFather and set it to the same HTTPS URL so group launch links work. The bot checks Main Mini App availability about once a minute and uses the private chat link until Telegram reports it enabled. Run `/menu` again to get the new link. Previously posted buttons keep their original URLs. The bot registers the private chat menu when it starts. For local Telegram testing, set a personal HTTPS tunnel as the Mini App URL in `.env.dev`; the generated local environment publishes port 18766. Leave the URL empty to run the polling bot alone. Production serves the [REPS interface from GitHub Pages](https://holidayman.github.io/push-up-counter-bot/) and the authenticated API from `https://reps.let45fc.com`. Set both `MINIAPP_URL` and `MINIAPP_PUBLIC_FRONTEND` to the Pages project URL in production; leave the latter empty for same-origin local testing. See [frontend releases](docs/pages-releases.md).

### Rest days and goal history

Open the Goals tab to choose up to two recurring weekdays or take a one-time rest day today. The allowance is personal and covers two distinct dates per Monday–Sunday week in the group timezone, including reserved weekdays. The recurring schedule changes tomorrow. The one-time option applies today. Each rest day waives targets for both exercises. Reps earned on rest days still count and can repay earlier debt for the same exercise.

Rest and training weekdays repeat every week until edited. In Goals, move one rest date to another eligible date within the current Monday–Sunday week. After an ordinary or explicitly skipped workout day closes below target, the bot moves the nearest remaining reserved rest date in that week to the missed day. If there is no movable reservation, it uses an unallocated weekly slot and then falls back to the streak freeze rules. A moved rest date waives that day's targets and releases its original date.

The first personal target starts on the day it is set. Changing an existing target takes effect the following day. If Monday's target was 100, a participant completed 80 and no rest day was available, Monday closes with 20 overdue even if Tuesday's target becomes 50 or 150.

### Scheduled training

Use the Goals tab to choose training weekdays separately from days off. On a scheduled day, confirm attendance or explicitly skip today's workout from the daily dashboard. Skipping restores the ordinary goal and removes that date's training protection. You can undo the skip the same day. Attendance satisfies that day's active exercise goals. If a session is missed, actual recorded sets still count toward the ordinary target and any remaining shortfall becomes debt. A confirmation can be withdrawn the same day. Training does not use a rest day or add repetitions to the leaderboard. Only actual repetitions above the daily target repay earlier debt.

## Counting and storage

A direct video is credited to its sender. A forwarded video is credited to the original Telegram user on the date of the original message. Forwards with a hidden user or a channel as the source receive no credit. Identical Telegram media IDs and identical video bytes are recognized as duplicates. Edited or re-encoded copies can evade those checks.

Quiet mode is enabled by default. The group owner can switch it off in REPS under Admin to receive text replies with confirmed counts. In quiet mode, the bot reacts with 👍 to a positive push-up count corroborated by at least two recognition methods without a technical error. A squat count qualifies when both legs independently track at least two synchronized full cycles and at least one leg remains visible throughout the clip. A complete track from one leg also qualifies when optical flow independently matches every descent, bottom and return. For a motion-based crop estimate, matching bottom positions from both legs on a majority of the proposed cycles qualify it for further verification. The second pose pass must independently recover the same number on both legs with synchronized bottoms, and a complete leg track must match the optical phases. Docker bundles the heavy pose model; outside Docker, set `SQUAT_HEAVY_POSE_MODEL` to its local file to enable this check. The credited count is available in REPS. If Telegram rejects the reaction, the credit remains available in the diary and the owner can see the delivery failure in the operations view. Estimates and processing failures receive a reply in the group. Confirmed counts and estimates both contribute once to goals and rankings. When a submission receives no credit, the reply explains why. The bot checks for squat movement before running the push-up engine. It records each recognized set against its exercise even when the participant has no goal for it. For cropped squat sets, the bot can measure repeated vertical movement and compare frames at the top and bottom of the movement. When exercise identity is uncertain, the API backend can review selected frames. The review identifies the exercise and the local detector supplies the count. For push-ups it tries pose and motion locally first. If they disagree, the API backend reviews selected frames. If a usable visual decision is unavailable, the bot tries two additional local frame samplings at 11 and 13 fps. It chooses the most frequent measured count, breaking ties by distance to the other counts. These repeated measurements are estimates. Unreadable footage or a clip with no measurable exercise receives no invented score. Daily balances use `BOT_TIMEZONE` (default `Europe/Warsaw`). With no available rest and a target of 100 and totals of 40, 130 and 130, the closing debt is 60, 30 and 0. Extra reps pay down existing debt and do not offset future goals.

PostgreSQL holds the ledger, goals, polling offset and outbound reply queue on the named volume `pgdata`. The `analysis` volume holds the private engine cache. Downloads use temporary storage. The worker retries technical failures and resumes queued work after a restart. A notification can repeat if Telegram accepts a send immediately before the process loses its response. A database uniqueness constraint prevents double credit.

## Automatic deployment on Linux

GitHub Actions runs the `Tests` job for pull requests targeting `main` and for pushes to `main`. It builds the app image, exercises the Linux pose model and runs the integration tests against a temporary PostgreSQL 17 container. A successful push build can deploy to the `production` environment. Pull requests use dummy configuration and have no deployment step. Branch protection can require the `Tests` check.

### Deploy or roll back by version

Open **Actions → CI → Run workflow**, select **main**, enter the release tag in **version** (for example `v12`), then run the workflow. Use the same steps to return to a newer version. You can also run `gh workflow run ci.yml --ref main -f version=v12`. Find available versions under [Tags](https://github.com/HolidayMan/push-up-counter-bot/tags). The number is the CI run number, so gaps are expected. The first six successful Actions deployments were tagged retroactively, starting with `v2`. Version `v12` introduced Terra.

A manual release switches the running application while preserving the database and volumes. A subsequent successful push to main deploys its own version. Keep database and queue formats readable by older versions intended for rollback. Back up the database before incompatible migrations. The server serializes releases, checks the tag against main, runs the candidate's tests and waits for healthy startup. If startup fails, it attempts to restore the previous healthy application.

On a host with Git, Docker Compose, OpenSSH, sudo and flock installed:

1. Clone this repository to `/opt/push-up-counter-bot/app`. Store the populated `.env` in the parent directory with mode 600.
2. Install `deploy/receive-release.sh` as `/usr/local/sbin/pushup-counter-release` and install `deploy/update.sh` as `/usr/local/sbin/pushup-counter-update`. Keep both files root-owned and executable. Update both installed copies when the release protocol changes. Create a dedicated `pushup-deploy` user. Give it a dedicated SSH public key with the authorized_keys options `restrict,command="sudo -n /usr/local/sbin/pushup-counter-release"`. Its only sudoers entry is `pushup-deploy ALL=(root) NOPASSWD: /usr/local/sbin/pushup-counter-release ""`.
3. Configure the GitHub `production` environment to accept only the `main` branch. Set environment secrets `DEPLOY_HOST`, `DEPLOY_KEY` (the dedicated private key) and `DEPLOY_KNOWN_HOSTS` (the matching host and verified SSH host public key). The bot token, API key and database password stay on the server.

Deployment logs are in GitHub Actions. The last successful revision is in `/opt/push-up-counter-bot/running-revision`. To inspect the running stack, use `docker compose --env-file ../.env ps` in the app checkout. After changing credentials, the backend or the review model, run `BOT_REVISION=$(cat ../running-revision) docker compose --env-file ../.env up -d --no-build --wait bot` there. Use PostgreSQL's `pg_dump` to back up the ledger.

## Develop with your own Telegram bot

Install Docker with Compose v2 and start the Docker engine. From a clean checkout, run `./dev test` to build the Linux application and run the integration suite in disposable PostgreSQL schemas. This command works without a Telegram account, bot token or API credits.

For an interactive trial:

1. Create a separate bot with [BotFather](https://t.me/BotFather) and add it to a group you control. Enable access to ordinary messages as described under Group setup. Each bot token can have one polling process.
2. Run `./dev init`. It generates a local database password and writes a private, Git-ignored `.env.dev`. Enter your bot's token and signed group ID there. For a private supergroup link of the form `https://t.me/c/1234567890/42`, the Bot API chat ID is `-1001234567890`. The final path component identifies the message.
3. Run `./dev up`. This builds the app from your checkout and starts the `push-up-counter-dev` Compose project with its own PostgreSQL and cache volumes. The default development backend runs on CPU. To exercise visual review, put your own API key and `COUNTER_BACKEND=api` in `.env.dev` and run `./dev up` again. You can also set `OPENAI_VISION_MODEL` in that file.
4. Send `/goal 10` in your group, then submit a short video note. Check the edited result with `/me` and `/top`. Forward the same video again to exercise duplicate detection.
5. Use `./dev logs` for the bot's logs and `./dev up` to rebuild after a code change. `./dev down` stops the local project and preserves its data.

## Contributor checks and specifications

Install Python 3.12, Node.js 22 and Git. Install the development tools and the Git hook once per clone:

```sh
pipx install pre-commit==4.7.0
npm install --global @fission-ai/openspec@1.5.0
pre-commit install
pre-commit run --all-files
openspec validate --all --strict
```

The hooks check Python formatting and lint, YAML, conflict markers, private-key files and the OpenSpec requirements. GitHub Actions runs the same hooks and `./dev test`. For native Python debugging, install FFmpeg and `requirements.txt`, point `TEST_DATABASE_URL` at a development PostgreSQL database whose user can create schemas, and run `python -m unittest discover -s tests -v`.

Read [AGENTS.md](AGENTS.md) for the change workflow and [openspec/specs](openspec/specs) for accepted behavior.
