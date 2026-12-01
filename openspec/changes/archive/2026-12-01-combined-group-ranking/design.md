## Context

The group tab requests one exercise ranking at a time. Each ranking is limited to 100 rows and includes participants with credited repetitions or an eligible goal for that exercise.

## Decisions

The existing dashboard endpoint accepts `exercise=all` and an optional `sort` exercise. Calculate both scores together, use the union of eligible participants, and apply the limit after sorting. Single-exercise requests retain their response shape. Ties in the combined table use the other exercise, then name and user ID.

Keep exercise selection and combined sort in group view state so they survive period changes and navigation into a member's profile. Use table headings as sort controls and mark the active column for assistive technology.

## Migration Plan

Deploy the API and Pages assets through the existing release workflow. The ranked data uses the current ledger and requires no schema migration.
