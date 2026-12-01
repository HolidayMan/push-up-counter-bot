## ADDED Requirements

### Requirement: Track consecutive completed daily goals

The Mini App SHALL show progress toward active exercise goals, indicate daily completion, and count consecutive completed goal days. The group ranking SHALL include each listed participant's progress toward today's goals.

#### Scenario: Exercise without a target

- **WHEN** a member logs 40 push-ups toward a target of 100 and 20 squats without a target
- **THEN** the goal card shows 40 of 100 and 60 remaining, and the squat card shows 20.

#### Scenario: Complete a daily goal after a rest day

- **WHEN** a member completes two goal days separated by a rest day
- **THEN** the second day displays a completed goal with a two-day streak.

#### Scenario: Miss an active goal

- **WHEN** a past goal day ends with an unmet exercise target
- **THEN** its history entry shows a missed goal and the streak resets.
