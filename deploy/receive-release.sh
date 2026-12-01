#!/bin/sh
# Install outside the checkout. The SSH identity can only invoke this receiver.
set -eu
umask 022
IFS= read -r requested
case "$requested" in ''|*[!0-9a-f]*) exit 2 ;; esac
[ "${#requested}" -eq 40 ] || exit 2
cd /opt/push-up-counter-bot/app
exec 9>../update.lock
flock 9
git fetch -q origin refs/heads/main
revision=$(git rev-parse FETCH_HEAD)
if [ "$revision" != "$requested" ]; then
    echo "This revision is no longer the head of main. Skipping deployment."
    exit 0
fi
git checkout -q --detach "$revision"
exec ./deploy/update.sh
