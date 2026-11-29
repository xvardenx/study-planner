# Google Calendar setup for contributors and graders

[README](../README.md#setup-and-verification) ·
[Project status](project-status.md#remaining-deliverables)

Each person running the live integration should use their own Google Cloud
project and OAuth credentials. This keeps credentials private and avoids needing
the repository maintainer to add graders' email addresses to a shared project.
You add your own Google account as a test user in your own project instead.

**Current status:** Desktop OAuth authentication, local token storage, and
Calendar client construction are implemented. Calendar availability queries,
calendar creation, event operations, and planner integration are still pending.
The authentication command below does not read or change calendars or events. The
[offline examples](../README.md#example-scenarios) work without credentials.

## Create your Google Cloud project

1. Sign in to the [Google Cloud Console](https://console.cloud.google.com/) using
   an account with Google Calendar enabled.
2. Open the project selector and choose **New Project**. Give it a name such as
   `Study Planner Course Demo`, create it, and select it as the active project.
3. Open **APIs & Services > Library**, search for **Google Calendar API**, and
   select **Enable**.

## Configure the OAuth consent screen

1. Open **Google Auth Platform**. If prompted, select **Get Started**.
2. In **Branding**, enter the app name and your support/contact email as requested.
3. Choose **External** as the audience. This supports a personal Google account;
   **Internal** is for accounts within a Google Workspace organization.
4. Complete the configuration and leave the publishing status as **Testing**
   under **Audience**. Public-app verification is not needed for this testing
   workflow.
5. Under **Audience > Test users**, choose **Add users**, enter the Google account
   email you will use to authorize Calendar access, and save it. Use that same
   account when signing in during authorization.
6. Under **Data Access**, add the two scopes requested by this application:
   `https://www.googleapis.com/auth/calendar.freebusy` (view your availability)
   and `https://www.googleapis.com/auth/calendar.app.created` (create secondary
   calendars and manage their events). These prepare for a dedicated study
   calendar; they do not allow reading existing exam-event descriptions. See
   [Google's Calendar scope descriptions](https://developers.google.com/workspace/calendar/api/auth).

Google may adjust console labels. Its
[Calendar Python quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python)
and [audience settings guide](https://support.google.com/cloud/answer/15549945)
describe the corresponding settings.

## Download desktop OAuth credentials

1. Open **Google Auth Platform > Clients** and choose **Create client**.
2. Select **Desktop app** as the application type because the planner runs locally
   as a Python CLI. Give the client a recognizable name and create it.
3. Download the client's JSON configuration and rename it `credentials.json`.
4. Keep the file locally. For development, it can be placed at the repository
   root, where it is already ignored by Git. Do not paste its contents into
   Python source or commit it. An outside-repository location is also supported
   through the `--credentials` and `--token` options below.
5. From the repository root, verify the file is ignored before staging changes:

   ```bash
   git check-ignore credentials.json
   ```

   Expected output: `credentials.json`.

Do not share this file.

## Authorization and token handling

After completing the [repository setup](../README.md#setup-and-verification), run
this command from the repository root:

```bash
uv run study-planner calendar-auth
```

It loads `credentials.json` and caches tokens in `token.json` in the current
working directory. To keep both files outside the checkout, provide paths to
existing directories, for example:

```bash
uv run study-planner calendar-auth \
  --credentials "$HOME/.config/study-planner/credentials.json" \
  --token "$HOME/.config/study-planner/token.json"
```

Create that directory and place your downloaded client JSON there beforehand.
Custom filenames must also stay outside Git; the existing ignore rules only
cover the documented credential filenames.

On first use, the command opens the system browser. Sign in to your listed test
account and grant both Calendar permissions within 180 seconds. The response
returns through `127.0.0.1` on an automatically selected local port. This requires
a local browser and callback access on the machine running the CLI; remote or
headless authorization is not implemented. The Google OAuth library uses PKCE
and requests offline access for this desktop flow; see
[Google's desktop OAuth guidance](https://developers.google.com/identity/protocols/oauth2/native-app).

Successful authorization stores access and refresh tokens locally with an atomic
file replacement and owner-only permissions on POSIX systems. Repeating the
command reuses valid tokens or refreshes expired tokens without opening a browser.
The command reports that authorization and client setup succeeded. This confirms
neither Calendar API enablement nor successful event operations; no Calendar
requests are executed.

`credentials.json` identifies the application; `token.json` grants access on
behalf of the signed-in user. Never commit, share, or display tokens in logs,
screenshots, or recordings. Restrict token-file access to your local user.
The repository already ignores `credentials.json`, `token.json`, and
`client_secret*.json`; see the [credential rules](../AGENTS.md).

For an External app in Testing, Calendar refresh tokens normally expire after
**seven days**. Run `calendar-auth` again to authorize when a refresh token expires
or is revoked. Testing supports up to **100 listed test users**, which is sufficient
for an individual's course demonstration. See Google's
[refresh-token expiration rules](https://developers.google.com/identity/protocols/oauth2#expiration)
and [audience settings guide](https://support.google.com/cloud/answer/15549945).
School-managed Google accounts may additionally require administrator approval
for third-party app access.

Missing or malformed client files require a new Desktop app JSON download.
Malformed token caches or tokens for another client/scope set are replaced only
after successful interactive authorization. Network failures preserve the cache:
check connectivity and retry instead of deleting tokens. For changed permissions
reported during refresh, move the old cache aside and rerun authorization. Check
file permissions and destination-directory existence for storage errors.

### Using authentication from Python

```python
from pathlib import Path

from study_planner.calendar.auth import load_credentials
from study_planner.calendar.google import build_calendar_service

credentials = load_credentials(
    Path("credentials.json"), Path("token.json"), interactive=False
)
service = build_calendar_service(credentials)
```

`load_credentials` defaults to noninteractive operation: it reuses or refreshes
cached credentials and raises `CalendarAuthError` if authorization is needed.
Only callers explicitly passing `interactive=True`, such as `calendar-auth`,
can open a browser. A valid cache can be used without the original client file;
when that file is present, its client ID must match the cache.

Future availability/event functions should receive the constructed `service` as
an argument. They should not read files or start OAuth themselves. Build it once
per application run and reuse it. Google's authorized transport refreshes access
tokens during API requests; that transport does not persist updates to our cache.
The next call to `load_credentials` refreshes and saves the cached tokens if
needed. Availability queries and event functions are not implemented yet.

## Reproduction and demonstration recording

Graders can currently reproduce the planner without Google setup using the
[README example commands](../README.md#example-scenarios), including the supplied
busy blocks and scheduled-session output. This verifies the offline flow only.

When event integration is delivered, add its exact live scenario commands here.
Demonstrate event creation in a dedicated test calendar and explain how to remove
the created events. For now, only authentication can be reproduced live.

A supplementary video should include two clearly marked chapters:

1. Google Cloud setup, test-user registration, and downloading the desktop client
   JSON, without displaying credential contents or private account details.
2. Running contrasting scenarios and showing the resulting study events in
   Google Calendar, with tokens and unrelated calendar entries hidden.

Link the recording from the README when available. It supplements the written
instructions and live reproduction; it does not establish that the Calendar
deliverable is complete on its own. Confirm any alternative grading arrangement
with the course staff if they cannot perform the Google setup.
