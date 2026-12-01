## ADDED Requirements

### Requirement: Deploy a selected version

Operators SHALL be able to deploy a tagged main release through GitHub Actions while keeping the production ledger.

#### Scenario: An operator selects a previous release

- **WHEN** an operator dispatches the workflow on main with a valid release version
- **THEN** the server deploys the corresponding revision with the existing PostgreSQL volume.

#### Scenario: An operator enters an unknown release

- **WHEN** the requested version does not resolve to a release tag on main
- **THEN** the request fails before the application is switched.
