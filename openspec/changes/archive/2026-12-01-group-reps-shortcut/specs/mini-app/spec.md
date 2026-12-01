## ADDED Requirements

### Requirement: Provide a pinnable REPS shortcut

The bot SHALL list `/reps` first in the configured group's command menu when a Mini App URL is configured. The command SHALL produce a short message with the same launch button as a group menu reply.

#### Scenario: Get a shortcut to pin in the group

- **WHEN** a member uses `/reps` in the configured group with the Mini App enabled
- **THEN** the bot posts a message in that conversation with one button labelled “Открыть REPS”, ready to pin.

#### Scenario: The Mini App URL is absent

- **WHEN** the bot runs without a Mini App URL
- **THEN** the group command menu omits `/reps` and an explicitly entered `/reps` receives an unavailable message.
