## MODIFIED Requirements

### Requirement: Attribute group submissions

The bot SHALL accept video notes and regular videos in the configured group. It SHALL use the sender of a direct video or the identifiable original Telegram user of a forward, and the original message date in the configured timezone.

#### Scenario: Another participant forwards a set

- **WHEN** Alex forwards a video Sam originally sent yesterday
- **THEN** the bot credits the count to Sam for yesterday and notifies the submission chat according to the count decision.

#### Scenario: The author is hidden

- **WHEN** Telegram identifies only a hidden name or a channel as the origin
- **THEN** the bot explains the missing attribution and awards zero reps.

#### Scenario: A video arrives in another chat

- **WHEN** a private chat or another group sends a video
- **THEN** the bot ignores it.

### Requirement: Report the decision in one reply

The bot SHALL credit confirmed counts and numerical estimates once. For a new submission without technical errors, the bot SHALL react with 👍 when a positive push-up count is confirmed by at least two recognition methods or both legs independently identify at least two synchronized squat cycles with visible pose coverage across the clip. The bot SHALL reply with the credited count for estimates and explain uncredited outcomes. An existing counting message from a previous deployment SHALL be edited with the result.

#### Scenario: Confirm a count

- **WHEN** a video yields a positive count with at least two confirmations and no technical error
- **THEN** the bot adds 👍 to the video, credits the count once and leaves the count available in REPS.

#### Scenario: Confirm a squat count

- **WHEN** both legs complete the same two or more synchronized squat cycles and at least one leg remains visible throughout the recording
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
