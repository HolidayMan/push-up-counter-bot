## Why

A cropped-motion estimate can spend a second pose pass on a video where the original detector barely sees the legs. Alternating reverse lunges can also produce isolated squat-like knee cycles.

## What Changes

Reserve heavy verification for estimates with preliminary bilateral support across a majority of cycles. Abstain when a repeated split stance closes on every candidate return.

## Capabilities

### Modified Capabilities
- video-submissions: Qualify heavy verification and reject stepping-stance estimates.

## Impact

The existing confirmation checks and count semantics apply after the gate.
