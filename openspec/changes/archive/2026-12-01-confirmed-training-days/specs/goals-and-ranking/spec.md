## ADDED Requirements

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
