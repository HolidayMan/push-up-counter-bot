## Decisions

Use the existing metadata table for the group-wide boolean setting. Default to enabled and reuse signed launch, group membership and configured owner checks on the write path. Read the setting when a result enters the notification queue. The frontend displays the last saved value while a save is pending.
