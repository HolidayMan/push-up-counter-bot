## Decisions

Compose sets `PUSHUP_REVIEW_SERVICE_TIER` to `flex` by default. The shared engine transport opts in only for the exact Terra model alias. A missing engine setting retains its existing project routing. The bot and engine crop judges use the same transport as full-frame review.

Each logical request has one monotonic deadline covering both HTTP transfers. A structured capacity or unsupported-tier rejection can switch the request to explicit Standard once. Errors after possible acceptance are terminal for that request. Only numeric usage, selected and reported tiers, and bounded outcome codes enter the transport log.

## Rollout

Merge the reviewed engine commit first and retain that commit in main history. The bot pins its full hash and installs its service-tier extra. Operators can set `PUSHUP_REVIEW_SERVICE_TIER=default` and recreate the bot to select Standard.
