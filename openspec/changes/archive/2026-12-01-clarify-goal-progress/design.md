## Context

Inline keyboards are shared by every participant. The displayed message can have been requested by someone else.

## Goals / Non-Goals

Identify the person who issued the current command or pressed the button. Preserve the existing lifetime ranking and goal calendar.

## Decisions

Use the callback sender or command sender as the source for the personal label. Prefer their Telegram username and fall back to their display name. Resolve each ranked participant's latest goal effective on or before the query day in the leaderboard query.

## Risks / Trade-offs

A personal reply can start with an @username. Button routing must ignore that displayed text. Missing goals are displayed as a daily count with no denominator.
