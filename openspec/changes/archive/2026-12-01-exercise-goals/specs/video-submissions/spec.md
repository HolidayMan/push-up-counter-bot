## ADDED Requirements

### Requirement: Recognize the exercise in a recording

The bot SHALL credit repetitions to the exercise identified from the recording independently of the configured goal.

#### Scenario: Squat video with a push-up goal

- **WHEN** a participant with a push-up goal submits a recognizable squat set
- **THEN** the credit goes to their squat total and their push-up balance is unchanged.

#### Scenario: Duplicate squat video

- **WHEN** a previously credited squat recording is forwarded again
- **THEN** the bot issues no additional credit for either exercise.
