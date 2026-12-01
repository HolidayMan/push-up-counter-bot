## ADDED Requirements

### Requirement: Show completed and remaining repetitions on the statistics card

The Mini App SHALL show the actual repetitions credited for the selected period as the prominent number. For a period with a target, it SHALL show the repetitions remaining toward the selected period's targets beside the completion percentage. Fulfillment SHALL follow each exercise's existing target rules.

#### Scenario: An exercise target is partially complete

- **WHEN** a member has completed 60 actual repetitions of a 150-repetition target
- **THEN** the card prominently shows 60, with 40% complete and 90 remaining under the progress bar.

#### Scenario: A workout fulfills the target

- **WHEN** a member confirms a scheduled training session that satisfies the selected day's remaining targets
- **THEN** the card shows zero remaining and keeps the actual credited repetitions as the prominent count.
