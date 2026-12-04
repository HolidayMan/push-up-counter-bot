## MODIFIED Requirements

### Requirement: Report the decision in one reply

The bot SHALL credit confirmed counts and numerical estimates once. With quiet mode enabled, for a new submission without technical errors, the bot SHALL react with 👍 when a positive push-up count is confirmed by at least two recognition methods or both legs independently identify at least two synchronized squat cycles with visible pose coverage across the clip, or one leg tracks all squat cycles and whole-clip optical motion corroborates each descent, bottom and return. The bot SHALL reply with the credited count for estimates and explain uncredited outcomes. An existing counting message from a previous deployment SHALL be edited with the result.

#### Scenario: Confirm a count

- **WHEN** quiet mode is enabled and a video yields a positive count with at least two confirmations and no technical error
- **THEN** the bot adds 👍 to the video, credits the count once and leaves the count available in REPS.

#### Scenario: Confirm a squat count

- **WHEN** quiet mode is enabled, both legs complete the same two or more synchronized squat cycles and at least one leg remains visible throughout the recording
- **THEN** the bot adds 👍 to the video and credits the squat count.

#### Scenario: Confirm a squat with an occluded far leg

- **WHEN** one leg tracks every complete squat and all motion masks agree on the total with aligned descent, bottom and return times
- **THEN** quiet mode credits the original count once and reacts with 👍.

#### Scenario: Confirm a motion-based crop estimate

- **WHEN** clean whole-clip flow agrees with the crop estimate and an additional pose pass measures every repetition with both legs synchronized and at least one complete track matching all optical phases
- **THEN** the bot credits the original estimate as a confirmed count.

#### Scenario: Motion disagrees with the pose phases

- **WHEN** a single-leg estimate has the same total as optical motion but the event phases disagree
- **THEN** the bot retains the limited-confidence estimate.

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
