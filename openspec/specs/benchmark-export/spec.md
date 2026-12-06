# benchmark-export Specification

## Purpose

Maintain a private regression corpus from recordings explicitly approved and corrected by their athletes.
## Requirements
### Requirement: Export only explicitly permitted corrected recordings

The bot SHALL provide a scoped read-only feed of direct recordings with a current athlete grant and a matching athlete correction. It SHALL restrict each media request to current eligibility and conceal Telegram and database identifiers.

#### Scenario: An athlete corrects a set without granting consent

- **WHEN** the runner lists or requests that recording
- **THEN** the feed omits it and access to its media is denied.

#### Scenario: An athlete opts in twice and revises the count

- **WHEN** the athlete grants access twice for the same recording and changes its count
- **THEN** repeated synchronization keeps one verified file and publishes the latest label.

#### Scenario: An athlete withdraws consent

- **WHEN** the athlete revokes the grant
- **THEN** new media requests are refused and the next synchronization with the current index removes the local recording.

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
