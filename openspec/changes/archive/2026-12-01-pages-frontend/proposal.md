## Why

Serve the public Mini App interface from GitHub Pages while retaining Telegram membership checks and private data on the existing API server.

## What Changes

Publish versioned static assets to the repository's Pages project URL. Allow authenticated cross-origin requests from the designated Pages origin and keep development same-origin.

## Capabilities

### Modified Capabilities

- `mini-app` supports a separate public frontend origin.

## Impact

Updates deployment, frontend asset paths, HTTP routing and launch configuration.
