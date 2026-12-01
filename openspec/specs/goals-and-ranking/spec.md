# Goals and ranking

## Purpose

Track individual daily targets, outstanding debt and confirmed totals within a group.
## Requirements
### Requirement: Apply goals on calendar days

A participant's first goal SHALL start on the command date in the group timezone. A subsequent change SHALL take effect the next day. Confirmed sets before the first goal SHALL contribute to the lifetime total.

#### Scenario: Change today's active target

- **WHEN** a participant with an active target sets a new goal in the evening
- **THEN** today's target is preserved and the next day uses the new target.

### Requirement: Carry and repay overdue reps

Daily shortfalls SHALL carry forward. Reps above today's target SHALL pay down existing debt, up to the amount owed.

#### Scenario: Repay missed reps across two days

- **WHEN** the daily target is 100 and confirmed totals on consecutive days are 40, 130 and 130
- **THEN** the debt at the close of those days is 60, 30 and 0 respectively.

### Requirement: Show individual and group progress

The bot SHALL identify the requester in personal goal and progress replies by Telegram username when available, otherwise by display name. Personal progress SHALL show today's confirmed reps against the active daily target when one exists. The leaderboard SHALL rank participants by lifetime confirmed reps and show today's remaining target and outstanding debt from previous days separately. A dedicated daily view SHALL rank by today's confirmed reps and show progress against each participant's current goal.

#### Scenario: Another participant presses a personal button

- **WHEN** a participant presses a goal or progress button on someone else's reply
- **THEN** the bot identifies the participant who pressed it and shows that participant's goal and progress.

#### Scenario: A participant sets a daily target

- **WHEN** a participant sets a daily target by command
- **THEN** the confirmation identifies that participant and states the target and effective date.

#### Scenario: A participant checks the group table

- **WHEN** a participant opens the leaderboard
- **THEN** each row shows the lifetime total, today's remaining reps and debt from previous days. A participant without a goal is labelled accordingly.

#### Scenario: No reps have been recorded

- **WHEN** a participant has a daily target of 100 and no confirmed reps
- **THEN** daily progress reads as zero out of 100. Participants without an active target see only their daily count.

#### Scenario: Open the daily ranking

- **WHEN** a participant selects Daily Progress or sends `/daily`
- **THEN** the bot orders participants by today's confirmed reps and shows reps done and remaining, with zero remaining after the goal is reached. Page navigation stays in the daily view.
