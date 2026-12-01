## MODIFIED Requirements

### Requirement: Report the decision in one reply

The bot SHALL apply both confirmed counts and numerical estimates to the ledger and SHALL edit its counting reply with the result when that reply was delivered.

#### Scenario: An estimate is returned

- **WHEN** analysis produces an estimate while a counting reply is visible
- **THEN** the reply labels the estimate, and the ledger credits the estimated reps to the original participant exactly once.

#### Scenario: An ambiguous recording needs review

- **WHEN** local analysis lacks a confirmed count and visual review is configured
- **THEN** the bot requests visual review and can use alternate local sampling if the review is unavailable. Repeated passes do not constitute independent confirmation.
