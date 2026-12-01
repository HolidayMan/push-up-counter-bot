## Context

The engine returns a count when independent sources agree on timestamps and an estimate for measurable exercise without a quorum.

## Goals / Non-Goals

Preserve the distinction in Telegram and the ledger while crediting both outcomes. Preserve attribution and duplicate protection.

## Decisions

Try the engine locally before paid review. When visual review cannot resolve a clip, resample at two different frame rates. Each pass contributes at most one measurement. Resolve ties using distance to the observed counts. Save the estimate alongside credited reps. Requeue historical estimates at startup and preserve the original numeric estimate as a fallback on terminal processing errors.

## Risks / Trade-offs

Sampling passes are correlated. An estimate can be wrong even when several passes match. Without measurable exercise, no numeric credit is possible.
