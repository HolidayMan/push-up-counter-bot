## ADDED Requirements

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
