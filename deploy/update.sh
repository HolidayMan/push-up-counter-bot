#!/bin/sh
# Install outside the checkout so old releases use the same deployment process.
set -eu
# Source files must be readable by the unprivileged user in the app image.
umask 022
base=/opt/push-up-counter-bot
cd "$base/app"
revision=$(git rev-parse HEAD)
previous=$(cat "$base/running-revision" 2>/dev/null || true)
export BOT_REVISION="$revision"
compose() { docker compose --env-file "$base/.env" "$@"; }
ensure_image() {
    docker image inspect "push-up-counter-bot:$revision" >/dev/null 2>&1 || compose build bot
}
check_database() {
    compose up -d --wait db &&
        compose run --rm --no-deps -T -e TELEGRAM_BOT_TOKEN= -e OPENAI_API_KEY= \
          -e TEST_DATABASE_URL=dbname=postgres bot \
          python -m unittest discover -s /checks -q
}
restore_checkout() {
    git checkout -q --detach "$previous"
    export BOT_REVISION="$previous"
}
if ! ensure_image || ! check_database; then
    if [ -n "$previous" ]; then
        restore_checkout
    fi
    exit 1
fi
if ! compose up -d --no-build --wait --wait-timeout 120 bot; then
    if [ -n "$previous" ]; then
        restore_checkout
        compose up -d --no-build --wait bot
    fi
    exit 1
fi
printf '%s\n' "$revision" > "$base/running-revision.tmp"
mv "$base/running-revision.tmp" "$base/running-revision"
