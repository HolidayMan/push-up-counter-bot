## ADDED Requirements

### Requirement: Review a personal uncredited set
The Mini App SHALL display a compact review card on the home screen only when the authenticated participant has submissions awaiting review. It SHALL show the original date and time and require an explicit exercise and whole count. It SHALL resolve an existing owned submission using the same transaction as Telegram, with no new submission or media access.

#### Scenario: Resolve a historical refusal
- **WHEN** an authenticated participant records a count and exercise for their earlier refusal
- **THEN** the item leaves the queue, the original day's totals and streak reflect the credit, and the tracked group result shows the manual provenance.

#### Scenario: Another surface resolves the same video
- **WHEN** Telegram and the Mini App submit competing choices
- **THEN** only one credit is created and the stale form refreshes the current state.

#### Scenario: Another athlete's refusal
- **WHEN** a group member views another participant or submits their set ID
- **THEN** the review card and endpoint provide no access to that other participant's review item.
