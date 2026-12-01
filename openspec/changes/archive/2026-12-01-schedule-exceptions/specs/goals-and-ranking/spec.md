## ADDED Requirements

### Requirement: Allow date-specific changes to weekly schedules

A participant SHALL be able to skip today's scheduled workout or undo that choice today. The skipped date SHALL use ordinary daily goal and streak rules. A participant SHALL be able to move an effective upcoming rest date to an eligible date in the same week while keeping recurring weekdays intact.

#### Scenario: Explicitly skip today's workout

- **WHEN** a member marks today's scheduled training as skipped
- **THEN** the ordinary exercise targets apply and completing them earns the daily goal.

#### Scenario: Make a one-week rest change

- **WHEN** a member moves this Saturday's rest date to an eligible Thursday
- **THEN** Thursday waives the targets and Saturday becomes an ordinary day. The following Saturday still follows the base schedule.

#### Scenario: Unmet target with an upcoming reserved rest

- **WHEN** an ordinary or explicitly skipped workout day closes below target with a reserved rest available later that week
- **THEN** the nearest still-available rest moves to the missed day. If there is no such date, an unused weekly slot takes precedence over a freeze.

## MODIFIED Requirements

### Requirement: Apply unallocated weekly rest before spending a streak freeze

The bot SHALL move the nearest still-available reserved rest day, or apply a free weekly rest day when an ordinary day with unmet active goals closes. It SHALL count manual and scheduled rest dates toward the same two-day allowance in the week of the missed day. Existing rest and unskipped training protections take precedence.

#### Scenario: An ordinary goal day ends with a free rest day

- **WHEN** a member misses an ordinary goal day and has one unallocated rest day in that week
- **THEN** the bot records that date as rest, waives the daily targets and preserves the streak and freeze balance.

#### Scenario: The week is fully allocated

- **WHEN** both rest days are already used and no reserved date remains available to move and an ordinary goal day is missed
- **THEN** the usual freeze and missed-day rules apply.

#### Scenario: Rollover after downtime

- **WHEN** the worker resumes after missing a midnight
- **THEN** it processes eligible closed dates since rollout once and charges each to its original week.
