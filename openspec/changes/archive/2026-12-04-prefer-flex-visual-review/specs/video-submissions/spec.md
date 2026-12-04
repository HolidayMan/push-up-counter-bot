## ADDED Requirements

### Requirement: Prefer Flex for eligible Terra visual review

REPS SHALL prefer Flex on paid GPT-6.1 Terra visual requests unless the operator selects Standard. The same transport policy SHALL apply to engine and cropped activity review. Each logical review SHALL retain its original timeout budget and may return at most one visual result.

#### Scenario: Flex accepts the review

- **WHEN** a Terra review succeeds on Flex
- **THEN** the bot uses that response and records the reported tier and available token usage.

#### Scenario: Flex explicitly rejects the tier or lacks capacity

- **WHEN** the API identifies Flex capacity exhaustion or rejects the requested tier and time remains
- **THEN** the transport makes one Standard request with identical evidence and records the fallback reason.

#### Scenario: Acceptance is ambiguous or the rejection is unrelated

- **WHEN** the transfer times out, credentials fail, quota or rate limits are reached, or an unrecognized error occurs
- **THEN** the transport ends the logical request without replaying it on another tier.

#### Scenario: The operator disables Flex

- **WHEN** the operator selects Standard for Terra
- **THEN** both visual review paths request Standard directly.
