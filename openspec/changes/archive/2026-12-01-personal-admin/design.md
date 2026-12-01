## Decisions

Use the verified Telegram viewer ID and a single operator-configured owner ID. Keep the existing group membership requirement. Fetch operational details only on opening the screen and keep result lists bounded.

## Risks

Usernames and profile selections can change. Authorize using the signed numeric viewer identity on each request.
