# REPS Mini App

## Purpose

Give verified Telegram group members access to their exercise diary, personal goals, rest and training schedules, Daily streak calendar and group rankings.
## Requirements
### Requirement: View the group diary and manage personal goals

The Mini App SHALL authenticate group members before exposing workout records or changing goals.

#### Scenario: View activity from an earlier week

- **WHEN** a member selects a previous week
- **THEN** the app shows actual repetitions and targets for that week and displays current debt separately.

#### Scenario: Inspect a set

- **WHEN** a member opens a credited set
- **THEN** they can see the participant, exercise, date, credited count, estimate status and a link to the original group message when available.

#### Scenario: Save goals

- **WHEN** a member saves daily targets
- **THEN** the bot applies them only to the authenticated participant with the same effective dates as a goal command.

#### Scenario: Access without a verified group membership

- **WHEN** a request lacks a valid Telegram launch or the requester cannot be verified as a member
- **THEN** the API discloses no group ledger data and makes no goal change.

#### Scenario: Watch one recording

- **WHEN** an authenticated group member selects playback for a recorded set
- **THEN** the bot retrieves that Telegram file on demand and streams it without persisting it on the server. Browsing statistics fetches no media.

### Requirement: Launch REPS directly from the group

The bot SHALL provide a REPS launch link in group menu replies when the Mini App URL is configured. The link SHALL reflect whether Telegram advertises an enabled Main Mini App for the bot.

#### Scenario: Open REPS from a group menu

- **WHEN** a member requests the menu in the configured group and the bot's Main Mini App is enabled in Telegram
- **THEN** the Open REPS button links to `https://t.me/{bot_username}?startapp=reps` so Telegram can launch the app in the group context.

#### Scenario: BotFather setup is pending

- **WHEN** a member requests the menu in the configured group before Telegram reports an enabled Main Mini App
- **THEN** the Open REPS button links to `https://t.me/{bot_username}?start=reps` so the member can open REPS from the bot's private chat.

### Requirement: Host the public interface separately

The production Mini App SHALL serve its browser assets from the repository's GitHub Pages project URL and access group data through the authenticated Hetzner API.

#### Scenario: An anonymous visitor opens the Pages URL

- **WHEN** a visitor opens the public frontend without a fresh signed Telegram launch
- **THEN** group data and recordings remain inaccessible.

#### Scenario: A group member launches REPS

- **WHEN** a Telegram member opens the Pages frontend with valid launch data
- **THEN** the browser can access the approved API origin for stats, personal settings and on-demand playback.

### Requirement: Remove a personal set

REPS SHALL let authenticated group members confirm removal of a specific set credited to them and SHALL report whether the submitted group video was removed.

#### Scenario: Correct a misattributed set

- **WHEN** a member confirms deletion of their set
- **THEN** the diary, playback and totals exclude it, the bot requests deletion of the submitted group message and the same media can be credited on a new submission.

#### Scenario: Preserve ownership and idempotency

- **WHEN** another participant requests deletion or Telegram redelivers the original processed update
- **THEN** another participant cannot remove the record and the original update cannot recreate a removed set.

#### Scenario: Telegram refuses group video removal

- **WHEN** the ledger correction succeeds and Telegram refuses deletion of the group message
- **THEN** the correction remains effective and the member sees that the group copy may still be present.

### Requirement: Owner operations view

The Mini App SHALL expose read-only operational summaries and recent submission outcomes exclusively to the configured Telegram owner who is a group member.

#### Scenario: Owner opens operations

- **WHEN** the verified owner opens the Mini App
- **THEN** a button opens the operating summary and recent results.

#### Scenario: Another member requests operations

- **WHEN** another member views the owner profile or requests the operations endpoint directly
- **THEN** the button stays hidden and operational details remain inaccessible.

#### Scenario: No configured owner

- **WHEN** the owner setting is empty or invalid
- **THEN** no viewer receives access.

### Requirement: Provide a pinnable REPS shortcut

