## Context

Telegram Main Mini App links can open the web app in the current chat after the bot owner configures the app URL in BotFather.

## Decisions

Use Telegram's Main Mini App link with `startapp=reps` and the username returned by the bot identity lookup. Read Main Mini App availability from `getMe` at startup and refresh it about once a minute. Until Telegram reports the Main Mini App enabled, use the private chat deep link. Temporary API errors retain the last reported status. Previously posted replies retain their original URLs. Private chat entry points continue to use their existing web app buttons. The Mini App verifies signed launch data and configured group membership for each participant.

## Rollout

Set the bot's Main Mini App URL to the configured HTTPS origin in BotFather. Deploy the application and request a fresh group reply with `/menu` to exercise the new button. To roll back the application, deploy the previous release.
