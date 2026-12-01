## MODIFIED Requirements

### Requirement: Show individual and group progress

The bot SHALL identify the requester in personal goal and progress replies by Telegram username when available, otherwise by display name. Personal progress SHALL show today's confirmed reps against the active daily target when one exists. The leaderboard SHALL rank participants by lifetime confirmed reps and label the lifetime and daily counts separately.

#### Scenario: Another participant presses a personal button

- **WHEN** a participant presses a goal or progress button on someone else's reply
- **THEN** the bot identifies the participant who pressed it and shows that participant's goal and progress.

#### Scenario: A participant sets a daily target

- **WHEN** a participant sets a daily target by command
- **THEN** the confirmation identifies that participant and states the target and effective date.

#### Scenario: A participant checks the group table

- **WHEN** a participant opens the leaderboard
- **THEN** each row shows the participant, lifetime total and today's subtotal, with the goal effective today if one exists. The heading is shared by the group.

#### Scenario: No reps have been recorded

- **WHEN** a participant has a daily target of 100 and no confirmed reps
- **THEN** daily progress reads as zero out of 100. Participants without an active target see only their daily count.
