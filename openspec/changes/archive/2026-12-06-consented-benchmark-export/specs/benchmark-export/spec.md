## ADDED Requirements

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
