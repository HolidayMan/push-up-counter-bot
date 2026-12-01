## ADDED Requirements

### Requirement: Adapt appearance and streak controls to the member

The Mini App SHALL follow the device color scheme and expose streaks only for participants with a current positive goal. Training marks SHALL use a recognizable dumbbell in the calendar and legend.

#### Scenario: Log repetitions without a target

- **WHEN** a member without a goal records repetitions
- **THEN** their stats and ranking remain available and their header and group row omit the streak.

#### Scenario: Rest with an active target

- **WHEN** a member with an active target has a rest day
- **THEN** the streak calendar remains available.

#### Scenario: Change device appearance

- **WHEN** the device changes between light and dark appearance
- **THEN** the interface switches palette and workout symbols remain visible.
