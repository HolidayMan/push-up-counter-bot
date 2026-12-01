# mini-app Specification

## Purpose
TBD - created by archiving change telegram-mini-app. Update Purpose after archive.
## Requirements
### Requirement: View the group diary and manage personal goals

The Mini App SHALL authenticate group members before exposing workout records or changing goals.

#### Scenario: View activity from an earlier week

- **WHEN** a member selects a previous week
- **THEN** the app shows actual repetitions and targets for that week and displays current debt separately.

#### Scenario: Inspect a set

- **WHEN** a member opens a credited set
- **THEN** they can see the participant, exercise, date, credited count, estimate status and a link to the original group message when available.

#### Scenario: Save goals

- **WHEN** a member saves daily targets
- **THEN** the bot applies them only to the authenticated participant with the same effective dates as a goal command.

#### Scenario: Access without a verified group membership

- **WHEN** a request lacks a valid Telegram launch or the requester cannot be verified as a member
- **THEN** the API discloses no group ledger data and makes no goal change.

#### Scenario: Watch one recording

- **WHEN** an authenticated group member selects playback for a recorded set
- **THEN** the bot retrieves that Telegram file on demand and streams it without persisting it on the server. Browsing statistics fetches no media.
