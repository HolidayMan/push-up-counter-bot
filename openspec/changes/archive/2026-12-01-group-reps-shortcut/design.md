## Context

Telegram provides a custom Mini App menu button in private chats. In groups a pinned message can provide a persistent entry point for members.

## Decisions

Use the existing group launch URL for a dedicated `/reps` reply. Queue it through the ordinary reply outbox and post it in the requesting topic. A group administrator can pin the reply through Telegram. Put `/reps` first in the group command list when the Mini App URL is configured.

## Migration Plan

Register a new command-list revision on startup so existing deployments receive the shortcut. Include Mini App configuration in the revision value so disabling or re-enabling the app refreshes the group command list.