The bot SHALL list `/reps` first in the configured group's command menu when a Mini App URL is configured. The command SHALL produce a short message with the same launch button as a group menu reply.

#### Scenario: Get a shortcut to pin in the group

- **WHEN** a member uses `/reps` in the configured group with the Mini App enabled
- **THEN** the bot posts a message in that conversation with one button labelled “Открыть REPS”, ready to pin.

#### Scenario: The Mini App URL is absent

- **WHEN** the bot runs without a Mini App URL
- **THEN** the group command menu omits `/reps` and an explicitly entered `/reps` receives an unavailable message.

### Requirement: Compare both exercises in the group ranking

The Mini App SHALL offer a combined group ranking with separate totals for push-ups and squats over the selected period. It SHALL include a participant eligible for either exercise and show zero for an exercise with no credited repetitions. Both exercise headings SHALL offer descending sort, breaking ties by the other exercise, name and user ID. Sorting SHALL occur before the ranking limit.

#### Scenario: Sort the combined week by squats

- **WHEN** a member selects the combined view for a week and taps the squat heading
- **THEN** the table shows both weekly totals and places the participant with more squats first.

#### Scenario: Include members who train one exercise

- **WHEN** one participant records push-ups and another has only an eligible squat goal in the selected period
- **THEN** both appear, with zero wherever there are no credited repetitions.

### Requirement: Show completed and remaining repetitions on the statistics card

For a selected day or week with targets, the statistics card SHALL sum repetitions toward each exercise’s daily target, capped separately per exercise and day. Below the progress bar it SHALL show the percentage fulfilled and repetitions remaining, counting confirmed attendance toward fulfillment. A completed day SHALL instead show a congratulations message and the actual repetitions on exercises with active targets alongside the target. For a period without targets, the card SHALL show actual repetitions across exercises. Individual exercise cards SHALL show uncapped credited totals.

#### Scenario: An exercise target is partially complete

- **WHEN** a member has completed 60 actual repetitions of a 150-repetition target
- **THEN** the card prominently shows 60, with 40% complete and 90 remaining under the progress bar.

#### Scenario: A workout fulfills the target

- **WHEN** a member confirms a scheduled training session that satisfies the selected day's remaining targets
- **THEN** the card celebrates completion and shows actual repetitions on targeted exercises alongside the target. Attendance adds no repetitions.

### Requirement: Track consecutive completed daily goals

The Mini App SHALL show progress toward active exercise goals, indicate daily completion, and count consecutive completed goal days. The group day ranking SHALL show each listed participant’s credited repetitions, effective goal and status for the selected group-local day and exercise selection. It SHALL distinguish rest and the absence of a recorded goal. The week and all-time rankings SHALL show progress toward today’s goals.

#### Scenario: Exercise without a target

- **WHEN** a member logs 40 push-ups toward a target of 100 and 20 squats without a target
- **THEN** the goal card shows 40 of 100 and 60 remaining, and the squat card shows 20.

#### Scenario: Complete a daily goal after a rest day

- **WHEN** a member completes two goal days separated by a rest day
- **THEN** the second day displays a completed goal with a two-day streak.

#### Scenario: Miss an active goal

- **WHEN** an ordinary goal day ends below target after the member has exhausted available weekly rest and freezes
- **THEN** its history entry shows a missed goal and the streak resets.

#### Scenario: Navigate to a past day before a goal change

- **WHEN** a participant logged 107 push-ups toward a goal of 100 yesterday and has a goal of 120 today
- **THEN** navigating back shows yesterday’s date and 107/100 complete, and navigating forward shows today’s actual progress toward 120.

#### Scenario: Compare a past day without an applicable goal

- **WHEN** a participant logged repetitions before their first recorded goal or on a rest day
- **THEN** the daily row shows the selected exercise repetitions and the corresponding no-recorded-goal or rest label.

### Requirement: Inspect the Daily streak calendar and freeze balance

For a member with a current positive goal, REPS SHALL show the Daily streak beside the header logo and in that member’s group ranking row. The header control SHALL open the monthly calendar with the viewer’s freeze balance.

