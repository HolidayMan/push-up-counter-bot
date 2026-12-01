## ADDED Requirements

### Requirement: Launch REPS directly from the group

The bot SHALL provide a REPS launch link in group menu replies when the Mini App URL is configured. The link SHALL reflect whether Telegram advertises an enabled Main Mini App for the bot.

#### Scenario: Open REPS from a group menu

- **WHEN** a member requests the menu in the configured group and the bot's Main Mini App is enabled in Telegram
- **THEN** the Open REPS button links to `https://t.me/{bot_username}?startapp=reps` so Telegram can launch the app in the group context.

#### Scenario: BotFather setup is pending

- **WHEN** a member requests the menu in the configured group before Telegram reports an enabled Main Mini App
- **THEN** the Open REPS button links to `https://t.me/{bot_username}?start=reps` so the member can open REPS from the bot's private chat.
