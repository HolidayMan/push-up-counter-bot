## ADDED Requirements

### Requirement: Count identifiable squat cycles in partial views

The bot SHALL consider visible repetitive motion when a recording supports squat classification but clipped joints interrupt pose counting. Motion-based counts SHALL be labelled as estimates.

#### Scenario: Upper joints leave the frame during extension

- **WHEN** a squat set shows repeated descents and returns but pose detection tracks only some complete repetitions
- **THEN** the bot can use corroborating motion cycles to recover a count and credit it once to squats.

#### Scenario: Benchmark the effect of framing

- **WHEN** an operator applies a fixed spatial crop to a labelled source video
- **THEN** the benchmark preserves the source timing and compares both the exercise and the count with its reference.
