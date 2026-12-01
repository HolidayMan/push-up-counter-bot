## ADDED Requirements

### Requirement: Independent exercise balances

The bot SHALL support independent push-up and squat goals, daily progress, totals and debt. Existing records and numeric goal commands SHALL retain their push-up meaning.

#### Scenario: Train two exercises

- **WHEN** a participant has goals of 50 push-ups and 100 squats and submits 20 squats
- **THEN** the remaining targets are 50 push-ups and 80 squats if no other sets were credited today.

#### Scenario: Stop a daily target

- **WHEN** an exercise target changes to zero
- **THEN** new daily obligations for that exercise stop from the effective date while its outstanding debt remains payable.
