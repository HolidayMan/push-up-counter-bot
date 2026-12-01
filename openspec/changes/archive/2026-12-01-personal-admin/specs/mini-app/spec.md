## ADDED Requirements

### Requirement: Owner operations view

The Mini App SHALL expose read-only operational summaries and recent submission outcomes exclusively to the configured Telegram owner who is a group member.

#### Scenario: Owner opens operations

- **WHEN** the verified owner opens the Mini App
- **THEN** a button opens the operating summary and recent results.

#### Scenario: Another member requests operations

- **WHEN** another member views the owner profile or requests the operations endpoint directly
- **THEN** the button stays hidden and operational details remain inaccessible.

#### Scenario: No configured owner

- **WHEN** the owner setting is empty or invalid
- **THEN** no viewer receives access.
