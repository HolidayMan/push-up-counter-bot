## ADDED Requirements

### Requirement: Host the public interface separately

The production Mini App SHALL serve its browser assets from the repository's GitHub Pages project URL and access group data through the authenticated Hetzner API.

#### Scenario: An anonymous visitor opens the Pages URL

- **WHEN** a visitor opens the public frontend without a fresh signed Telegram launch
- **THEN** group data and recordings remain inaccessible.

#### Scenario: A group member launches REPS

- **WHEN** a Telegram member opens the Pages frontend with valid launch data
- **THEN** the browser can access the approved API origin for stats, personal settings and on-demand playback.
