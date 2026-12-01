# Goals and ranking

## Purpose

Track exercise-specific goals, debt and group rankings. Apply each member’s recurring schedule and date-specific exceptions when settling daily goals.
## Requirements
### Requirement: Apply goals on calendar days

A participant's first goal SHALL start on the command date in the group timezone. A subsequent change SHALL take effect the next day. Confirmed sets before the first goal SHALL contribute to the lifetime total.

#### Scenario: Change today's active target

- **WHEN** a participant with an active target sets a new goal in the evening
- **THEN** today's target is preserved and the next day uses the new target.

### Requirement: Carry and repay overdue reps

Daily shortfalls remaining after applicable rest and attendance exemptions SHALL carry forward. A streak freeze SHALL preserve only the streak and leave the shortfall payable. Reps above today's target SHALL pay down existing debt, up to the amount owed.

#### Scenario: Repay missed reps across two days

- **WHEN** no free rest day is available, the daily target is 100 and credited totals on consecutive days are 40, 130 and 130
- **THEN** the debt at the close of those days is 60, 30 and 0 respectively.

### Requirement: Show individual and group progress

The bot SHALL identify the requester in personal goal and progress replies by Telegram username when available, otherwise by display name. Personal progress SHALL show today's credited reps against the active daily target when one exists. The leaderboard SHALL rank participants by lifetime credited reps and show today's remaining target and outstanding debt from previous days separately. A dedicated daily view SHALL rank by today's credited reps and show progress against each participant's current goal.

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

- **WHEN** a participant has a daily target of 100 and no credited reps
- **THEN** daily progress reads as zero out of 100. Participants without an active target see only their daily count.

#### Scenario: Open the daily ranking

- **WHEN** a participant selects Daily Progress or sends `/daily`
- **THEN** the bot orders participants by today's credited reps and shows reps done and remaining, with zero remaining after the goal is reached. Page navigation stays in the daily view.

### Requirement: Independent exercise balances

The bot SHALL support independent push-up and squat goals, daily progress, totals and debt. Existing records and numeric goal commands SHALL retain their push-up meaning.

#### Scenario: Train two exercises

- **WHEN** a participant has goals of 50 push-ups and 100 squats and submits 20 squats
- **THEN** the remaining targets are 50 push-ups and 80 squats if no other sets were credited today.

#### Scenario: Stop a daily target

- **WHEN** an exercise target changes to zero
- **THEN** new daily obligations for that exercise stop from the effective date while its outstanding debt remains payable.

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

### Requirement: Confirm attendance on training days

Participants SHALL be able to schedule training weekdays independently from rest days. A planned training day SHALL carry the ordinary personal goals until the participant explicitly confirms attendance for that day. Confirmation SHALL satisfy those goals, preserve actual repetition totals, and leave the participant's rest allowance intact.

#### Scenario: Miss a scheduled training session

- **WHEN** a scheduled training day ends without confirmation and without a rest exemption
- **THEN** the ordinary daily shortfall contributes to debt.

#### Scenario: Attend with existing debt

- **WHEN** a participant has a target of 100, prior debt of 20, and confirms training after recording 40 repetitions
- **THEN** the daily goal is complete, the actual total is 40, and prior debt remains 20.

#### Scenario: Undo an accidental confirmation

- **WHEN** the participant withdraws today's confirmation
- **THEN** the ordinary daily target and remaining repetitions apply again.

#### Scenario: Use a real rest day

- **WHEN** a participant explicitly takes an available rest day instead of confirming training
- **THEN** that day counts toward the two-day weekly rest limit and records no training attendance.

### Requirement: Apply the nearest reserved rest day before unused rest and freezes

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

### Requirement: Allow date-specific changes to weekly schedules

A participant SHALL be able to skip today's scheduled workout or undo that choice today. The skipped date SHALL use ordinary daily goal and streak rules. For a manual rest move, both dates SHALL be today or later in the current Monday–Sunday week. The destination SHALL be free of existing rest and confirmed attendance. Moving one occurrence SHALL preserve the recurring schedule.

#### Scenario: Explicitly skip today's workout

- **WHEN** a member marks today's scheduled training as skipped
- **THEN** the ordinary exercise targets apply and completing them earns the daily goal.

#### Scenario: Undo today's workout skip

- **WHEN** a member undoes today's skip
- **THEN** the day is scheduled training again and future occurrences keep their usual weekday.

#### Scenario: Make a one-week rest change

- **WHEN** a member moves this Saturday's rest date to an eligible Thursday
- **THEN** Thursday waives the targets and Saturday becomes an ordinary day. The following Saturday still follows the base schedule.

#### Scenario: Unmet target with an upcoming reserved rest

- **WHEN** an ordinary or explicitly skipped workout day closes below target with a reserved rest available later that week
- **THEN** the nearest still-available rest moves to the missed day. If there is no such date, an unused weekly slot takes precedence over a freeze.

### Requirement: Release a fully earned rest day

An effective rest day SHALL become an ordinary completed goal day if the participant began the day without debt for any exercise, has at least one positive daily target, and credited repetitions meet each configured target separately. The date SHALL release its weekly rest slot, count toward the Daily streak and leave recurring weekdays intact.

#### Scenario: Complete both targets on recurring rest

- **WHEN** a debt-free member records 40 push-ups and 20 squats on a rest day with respective targets of 40 and 20
- **THEN** the date is a completed ordinary day, the weekly rest count decreases by one and the same weekday next week remains scheduled.

#### Scenario: Keep a day used to pay off debt

- **WHEN** a member begins a rest day owing repetitions and records enough repetitions to clear that debt
- **THEN** the date remains rest and the credited repetitions reduce the debt.
