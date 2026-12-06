## ADDED Requirements

### Requirement: Manage persistent consent in the Mini App

The Mini App SHALL let each athlete keep access closed, share all past and future eligible corrections, or choose individual corrected recordings. Access SHALL start closed. Saving a newer preference SHALL invalidate writes from older settings screens.

#### Scenario: An athlete enables automatic inclusion

- **WHEN** another direct recording receives an eligible correction after the athlete grants access to all
- **THEN** the next reader snapshot includes its latest label and permits downloading its original.

#### Scenario: Select or revoke individual recordings

- **WHEN** an athlete switches from all to selected recordings or closes access altogether
- **THEN** only their saved selection or an empty set remains available, including on direct media requests.

#### Scenario: A stale client tries to restore withdrawn consent

- **WHEN** a settings request references a superseded preference revision
- **THEN** the server rejects it and preserves the current consent.
