## ADDED Requirements

### Requirement: Decided local sampling votes
The bot SHALL finish local resampling once two numeric readings agree within its three-reading budget and record the readings actually obtained.

#### Scenario: Original estimate and first alternate agree
- **WHEN** the original estimate and first alternate reading both return 12
- **THEN** the bot returns an estimate of 12 with both readings and skips the remaining alternate.

#### Scenario: First two readings disagree
- **WHEN** the original estimate and first alternate return different counts
- **THEN** the bot attempts the remaining alternate before selecting the estimate.
