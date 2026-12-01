## ADDED Requirements

### Requirement: Personal rest days

Participants SHALL be able to schedule recurring rest weekdays and mark the current day as rest through the Mini App. Both mechanisms SHALL share a maximum of two distinct calendar days per participant per Monday–Sunday week in the group timezone. Rest SHALL waive the day's target for all exercises while preserving earned repetitions and past debt.

#### Scenario: Weekly rest and one-time rest

- **WHEN** a participant has Thursday reserved and chooses to rest on Tuesday of the same week
- **THEN** both dates have zero effective targets and an additional distinct rest day in that week is refused.

#### Scenario: Train on a rest day

- **WHEN** a participant has 20 overdue push-ups and does 12 push-ups on a rest day
- **THEN** all 12 are credited and the remaining push-up debt is 8.

#### Scenario: Change a schedule or daily goal

- **WHEN** a participant edits their recurring weekdays or an existing daily goal
- **THEN** the change takes effect tomorrow and leaves prior dates and historical balances intact.
