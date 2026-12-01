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

The bot SHALL show personal progress with `/me` and rank participants by confirmed lifetime reps with `/top`.

#### Scenario: A participant checks the group table

- **WHEN** a participant opens the leaderboard
- **THEN** each row shows the participant, lifetime total and today's subtotal.
