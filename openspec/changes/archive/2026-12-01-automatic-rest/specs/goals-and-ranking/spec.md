## ADDED Requirements

### Requirement: Apply unallocated weekly rest before spending a streak freeze

The bot SHALL apply a free weekly rest day when an ordinary day with unmet active goals closes. It SHALL count manual and scheduled rest dates toward the same two-day allowance in the week of the missed day. Existing rest and training protections take precedence.

#### Scenario: An ordinary goal day ends with a free rest day

- **WHEN** a member misses an ordinary goal day and has one unallocated rest day in that week
- **THEN** the bot records that date as rest, waives the daily targets and preserves the streak and freeze balance.

#### Scenario: The week is fully allocated

- **WHEN** both rest days are used or reserved and an ordinary goal day is missed
- **THEN** the usual freeze and missed-day rules apply.

#### Scenario: Rollover after downtime

- **WHEN** the worker resumes after missing a midnight
- **THEN** it processes eligible closed dates since rollout once and charges each to its original week.

## MODIFIED Requirements

### Requirement: Carry and repay overdue reps

Daily shortfalls SHALL carry forward. Reps above today's target SHALL pay down existing debt, up to the amount owed.

#### Scenario: Repay missed reps across two days

- **WHEN** no free rest day is available, the daily target is 100 and credited totals on consecutive days are 40, 130 and 130
- **THEN** the debt at the close of those days is 60, 30 and 0 respectively.
