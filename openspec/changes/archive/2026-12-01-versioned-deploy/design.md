## Context

The server keeps Docker images by Git revision. PostgreSQL persists separately.

## Decisions

Use the CI run number for a stable version tag. Resolve the tag on the server under the deployment lock. Keep the release tooling outside the checkout so an older application can be restored using the current deployment protocol.

## Risks

Database changes must remain compatible with supported rollback targets. A release switch cannot reverse a destructive data migration.
