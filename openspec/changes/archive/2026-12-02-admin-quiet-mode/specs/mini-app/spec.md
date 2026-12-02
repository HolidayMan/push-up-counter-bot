## ADDED Requirements

### Requirement: Control quiet mode in the owner operations view

The Mini App SHALL let the configured owner toggle quiet mode for the group after verifying their Telegram launch and active membership. The control SHALL display the persisted value and report save failures.

#### Scenario: Disable quiet mode and reopen operations

- **WHEN** the owner turns off quiet mode and reopens REPS
- **THEN** the switch shows the disabled state.

#### Scenario: Deny other members access to the setting

- **WHEN** another Telegram group member calls the quiet mode endpoint
- **THEN** the API refuses the change.
