
## MODIFIED Requirements

### Requirement: Inspect the Daily streak calendar and freeze balance

REPS SHALL show the viewer's current streak in the header, each ranked member's streak in the group, and a monthly calendar with the viewer's remaining freezes.

#### Scenario: Open the header star

- **WHEN** a member taps the header star
- **THEN** the calendar distinguishes completed, rest, training, frozen and missed days. The header star fills with today's progress and glows on completion.

#### Scenario: Protect a missed goal

- **WHEN** a past goal is missed with no movable rest date or unallocated weekly rest left and a freeze available
- **THEN** one freeze is consumed and the streak is preserved. A member starts with two freezes and earns one after each ten uninterrupted completed days.

#### Scenario: Protect scheduled days

- **WHEN** a rest day or unskipped scheduled training day ends
- **THEN** the streak is protected without spending a freeze.
