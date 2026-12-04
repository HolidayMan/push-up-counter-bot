# Video submissions

## Purpose

Record credited push-ups from Telegram videos under the correct participant and calendar day.
## Requirements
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

### Requirement: Credit a recorded set once

The ledger SHALL prevent repeat credit from redelivered updates, forwarded copies with the same Telegram media ID and identical downloaded bytes.

#### Scenario: A file is uploaded under another ID

- **WHEN** a new Telegram media ID resolves to bytes already accepted for a set
- **THEN** the bot identifies a duplicate before running inference and preserves the original credit.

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

### Requirement: Configure the paid visual review model

The bot SHALL use `OPENAI_VISION_MODEL` to select the OpenAI model for paid visual review. An unset or blank value SHALL select the documented default. Local analysis SHALL run independently of this setting.

#### Scenario: An operator selects a model

- **WHEN** a submission requires paid visual review and the operator has set `OPENAI_VISION_MODEL`
- **THEN** the bot requests visual review with the configured model.

#### Scenario: An operator leaves the model blank

- **WHEN** a submission requires paid visual review and `OPENAI_VISION_MODEL` is unset or blank
- **THEN** the bot requests visual review with the documented default model.

#### Scenario: The backend is offline

- **WHEN** the bot processes a submission with the offline backend and `OPENAI_VISION_MODEL` is set
- **THEN** it uses only local analysis.

### Requirement: Recognize the exercise in a recording

The bot SHALL credit repetitions to the exercise identified from the recording independently of the configured goal.

#### Scenario: Squat video with a push-up goal

- **WHEN** a participant with a push-up goal submits a recognizable squat set
- **THEN** the credit goes to their squat total and their push-up balance is unchanged.

#### Scenario: Duplicate squat video

- **WHEN** a previously credited squat recording is forwarded again
- **THEN** the bot issues no additional credit for either exercise.

### Requirement: Count identifiable squat cycles in partial views

The bot SHALL consider visible repetitive motion when a recording supports squat classification but clipped joints interrupt pose counting. The stored recognition result SHALL identify motion-based counts as estimates for diagnostic views.

#### Scenario: Upper joints leave the frame during extension

- **WHEN** a squat set shows repeated descents and returns but pose detection tracks only some complete repetitions
- **THEN** the bot can use corroborating motion cycles to recover a count and credit it once to squats.

#### Scenario: Benchmark the effect of framing

- **WHEN** an operator applies a fixed spatial crop to a labelled source video
- **THEN** the benchmark preserves the source timing and compares both the exercise and the count with its reference.

### Requirement: Apply the group quiet mode setting

Quiet mode SHALL start enabled. The bot SHALL read the persisted setting when queuing a notification for a completed result. If quiet mode is disabled, a result eligible for a reaction SHALL receive a text reply with the exercise and credited count. Estimates, errors and duplicate notifications SHALL use the text path in either mode.

#### Scenario: Process a confident result after the owner disables quiet mode

- **WHEN** a video yields a confident result after the owner disables quiet mode
- **THEN** the bot replies with the count and credits the set once.

#### Scenario: Queue a result while quiet mode changes

- **WHEN** the owner switches modes after a result is queued for notification
- **THEN** the queued notification retains the previously selected delivery type and subsequent results use the saved mode.

### Requirement: Correct an approximate count by reply

The bot SHALL accept corrections from the attributed athlete in the configured group by direct reply to a tracked text result, including a confirmed result or refusal. The amount SHALL be a nonnegative whole number of at most six ASCII digits. Existing credits SHALL retain their exercise. Uncredited submissions SHALL require an explicit exercise. A correction SHALL retain the original owner, day and submission, record its manual source and previous and new amounts, and update the tracked result and dated totals atomically with respect to other corrections.

#### Scenario: Supply a count after a refusal
- **WHEN** the owner replies 40 to a tracked recognition refusal
- **THEN** the bot edits its tracked message with push-up and squat buttons. Only the owner’s current selection can create the credit. The saved result replaces the buttons.

#### Scenario: Correct a confirmed or estimated set
- **WHEN** the owner revises an earlier day's result and Telegram redelivers the reply
- **THEN** exactly one manual revision applies on the original day and the tracked result is edited.

#### Scenario: Ignore unrelated or unauthorized replies
- **WHEN** someone replies to an unlinked message, or a different person including an administrator replies to the result
- **THEN** the ledger remains unchanged.

#### Scenario: Repeated edits
- **WHEN** the owner sends several corrections to the same result
- **THEN** the newest valid reply determines the credited count, without an additional set or a high-confidence recognition claim.

### Requirement: Select squat verification from measured leg evidence
The bot SHALL reserve heavy crop verification for sequences with a measured bottom on both lite leg tracks for a majority of proposed repetitions. A skipped verification SHALL retain the existing limited estimate unless the clip independently meets a rejection criterion.

#### Scenario: Sparse bilateral evidence
- **WHEN** fewer than or exactly half the proposed bottoms have matching measurements on both legs
- **THEN** the heavy verification pass is skipped.

### Requirement: Abstain on a repeated stepping stance
The bot SHALL withhold a provisional squat credit when the observed ankles repeatedly move from a split stance to a closed stance across every proposed cycle.

#### Scenario: Reverse lunges with a stable front foot
- **WHEN** multiple candidate cycles lack bilateral confirmation and both ankles are observed closing a split stance on every return
- **THEN** the bot returns an unresolved stepping-stance result.

### Requirement: Prefer Flex for eligible Terra visual review

REPS SHALL prefer Flex on paid GPT-6.1 Terra visual requests unless the operator selects Standard. The same transport policy SHALL apply to engine and cropped activity review. Each logical review SHALL retain its original timeout budget and may return at most one visual result.

#### Scenario: Flex accepts the review

- **WHEN** a Terra review succeeds on Flex
- **THEN** the bot uses that response and records the reported tier and available token usage.

#### Scenario: Flex explicitly rejects the tier or lacks capacity

- **WHEN** the API identifies Flex capacity exhaustion or rejects the requested tier and time remains
- **THEN** the transport makes one Standard request with identical evidence and records the fallback reason.

#### Scenario: Acceptance is ambiguous or the rejection is unrelated

- **WHEN** the transfer times out, credentials fail, quota or rate limits are reached, or an unrecognized error occurs
- **THEN** the transport ends the logical request without replaying it on another tier.

#### Scenario: The operator disables Flex

- **WHEN** the operator selects Standard for Terra
- **THEN** both visual review paths request Standard directly.
