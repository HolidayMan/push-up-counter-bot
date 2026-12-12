## Context

Push-up and squat goals are effective-dated per member. Credited sets store their group-local day. Rest schedules, exclusions and training attendance are also dated.

## Goals / Non-Goals

Align daily ranking rows with the selected day and exercise. Preserve ranking ordering, streak policy and the week and all-time captions.

## Decisions

Reuse the batched daily goal query with an optional exercise filter and the authenticated dashboard's current group-local date. The daily response carries raw repetitions across the selected exercises and goal progress capped per active target. The combined caption distinguishes these values when an exercise has surplus repetitions and another has an unmet target. An absent prior goal row supplies no target. The existing current-day field remains available to older clients.

## Risks / Trade-offs

Missing historical records cannot establish an unrecorded target. The historical caption reports the absence of a recorded goal. Rest can coexist with credited repetitions. The current membership streak remains separately labelled on past days.
