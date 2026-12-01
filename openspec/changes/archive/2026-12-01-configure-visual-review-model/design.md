## Context

The bot runs local analysis first and requests paid visual review only when needed. The engine accepts a model argument for its API backend.

## Decisions

Resolve the effective model in Python in the paid branch. Put the fallback in one Python constant so Compose and development use the same value. Compose forwards the optional setting, and `./dev` gets its value from the private development environment file.

## Risks and mitigation

The provider may reject a configured model. The existing alternate local sampling path still handles unavailable visual review.
