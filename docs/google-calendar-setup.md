# Google Calendar setup and daily planning

[README](../README.md#setup-and-verification) ·
[Project status](project-status.md) · [Architecture](architecture.md)

Each contributor or grader uses their own Google Cloud project and credentials.
Add your own account to your project's test-user list; no email exchange with the
maintainer is needed. The offline examples still run without Google credentials.
Live commands now read availability, evaluate a daily plan, and optionally publish
ordinary study events to an existing calendar named **School**.

## Google Cloud and OAuth setup

1. Sign in to the [Google Cloud Console](https://console.cloud.google.com/) with
   an account that has Google Calendar. Create and select a new project.
2. Open **APIs & Services > Library**, find **Google Calendar API**, and enable it.
3. Open **Google Auth Platform**, select **Get Started** if prompted, and complete
   **Branding** with your application name and support/contact email.
4. Choose **External** as the audience and leave the publishing status as
   **Testing**. Under **Audience > Test users**, add the Google account you will
   authorize. Workspace accounts may also need administrator approval.
5. Under **Data Access**, add these scopes:

   | Scope suffix (prefix `https://www.googleapis.com/auth/`) | Purpose |
   | --- | --- |
   | `calendar.calendarlist.readonly` | Discover calendars and their access roles |
   | `calendar.events.freebusy` | Read availability, including shared calendars |
   | `calendar.events.readonly` | Display readable events and recurrence instances |
   | `calendar.events.owned` | Read/write study events on your existing owned School calendar |

6. Open **Clients > Create client**, select **Desktop app**, and create the client.
   Download its JSON and save it locally as `credentials.json` at the checkout
   root, or outside the repository. Do not paste credentials into Python code.
7. Install the project using the [README setup](../README.md#setup-and-verification),
   then run:

   ```bash
   uv run study-planner calendar-auth
   ```

   Sign in with your listed test account and grant all requested permissions.
   The browser flow uses PKCE, offline access, and a callback on `127.0.0.1` with
   an automatically chosen port and a 180-second timeout. It requires a browser
   and callback access on the same machine; headless/remote OAuth is not supported.

Google may change console labels. See its [Calendar Python quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python),
[scope reference](https://developers.google.com/workspace/calendar/api/auth), and
[desktop OAuth documentation](https://developers.google.com/identity/protocols/oauth2/native-app).
The old `calendar.app.created` scope cannot authorize writes to an existing School
calendar. After upgrading from earlier versions, run `calendar-auth` again;
the loader detects missing scopes and requests new consent.

## Credential storage and failures

`credentials.json` identifies the application. Generated `token.json` contains
your private access/refresh tokens. Both default to the current working directory.
They are ignored by Git, as is `client_secret*.json`. Verify local exclusions with:

```bash
git check-ignore credentials.json token.json
```

Never commit, share, log, or display these files in a recording. Custom filenames
are not automatically ignored. To use an existing directory outside the checkout:

```bash
uv run study-planner calendar-auth \
  --credentials "$HOME/.config/study-planner/credentials.json" \
  --token "$HOME/.config/study-planner/token.json"
```

Create the directory and place the downloaded client file there first. All five
Calendar commands accept these options. Tokens are saved using atomic replacement
and owner-only file permissions on POSIX. A valid cache can work without the
original client file; when supplied, the client ID must match the cache.

Only `calendar-auth` opens a browser. The other commands reuse/refresh cached
credentials and tell you to authorize if needed. Network failures preserve tokens.
For invalid client JSON, download a new Desktop app configuration. For malformed,
revoked, expired, or incompatible tokens, rerun authentication with the same paths.
For a 403, check consent, Calendar API enablement, account policy, and calendar
sharing. Do not assume every 403 is a missing OAuth scope.

Testing refresh tokens for Calendar normally expire after seven days. Testing
supports up to 100 listed users and does not need public-app verification for this
workflow. See [token expiration](https://developers.google.com/identity/protocols/oauth2#expiration)
and [audience settings](https://support.google.com/cloud/answer/15549945).

## Commands

| Command | Reads | Writes |
| --- | --- | --- |
| `calendar-auth` | Local credentials; OAuth endpoints | Local tokens only |
| `calendar-list` | All accessible calendar-list entries, including hidden calendars | None |
| `calendar-show` | One day's events, or anonymous busy intervals for free/busy-only access | None |
| `calendar-plan INPUT.json` | Current availability plus JSON evidence | None |
| `calendar-sync INPUT.json` | Current availability, JSON evidence, and prior tagged study events | Only this plan/day's study events on the target |

```bash
uv run study-planner calendar-list
uv run study-planner calendar-show --date 2030-01-10
uv run study-planner calendar-show --date 2030-01-10 --calendar-id CALENDAR_ID
uv run study-planner calendar-show --date 2030-01-10 --study-only
```

`calendar-show` defaults to today in `America/Vancouver`, on primary and selected
calendars. Repeat `--calendar-id` to choose explicit calendars. `--study-only`
shows tagged planner events on School; use `--target-calendar-id` to identify an
alternative owned target. `--timezone` controls the date boundary and display.
Historical viewing is supported. A calendar granting only free/busy access shows
anonymous intervals; titles cannot be recovered without event-read access.

## Evidence JSON and daily planning

Supply current observations for exactly three concepts and one exam:

```json
{
  "plan_id": "course-demo",
  "exam_date": "2030-01-16",
  "concept_difficulties": ["hard", "medium", "medium"],
  "concept_masteries": ["low", "low", "low"],
  "stress": "medium",
  "timezone": "America/Vancouver",
  "study_window": {"start": "09:00", "end": "18:00"}
}
```

Difficulties are `easy`, `medium`, or `hard`; mastery/stress are `low`, `medium`,
or `high`. Dates use `YYYY-MM-DD`; study hours use same-day `HH:MM`. Unknown fields
are rejected. JSON contains no credentials or busy blocks. `plan_id` is a stable
identifier containing letters, digits, underscores, or hyphens; keep it unchanged
when updating the observations for the same plan.

The supplied [struggling](../scenarios/live/struggling.json) and
[advanced](../scenarios/live/advanced.json) inputs use the **same plan ID** so they
can demonstrate replacing an existing plan or choosing rest. Their January 2030
dates are fixed examples, not a detected exam. Adjust the exam date and planning
date for your actual demonstration, keeping the exam after the study day.

```bash
uv run study-planner calendar-plan scenarios/live/struggling.json --date 2030-01-10
uv run study-planner calendar-sync scenarios/live/struggling.json --date 2030-01-10
uv run study-planner calendar-show --date 2030-01-10 --study-only
```

Planning defaults to today in the file's timezone, or Vancouver if omitted.
`--timezone` overrides the file; paired `--start HH:MM --end HH:MM` override study
hours. `--target-calendar-id` overrides target resolution. Repeated
`--busy-calendar-id` options replace default source selection, always retaining
the target as an availability source. Other evidence remains in JSON.

The live command calculates days remaining, reads a calendar snapshot, evaluates
all six actions, selects the best feasible action, and places concept sessions.
It shares the core daily pipeline with offline replay. It prints the target,
availability sources, timezone, action scores, and assigned sessions. Preview
never writes; `calendar-sync` writes without another prompt.

Past planning dates and exams on/before the planning date are rejected. Today's
elapsed time is excluded, rounded up to the next minute. Ambiguous/nonexistent
local study hours at timezone transitions are rejected; UTC interval arithmetic
handles elapsed durations. Mastery and stress are current supplied observations,
not inferred from calendar contents or completed sessions. Multi-day live planning
and automatic learning remain outside this version.

## Calendar differences and scheduling behavior

The target defaults to exactly one existing calendar named **School**, owned by
your account. Create it yourself in Google Calendar if missing. Duplicate names
require `--target-calendar-id`; shared calendars with writer access are not valid
targets in this version. The application does not create calendars.

Availability defaults to primary plus selected calendars, and always School even
if unchecked. Other unchecked calendars are excluded unless explicitly selected
with flags. Inspect `calendar-list` and the printed source list to verify coverage.

| Item visible in Google Calendar | Scheduling behavior |
| --- | --- |
| Ordinary Busy event on an included calendar | Blocks its overlapping time |
| Event marked Free | Displayed but does not block scheduling |
| Busy all-day event | Blocks the overlapping study window; end date is exclusive |
| Recurring event | Expanded occurrences and exceptions are read |
| Cancelled event | Ignored |
| Google Task overlay | Not read, scheduled, completed, or converted |
| Ordinary calendar named Tasks | Treated like any other selected/explicit calendar |

Google Tasks and Calendar events are distinct resources even though the UI can
display both. The [Tasks API](https://developers.google.com/tasks/reference/rest/v1/tasks)
does not expose task due times. **To reserve a commitment, create a Calendar Event
marked Busy**, rather than a Task. The planner prints this limitation; it cannot
detect or promise to avoid Tasks shown by Google's UI.

## Synchronization, retries, and cleanup

Published blocks are ordinary, nonrecurring Busy events, with concept names and
the chosen action. Private extended properties identify the application, plan,
planning date, and session. No attendees or invitations are created. Event titles
alone never identify a planner-owned event.

Repeat synchronization updates matching blocks, creates missing ones, and removes
obsolete blocks for that plan/day. Personal events and other plans are preserved.
A rest recommendation removes only matching future study blocks. Once any block
for that plan/day has started, synchronization is refused: completed study is not
modeled. User-made recurring conversions also require manual resolution.

The target's ordinary events are read separately so replaceable planner blocks
can be excluded without subtracting overlapping personal commitments. Other
source calendars use FreeBusy. Before publishing, availability and managed events
are rechecked; a changed snapshot aborts the run. Existing-event writes use ETags
when available. Desired writes complete before obsolete blocks are removed.

Google does not provide an atomic transaction across events. A failed operation
may leave a partial result; the CLI reports successful counts. Inspect the schedule
and retry: private session identities allow reconciliation, including when a
successful insert response was lost. Do not run concurrent synchronizations for
the same plan/day. There is still a race if another event changes during writes;
this is not a calendar locking system.

To clean up a demonstration, remove its tagged study events using Google Calendar,
or synchronize rest evidence before its blocks have started. Never clear School
as a whole. Changing the plan ID creates a separate plan and will not clean up the
old ID's events.

## Verification and video

Automated tests mock Google: they do not need tokens, open browsers, or write real
events. The maintainer confirms successful real-account integration testing. Detailed
checklist outcomes and the test date were not supplied; see [testing evidence](testing.md).
The following procedure supports independent reproduction:

1. Authenticate, list calendars, and inspect a date with a Busy event, a Free event,
   an all-day/recurring event, and a Task. Confirm only Busy events constrain plans.
2. Preview and publish struggling evidence; inspect the study blocks on School.
3. Repeat unchanged input and confirm no duplicates. Update evidence/window and
   confirm only this plan's blocks change; try advanced evidence/rest as applicable.
4. Check that personal commitments remain intact and clean up the demonstration.

[Watch the live Google Calendar demonstration](google_calendar_live.mp4).
The recording begins after Google Cloud project setup and acquisition of
`credentials.json`; follow the setup instructions above for those steps.
Credential acquisition and file contents are omitted to avoid exposing secrets.

The video shows initial browser authorization, the JSON planning input, a live
plan generated around existing Calendar events, synchronization, and the resulting
study events in Google Calendar. It demonstrates the end-to-end workflow for the
shown input; the broader manual checklist above supports additional verification.
