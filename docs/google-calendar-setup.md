# Google Calendar setup for contributors and graders

[README](../README.md#setup-and-verification) ·
[Project status](project-status.md#remaining-deliverables)

Each person running the live integration should use their own Google Cloud
project and OAuth credentials. This keeps credentials private and avoids needing
the repository maintainer to add graders' email addresses to a shared project.
You add your own Google account as a test user in your own project instead.

**Current status:** Calendar API integration is not implemented. These steps
prepare Google Cloud credentials for that future integration; placing the file
in the repository does not enable Calendar access. There is currently no live
authentication or Calendar command to run. The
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
6. Under **Data Access**, configure only the Calendar scopes required by the
   integration. The repository does not yet define its final scopes; these must
   match the scopes requested by the eventual implementation. See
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
   Python source or commit it. An outside-repository location is also suitable
   once the integration supports configurable credential paths.
5. From the repository root, verify the file is ignored before staging changes:

   ```bash
   git check-ignore credentials.json
   ```

   Expected output: `credentials.json`.

Do not share this file.

## Authorization and token handling

Once implemented, the integration should open the system browser, let you sign
in to your listed test account, request the required Calendar permissions, and
receive the authorization response through a local loopback callback. The
Google OAuth library should use PKCE for this desktop flow; see
[Google's desktop OAuth guidance](https://developers.google.com/identity/protocols/oauth2/native-app).

The integration should then store your access and refresh tokens locally, for
example in `token.json`, to reuse the authorization on subsequent runs.
`credentials.json` identifies the application; `token.json` grants access on
behalf of the signed-in user. Never commit, share, or display tokens in logs,
screenshots, or recordings. Restrict token-file access to your local user.
The repository already ignores `credentials.json`, `token.json`, and
`client_secret*.json`; see the [credential rules](../AGENTS.md).

For an External app in Testing, Calendar refresh tokens normally expire after
**seven days**. The integration must handle expiry by requesting authorization
again. Testing supports up to **100 listed test users**, which is sufficient
for an individual's course demonstration. See Google's
[refresh-token expiration rules](https://developers.google.com/identity/protocols/oauth2#expiration)
and [audience settings guide](https://support.google.com/cloud/answer/15549945).
School-managed Google accounts may additionally require administrator approval
for third-party app access.

## Reproduction and demonstration recording

Graders can currently reproduce the planner without Google setup using the
[README example commands](../README.md#example-scenarios), including the supplied
busy blocks and scheduled-session output. This verifies the offline flow only.

When Calendar integration is delivered, add the exact live authorization and
scenario commands here, the required scopes, and the credential/token paths
actually used. Demonstrate event creation in a dedicated test calendar and
explain how to remove the created events.

A supplementary video should include two clearly marked chapters:

1. Google Cloud setup, test-user registration, and downloading the desktop client
   JSON, without displaying credential contents or private account details.
2. Running contrasting scenarios and showing the resulting study events in
   Google Calendar, with tokens and unrelated calendar entries hidden.

Link the recording from the README when available. It supplements the written
instructions and live reproduction; it does not establish that the Calendar
deliverable is complete on its own. Confirm any alternative grading arrangement
with the course staff if they cannot perform the Google setup.
