## ADDED Requirements

### Requirement: Correct an approximate count by reply

The bot SHALL allow the athlete or a current group administrator to replace an estimated count by replying to its result message with a nonnegative whole number. It SHALL retain the original date, athlete and exercise and edit the tracked result.

#### Scenario: An administrator corrects a squat count

- **WHEN** an administrator replies 27 to a tracked estimate of 26 squats and Telegram delivers the update twice
- **THEN** the original athlete receives 27 squats on the original day and the existing result displays 27.

#### Scenario: An unrelated group member replies

- **WHEN** another participant without administrator rights replies with a number
- **THEN** the stored credit stays unchanged.
