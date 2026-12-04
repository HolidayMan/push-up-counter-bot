## MODIFIED Requirements

### Requirement: Correct an approximate count by reply

The bot SHALL accept corrections from the attributed athlete in the configured group by direct reply to a tracked text result, including a confirmed result or refusal. The amount SHALL be a nonnegative whole number of at most six ASCII digits. Existing credits SHALL retain their exercise. Uncredited submissions SHALL require an explicit exercise. A correction SHALL retain the original owner, day and submission, record its manual source and previous and new amounts, and update the tracked result and dated totals atomically with respect to other corrections.

#### Scenario: Supply a count after a refusal
- **WHEN** the owner replies 40 to a tracked recognition refusal
- **THEN** the bot edits its tracked message with push-up and squat buttons. Only the owner’s current selection can create the credit. The saved result replaces the buttons.

#### Scenario: Correct a confirmed or estimated set
- **WHEN** the owner revises an earlier day's result and Telegram redelivers the reply
- **THEN** exactly one manual revision applies on the original day and the tracked result is edited.

#### Scenario: Ignore unrelated or unauthorized replies
- **WHEN** someone replies to an unlinked message, or a different person including an administrator replies to the result
- **THEN** the ledger remains unchanged.

#### Scenario: Repeated edits
- **WHEN** the owner sends several corrections to the same result
- **THEN** the newest valid reply determines the credited count, without an additional set or a high-confidence recognition claim.
