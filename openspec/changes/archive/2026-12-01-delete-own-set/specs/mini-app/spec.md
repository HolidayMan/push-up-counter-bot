## ADDED Requirements

### Requirement: Remove a personal set

REPS SHALL let authenticated group members confirm removal of a specific set credited to them and SHALL report whether the submitted group video was removed.

#### Scenario: Correct a misattributed set

- **WHEN** a member confirms deletion of their set
- **THEN** the diary, playback and totals exclude it, the bot requests deletion of the submitted group message and the same media can be credited on a new submission.

#### Scenario: Preserve ownership and idempotency

- **WHEN** another participant requests deletion or Telegram redelivers the original processed update
- **THEN** another participant cannot remove the record and the original update cannot recreate a removed set.

#### Scenario: Telegram refuses group video removal

- **WHEN** the ledger correction succeeds and Telegram refuses deletion of the group message
- **THEN** the correction remains effective and the member sees that the group copy may still be present.
