## Decisions

Before computing whole-clip optical flow for a heavy verification attempt, require both existing leg tracks to place a bottom in the same estimated interval within the two-frame bilateral tolerance on more than half the cycles. This gate only selects candidates for verification.

When bilateral confirmation is absent, compare the observed distance between ankles at each bottom with the distance on return. Use the median of at least two visible samples in each phase. Require a contraction greater than twice the single-foot stability allowance, scaled by standing leg length, on every candidate over at least two cycles. This rejects a recurrent stepping pattern while ignoring a single ankle jitter or a consistently wide stance.
