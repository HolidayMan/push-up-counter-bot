#!/bin/sh
set -eu
# Source files must be readable by the unprivileged user in the app image.
umask 022
base=/opt/push-up-counter-bot
cd "$base/app"
exec 9>"$base/update.lock"
flock -n 9 || exit 0
git fetch -q origin main
previous=$(cat "$base/running-revision" 2>/dev/null || true)
revision=$(git rev-parse FETCH_HEAD)
[ "$previous" != "$revision" ] || exit 0
git checkout -q --detach "$revision"
export BOT_REVISION="$revision"
compose() { docker compose --env-file "$base/.env" "$@"; }
compose build bot
compose up -d --wait db
compose run --rm --no-deps -T -e TELEGRAM_BOT_TOKEN= -e OPENAI_API_KEY= \
  -e TEST_DATABASE_URL=dbname=postgres bot \
  python -m unittest discover -s /checks -q
if ! compose up -d --no-build --wait --wait-timeout 120 bot; then
    if [ -n "$previous" ]; then
        git checkout -q --detach "$previous"
        export BOT_REVISION="$previous"
        compose up -d --no-build --wait bot
    fi
    exit 1
fi
printf '%s\n' "$revision" > "$base/running-revision.tmp"
mv "$base/running-revision.tmp" "$base/running-revision"
