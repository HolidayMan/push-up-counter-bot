## ADDED Requirements

### Requirement: Apply the group quiet mode setting

Quiet mode SHALL start enabled. The bot SHALL read the persisted setting when queuing a notification for a completed result. If quiet mode is disabled, a result eligible for a reaction SHALL receive a text reply with the exercise and credited count. Estimates, errors and duplicate notifications SHALL use the text path in either mode.

#### Scenario: Process a confident result after the owner disables quiet mode

- **WHEN** a video yields a confident result after the owner disables quiet mode
- **THEN** the bot replies with the count and credits the set once.

#### Scenario: Queue a result while quiet mode changes

- **WHEN** the owner switches modes after a result is queued for notification
- **THEN** the queued notification retains the previously selected delivery type and subsequent results use the saved mode.

## MODIFIED Requirements

### Requirement: Report the decision in one reply

The bot SHALL credit confirmed counts and numerical estimates once. With quiet mode enabled, for a new submission without technical errors, the bot SHALL react with 👍 when a positive push-up count is confirmed by at least two recognition methods or both legs independently identify at least two synchronized squat cycles with visible pose coverage across the clip. The bot SHALL reply with the credited count for estimates and explain uncredited outcomes. An existing counting message from a previous deployment SHALL be edited with the result.

#### Scenario: Confirm a count

- **WHEN** quiet mode is enabled and a video yields a positive count with at least two confirmations and no technical error
- **THEN** the bot adds 👍 to the video, credits the count once and leaves the count available in REPS.

#### Scenario: Confirm a squat count

- **WHEN** quiet mode is enabled, both legs complete the same two or more synchronized squat cycles and at least one leg remains visible throughout the recording
- **THEN** the bot adds 👍 to the video and credits the squat count.

#### Scenario: An estimate is returned

- **WHEN** analysis produces an estimate
- **THEN** the bot posts one reply with the exercise, credited count and an indication that it is approximate.

#### Scenario: An ambiguous recording needs review

- **WHEN** local analysis lacks a confirmed count and visual review is configured
- **THEN** the bot requests visual review and can use alternate local sampling if the review is unavailable. Repeated passes do not constitute independent confirmation.

#### Scenario: An uncredited submission

- **WHEN** a submission is declined
- **THEN** its reply explains the reason supported by the available evidence.

#### Scenario: Telegram declines the reaction

- **WHEN** Telegram permanently rejects the reaction
- **THEN** the credit remains in REPS and delivery is recorded as failed without posting a text count.
