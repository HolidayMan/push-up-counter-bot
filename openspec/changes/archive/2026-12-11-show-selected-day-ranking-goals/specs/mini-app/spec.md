## MODIFIED Requirements

### Requirement: Track consecutive completed daily goals

The Mini App SHALL show progress toward active exercise goals, indicate daily completion, and count consecutive completed goal days. The group day ranking SHALL show each listed participant’s credited repetitions, effective goal and status for the selected group-local day and exercise selection. It SHALL distinguish rest and the absence of a recorded goal. The week and all-time rankings SHALL show progress toward today’s goals.

#### Scenario: Exercise without a target

- **WHEN** a member logs 40 push-ups toward a target of 100 and 20 squats without a target
- **THEN** the goal card shows 40 of 100 and 60 remaining, and the squat card shows 20.

#### Scenario: Complete a daily goal after a rest day

- **WHEN** a member completes two goal days separated by a rest day
- **THEN** the second day displays a completed goal with a two-day streak.

#### Scenario: Miss an active goal

- **WHEN** an ordinary goal day ends below target after the member has exhausted available weekly rest and freezes
- **THEN** its history entry shows a missed goal and the streak resets.

#### Scenario: Navigate to a past day before a goal change

- **WHEN** a participant logged 107 push-ups toward a goal of 100 yesterday and has a goal of 120 today
- **THEN** navigating back shows yesterday’s date and 107/100 complete, and navigating forward shows today’s actual progress toward 120.

#### Scenario: Compare a past day without an applicable goal

- **WHEN** a participant logged repetitions before their first recorded goal or on a rest day
- **THEN** the daily row shows the selected exercise repetitions and the corresponding no-recorded-goal or rest label.