#### Scenario: Open the header star

- **WHEN** a member taps the header star
- **THEN** the calendar distinguishes completed, rest, training, frozen and missed days. The header star fills with today's progress and glows on completion.

#### Scenario: Protect a missed goal

- **WHEN** a past goal is missed with no movable rest date or unallocated weekly rest left and a freeze available
- **THEN** one freeze is consumed and the streak is preserved. A member starts with two freezes and earns one after each ten uninterrupted completed days.

#### Scenario: Protect scheduled days

- **WHEN** a rest day or unskipped scheduled training day ends
- **THEN** an uncompleted protected day preserves the streak length and freeze balance. It interrupts the sequence of ten completed days used to earn a freeze.

#### Scenario: An ordinary goal day is still in progress

- **WHEN** today's goal is partially complete
- **THEN** the header star reflects the fraction completed and the freeze balance is unchanged.

### Requirement: Adapt appearance and streak controls to the member

The Mini App SHALL follow the device color scheme and expose streaks only for participants with a current positive goal. Training marks SHALL use a recognizable dumbbell in the calendar and legend.

#### Scenario: Log repetitions without a target

- **WHEN** a member without a goal records repetitions
- **THEN** their stats and ranking remain available and their header and group row omit the streak.

#### Scenario: Rest with an active target

- **WHEN** a member with an active target has a rest day
- **THEN** the streak calendar remains available.

#### Scenario: Identify the signed-in member

- **WHEN** Telegram supplies a profile photo for the viewer
- **THEN** the header displays it and falls back to initials if the photo is missing or fails to load.

#### Scenario: Change device appearance

- **WHEN** the device changes between light and dark appearance
- **THEN** the interface switches palette and workout symbols remain visible.

### Requirement: Show the count confidence in operations

The owner operations view SHALL show the confidence grade for recently credited submissions with a recorded grade.

#### Scenario: Inspect a credited submission

- **WHEN** the owner inspects a recent set for which the bot recorded a confidence grade
- **THEN** the operations view shows the grade alongside the credited count and available recognition votes.

### Requirement: Control quiet mode in the owner operations view

The Mini App SHALL let the configured owner toggle quiet mode for the group after verifying their Telegram launch and active membership. The control SHALL display the persisted value and report save failures.

#### Scenario: Disable quiet mode and reopen operations

- **WHEN** the owner turns off quiet mode and reopens REPS
- **THEN** the switch shows the disabled state.

#### Scenario: Deny other members access to the setting

- **WHEN** another Telegram group member calls the quiet mode endpoint
- **THEN** the API refuses the change.

### Requirement: Review a personal uncredited set
The Mini App SHALL display a compact review card on the home screen only when the authenticated participant has submissions awaiting review. It SHALL show the original date and time and require an explicit exercise and whole count. It SHALL resolve an existing owned submission using the same transaction as Telegram, with no new submission or media access.

#### Scenario: Resolve a historical refusal
- **WHEN** an authenticated participant records a count and exercise for their earlier refusal
- **THEN** the item leaves the queue, the original day's totals and streak reflect the credit, and the tracked group result shows the manual provenance.

#### Scenario: Another surface resolves the same video
- **WHEN** Telegram and the Mini App submit competing choices
- **THEN** only one credit is created and the stale form refreshes the current state.

#### Scenario: Another athlete's refusal
- **WHEN** a group member views another participant or submits their set ID
- **THEN** the review card and endpoint provide no access to that other participant's review item.

### Requirement: Take a rest day from personal statistics

The current personal dashboard SHALL offer eligible members the same rest-day action available in Goals below the main progress metrics.

#### Scenario: An eligible member takes today off

- **WHEN** the member activates the dashboard shortcut
- **THEN** the app submits the existing request once and displays the returned outcome after refreshing progress.

#### Scenario: Rest is unavailable

- **WHEN** today is already a rest day, confirmed training or the weekly allowance prevents rest, or the member is viewing a past period
- **THEN** the dashboard omits the shortcut.
