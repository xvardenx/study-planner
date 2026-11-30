"""Desktop OAuth authorization and private, local Google token storage."""

import json
import os
import tempfile
import webbrowser
from pathlib import Path

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import OAuth2Error

SCOPES = (
    "https://www.googleapis.com/auth/calendar.events.freebusy",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/calendar.events.owned",
)


class CalendarAuthError(Exception):
    """An actionable authentication failure safe to display without secrets."""


def _has_required_scopes(credentials: Credentials) -> bool:
    """Check both requested scopes and any narrower grant reported by Google."""
    return credentials.has_scopes(SCOPES) and (
        credentials.granted_scopes is None
        or set(SCOPES).issubset(credentials.granted_scopes)
    )


def _read_client(path: Path) -> dict | None:
    """Read an optional desktop client configuration without exposing its contents."""
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise CalendarAuthError(
            "Cannot read OAuth client configuration; download a Desktop app JSON file."
        ) from error
    installed = config.get("installed") if isinstance(config, dict) else None
    if not isinstance(installed, dict) or not all(
        installed.get(key)
        for key in ("client_id", "client_secret", "auth_uri", "token_uri")
    ):
        raise CalendarAuthError(
            "OAuth configuration must be a Desktop app client JSON."
        )
    return config


def _save_tokens(credentials: Credentials, path: Path) -> None:
    """Atomically replace a token cache with a private file in the same directory."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            # NamedTemporaryFile creates files with owner-only access on POSIX.
            stream.write(credentials.to_json())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError as error:
        raise CalendarAuthError(
            "Cannot save tokens; check the token directory exists and is writable."
        ) from error
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # Preserve the original storage error if cleanup also fails.
                pass


def _authorize(config: dict | None) -> Credentials:
    """Authorize through the system browser using PKCE and a loopback callback."""
    if config is None:
        raise CalendarAuthError(
            "OAuth client file is missing; download credentials.json for a Desktop app "
            "or supply --credentials."
        )
    try:
        flow = InstalledAppFlow.from_client_config(
            config, SCOPES, autogenerate_code_verifier=True
        )
        credentials = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=True,
            timeout_seconds=180,
            access_type="offline",
            prompt="consent",
            authorization_prompt_message="Complete authorization in your browser.",
        )
    except WSGITimeoutError as error:
        raise CalendarAuthError(
            "Authorization timed out after 180 seconds; run calendar-auth again."
        ) from error
    except (
        OAuth2Error,
        TransportError,
        OSError,
        ValueError,
        webbrowser.Error,
    ) as error:
        raise CalendarAuthError(
            "Authorization failed; check network access, consent, and that your "
            "Google account is listed as a test user, then run calendar-auth again."
        ) from error
    if not isinstance(credentials, Credentials):
        raise CalendarAuthError(
            "Authorization returned an unsupported credential type; "
            "use a Desktop app OAuth client and run calendar-auth again."
        )
    if not _has_required_scopes(credentials) or not credentials.refresh_token:
        raise CalendarAuthError(
            "Authorization did not grant all required permissions and offline access; "
            "run calendar-auth again and grant all required Calendar permissions."
        )
    return credentials


def load_credentials(
    credentials_path: Path = Path("credentials.json"),
    token_path: Path = Path("token.json"),
    *,
    interactive: bool = False,
) -> Credentials:
    """Load or refresh cached credentials, optionally allowing browser sign-in.

    Paths are relative to the current working directory unless absolute. A valid
    cache can be used without the original client JSON. Only explicit interactive
    callers may replace missing, malformed, revoked, or incompatible credentials.
    Network failures preserve the existing cache and never initiate sign-in.
    """
    credentials_path, token_path = Path(credentials_path), Path(token_path)
    if credentials_path.resolve() == token_path.resolve():
        raise CalendarAuthError("Client configuration and token paths must differ.")
    config = _read_client(credentials_path)
    credentials = None
    try:
        info = json.loads(token_path.read_text(encoding="utf-8"))
        if not isinstance(info, dict):
            raise TypeError("Expected a token object")
        credentials = Credentials.from_authorized_user_info(info)
    except FileNotFoundError:
        pass
    except (ValueError, TypeError, KeyError, AttributeError):
        if not interactive:
            raise CalendarAuthError(
                "Token cache is malformed; run calendar-auth to authorize again."
            ) from None
    except OSError as error:
        raise CalendarAuthError(
            "Cannot read token cache; check file permissions."
        ) from error

    if credentials is not None:
        if not _has_required_scopes(credentials) or (
            config is not None
            and credentials.client_id != config["installed"]["client_id"]
        ):
            credentials = None
        elif credentials.valid:
            return credentials
        elif credentials.refresh_token:
            try:
                credentials.refresh(Request())
            except RefreshError as error:
                details = error.args[1] if len(error.args) > 1 else None
                if (
                    isinstance(details, dict)
                    and details.get("error") == "invalid_grant"
                ):
                    credentials = None
                else:
                    raise CalendarAuthError(
                        "Token refresh failed; check network access and OAuth client "
                        "configuration, then retry. Existing tokens were preserved."
                    ) from error
            except TransportError as error:
                raise CalendarAuthError(
                    "Cannot reach Google to refresh tokens; check your network and retry."
                ) from error
            else:
                if not _has_required_scopes(credentials):
                    raise CalendarAuthError(
                        "Refreshed tokens lack required permissions; run calendar-auth "
                        "again after moving the old token cache aside."
                    )
                _save_tokens(credentials, token_path)
                return credentials
    if not interactive:
        raise CalendarAuthError(
            "Calendar authorization is missing, expired, or incompatible; "
            "run calendar-auth with the same credential and token paths."
        )
    credentials = _authorize(config)
    _save_tokens(credentials, token_path)
    return credentials
