## ADDED Requirements

### Requirement: Take a rest day from personal statistics

The current personal dashboard SHALL offer eligible members the same rest-day action available in Goals below the main progress metrics.

#### Scenario: An eligible member takes today off

- **WHEN** the member activates the dashboard shortcut
- **THEN** the app submits the existing request once and displays the returned outcome after refreshing progress.

#### Scenario: Rest is unavailable

- **WHEN** today is already a rest day, confirmed training or the weekly allowance prevents rest, or the member is viewing a past period
- **THEN** the dashboard omits the shortcut.
