# Delivery and development

## Purpose

Exercise the group's scoring workflow locally and release tested monolithic builds.

## Requirements

### Requirement: Isolate local development

Developers SHALL be able to run the bot and engine in one application container with a personal bot token, a local test group and an isolated PostgreSQL volume.

#### Scenario: Restart a local group

- **WHEN** a developer runs `./dev down` followed by `./dev up`
- **THEN** previously recorded results remain available in the local development database.

#### Scenario: Run automated tests without Telegram credentials

- **WHEN** a contributor runs `./dev test` from a clean checkout with Docker Compose
- **THEN** the suite exercises a disposable PostgreSQL database and never polls Telegram.

### Requirement: Test pull requests and deploy main

CI SHALL run the tests on pull requests targeting main. A successful push build on main SHALL request deployment of that exact commit to Hetzner.

#### Scenario: A contributor opens a pull request

- **WHEN** the pull request targets main
- **THEN** the Tests check runs without production credentials and the deployment job is skipped.

#### Scenario: The candidate application fails to start

- **WHEN** startup fails during a release and there is a previously healthy application revision
- **THEN** the deployment restores that revision with the existing PostgreSQL volume and reports failure.
