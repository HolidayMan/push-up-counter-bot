# REPS frontend releases

The [production Mini App](https://holidayman.github.io/push-up-counter-bot/) serves
static files from GitHub Pages. Signed data and video requests use
`https://reps.let45fc.com`. Only the contents of `bot/static/` from the exact
deployed commit are published, or a generated compatibility page for older tags.

The CI production deployment holds its existing concurrency lock for both
deployments. Pages publishes after the backend successfully deploys and
identifies its commit. If an automatic backend deployment skips a superseded
commit, Pages is skipped as well. A Pages failure can leave the backend on the
requested release while the browser still serves the previous frontend. Check
both CI steps and rerun the production deployment of the same version if needed.

A version rollback uses the same CI input and sequence. A tag with a Mini App
that predates Pages publishes a redirect to the backend-served frontend. The
redirect preserves the browser fragment used by Telegram and discards the
query string. A tag from before the Mini App publishes a maintenance page
with a link to the bot.
