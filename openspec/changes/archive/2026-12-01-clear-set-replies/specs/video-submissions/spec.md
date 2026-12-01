## MODIFIED Requirements

### Requirement: Report the decision in one reply

The bot SHALL apply both confirmed counts and numerical estimates to the ledger and SHALL edit its counting reply with the result when that reply was delivered.

#### Scenario: An estimate is returned

- **WHEN** analysis produces an estimate while a counting reply is visible
- **THEN** the group reply names the credited exercise and count without a confidence label, and the ledger credits the estimated reps to the original participant exactly once.

#### Scenario: An ambiguous recording needs review

- **WHEN** local analysis lacks a confirmed count and visual review is configured
- **THEN** the bot requests visual review and can use alternate local sampling if the review is unavailable. Repeated passes do not constitute independent confirmation.

#### Scenario: An uncredited submission

- **WHEN** a submission is declined
- **THEN** its reply explains the reason supported by the available evidence.

### Requirement: Count identifiable squat cycles in partial views

The bot SHALL consider visible repetitive motion when a recording supports squat classification but clipped joints interrupt pose counting. The stored recognition result SHALL identify motion-based counts as estimates for diagnostic views.

#### Scenario: Upper joints leave the frame during extension

- **WHEN** a squat set shows repeated descents and returns but pose detection tracks only some complete repetitions
- **THEN** the bot can use corroborating motion cycles to recover a count and credit it once to squats.

#### Scenario: Benchmark the effect of framing

- **WHEN** an operator applies a fixed spatial crop to a labelled source video
- **THEN** the benchmark preserves the source timing and compares both the exercise and the count with its reference.
