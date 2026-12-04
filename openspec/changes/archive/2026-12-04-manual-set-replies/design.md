## Decisions

Use the original result message ID in the configured group as the only lookup key. The owner is the attributed athlete, including for forwarded videos. For an uncredited set, edit the tracked result with two inline exercise buttons. Store the pending count and requesting reply ID on the set. Bind each callback to the current result message, owner and pending reply. A newer number replaces this choice. Quiet-mode reactions have no result message to reply to.

Serialize changes on the original set, read its current credit under that lock, and retain the dated history in its existing JSON detail. The group message ID identifies each revision and orders concurrent corrections. Totals and streaks continue to derive from the original ledger row. Enqueue an edit of the original Telegram result within the same transaction.

The authenticated Mini App lists only the viewer’s unresolved sets, excluding existing squat credits, duplicates and superseded technical failures. Review is first-write-wins across the app and chat buttons. If a stale app retries the same saved choice it succeeds without another revision. A conflicting write refreshes the queue. No new table or backfill is required.
