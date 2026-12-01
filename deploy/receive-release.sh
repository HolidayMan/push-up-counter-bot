#!/bin/sh
# Install outside the checkout. The SSH identity can only invoke this receiver.
set -eu
umask 022
IFS=' ' read -r mode version requested extra
[ -z "$extra" ] || exit 2
case "$version" in v[1-9]*) ;; *) exit 2 ;; esac
case "${version#v}" in *[!0-9]*) exit 2 ;; esac
case "$mode" in
    auto)
        case "$requested" in ''|*[!0-9a-f]*) exit 2 ;; esac
        [ "${#requested}" -eq 40 ] || exit 2
        ;;
    manual) [ -z "$requested" ] || exit 2 ;;
    *) exit 2 ;;
esac
cd /opt/push-up-counter-bot/app
exec 9>../update.lock
flock 9
git fetch -q --no-tags origin refs/heads/main
main=$(git rev-parse FETCH_HEAD)
git fetch -q --no-tags origin "refs/tags/$version"
revision=$(git rev-parse 'FETCH_HEAD^{commit}')
if ! git merge-base --is-ancestor "$revision" "$main"; then
    echo "Release $version is not on main." >&2
    exit 2
fi
if [ "$mode" = auto ] && [ "$revision" != "$requested" ]; then
    echo "Release $version does not match the tested revision." >&2
    exit 2
fi
if [ "$mode" = auto ] && [ "$revision" != "$main" ]; then
    echo "This revision is no longer the head of main. Skipping deployment."
    exit 0
fi
git checkout -q --detach "$revision"
echo "Deploying release $version ($revision)."
exec /usr/local/sbin/pushup-counter-update
