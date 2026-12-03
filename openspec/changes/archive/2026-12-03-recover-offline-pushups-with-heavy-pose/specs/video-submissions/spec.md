## ADDED Requirements

### Requirement: Recover locally corroborated push-ups
After ordinary offline sampling produces no numeric result, the bot SHALL retry pose on the original recording when positive motion is eligible and the original decision lacks sufficient evidence. It SHALL accept a positive result only when replacement pose and original motion satisfy the existing confirmation checks.

#### Scenario: Heavy pose confirms motion events
- **WHEN** the replacement pose and eligible motion agree on the number and timing of all completed repetitions
- **THEN** the bot returns the confirmed count and records the heavy pose model variant.

#### Scenario: Independent confirmation is unavailable
- **WHEN** replacement pose disagrees, fails, or remains ineligible
- **THEN** the bot retains the original abstention.
