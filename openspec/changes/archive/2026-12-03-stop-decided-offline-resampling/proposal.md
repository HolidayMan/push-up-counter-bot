## Why

Offline fallback decodes and analyzes a third video even when two equal numeric votes already decide the estimate.

## What Changes

Stop local resampling once two readings agree. Record the votes actually obtained.

## Capabilities

### Modified Capabilities
- video-submissions: Avoid redundant local resampling.

## Impact

Applies to the bot fallback around the pinned engine.
