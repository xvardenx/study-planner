"""OAuth lifecycle checks with no browser or Google network access."""

import json
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import WSGITimeoutError
from oauthlib.oauth2 import AccessDeniedError
from typer.testing import CliRunner

from study_planner.calendar import auth, google
from study_planner.cli import app


@pytest.fixture
def paths(tmp_path):
    """Provide a desktop configuration and an initially absent token cache."""
    client = tmp_path / "credentials.json"
    client.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": "test-client",
                    "client_secret": "test-secret",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            }
        )
    )
    return client, tmp_path / "token.json"


def make_credentials(*, expired=False, scopes=auth.SCOPES, client_id="test-client"):
    """Build realistic test credentials without requesting tokens from Google."""
    expiry = datetime.now(UTC).replace(tzinfo=None) + timedelta(
        hours=-1 if expired else 1
    )
    return Credentials(
        token="test-access-token",
        refresh_token="test-refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret="test-secret",
        scopes=scopes,
        expiry=expiry,
    )


@pytest.fixture(autouse=True)
def forbid_external_access(monkeypatch):
    """Fail if a test accidentally starts OAuth or makes a refresh request."""
    monkeypatch.setattr(
        auth.InstalledAppFlow,
        "from_client_config",
        Mock(side_effect=AssertionError("Unexpected browser authorization")),
    )
    monkeypatch.setattr(
        auth, "Request", Mock(side_effect=AssertionError("Unexpected network access"))
    )


def install_flow(monkeypatch, credentials=None, error=None):
    """Replace browser authorization with a configurable fake flow."""
    flow = Mock()
    flow.run_local_server.return_value = credentials or make_credentials()
    flow.run_local_server.side_effect = error
    factory = Mock(return_value=flow)
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_config", factory)
    return factory, flow


def test_valid_cache_needs_no_client_file(paths):
    """Existing authorization works without the downloaded client configuration."""
    client, token = paths
    token.write_text(make_credentials().to_json())
    client.unlink()
    assert auth.load_credentials(client, token).token == "test-access-token"


def test_first_authorization_and_private_cache(monkeypatch, paths):
    """First sign-in requests PKCE/offline consent and writes reusable tokens."""
    client, token = paths
    factory, flow = install_flow(monkeypatch)
    credentials = auth.load_credentials(client, token, interactive=True)
    assert json.loads(token.read_text())["refresh_token"] == credentials.refresh_token
    assert factory.call_args.kwargs["autogenerate_code_verifier"] is True
    assert factory.call_args.args[1] == auth.SCOPES
    options = flow.run_local_server.call_args.kwargs
    assert options["host"] == "127.0.0.1"
    assert options["port"] == 0
    assert options["timeout_seconds"] == 180
    assert options["access_type"] == "offline"
    assert options["prompt"] == "consent"
    if os.name == "posix":
        assert token.stat().st_mode & 0o777 == 0o600
    assert auth.load_credentials(client, token).valid
    factory.assert_called_once()


def test_refresh_persists_new_tokens(monkeypatch, paths):
    """Expired authorization refreshes without starting browser authorization."""
    client, token = paths
    token.write_text(make_credentials(expired=True).to_json())
    request = Mock()
    monkeypatch.setattr(auth, "Request", Mock(return_value=request))

    def refresh(credentials, transport):
        assert transport is request
        credentials.token = "refreshed-access-token"
        credentials.expiry = make_credentials().expiry

    monkeypatch.setattr(Credentials, "refresh", refresh)
    assert auth.load_credentials(client, token).valid
    assert json.loads(token.read_text())["token"] == "refreshed-access-token"


@pytest.mark.parametrize(
    "kind", ["missing", "malformed", "scopes", "legacy-scopes", "client"]
)
def test_incompatible_cache_requires_explicit_authorization(monkeypatch, paths, kind):
    """Library callers never open a browser; explicit interactive callers recover."""
    client, token = paths
    if kind == "malformed":
        token.write_text("not-json")
    elif kind == "scopes":
        token.write_text(make_credentials(scopes=[auth.SCOPES[0]]).to_json())
    elif kind == "legacy-scopes":
        token.write_text(
            make_credentials(
                scopes=[
                    "https://www.googleapis.com/auth/calendar.freebusy",
                    "https://www.googleapis.com/auth/calendar.app.created",
                ]
            ).to_json()
        )
    elif kind == "client":
        token.write_text(make_credentials(client_id="other-client").to_json())
    with pytest.raises(auth.CalendarAuthError, match="calendar-auth"):
        auth.load_credentials(client, token)
    install_flow(monkeypatch)
    assert auth.load_credentials(client, token, interactive=True).valid


@pytest.mark.parametrize(
    "error",
    [
        TransportError("secret transport details"),
        RefreshError("secret response", {"error": "temporarily_unavailable"}),
    ],
)
def test_transient_refresh_failure_preserves_cache(monkeypatch, paths, error):
    """Network and server failures do not discard tokens or open a browser."""
    client, token = paths
    token.write_text(make_credentials(expired=True).to_json())
    original = token.read_bytes()
    monkeypatch.setattr(auth, "Request", Mock())
    monkeypatch.setattr(Credentials, "refresh", Mock(side_effect=error))
    with pytest.raises(auth.CalendarAuthError) as caught:
        auth.load_credentials(client, token, interactive=True)
    assert "secret" not in str(caught.value)
    assert token.read_bytes() == original


@pytest.mark.parametrize("interactive", [False, True])
def test_revoked_refresh_requires_new_authorization(monkeypatch, paths, interactive):
    """Invalid grants can recover only when the caller permits browser consent."""
    client, token = paths
    token.write_text(make_credentials(expired=True).to_json())
    monkeypatch.setattr(auth, "Request", Mock())
    monkeypatch.setattr(
        Credentials,
        "refresh",
        Mock(side_effect=RefreshError("secret response", {"error": "invalid_grant"})),
    )
    if interactive:
        install_flow(monkeypatch)
        assert auth.load_credentials(client, token, interactive=True).valid
    else:
        with pytest.raises(auth.CalendarAuthError, match="calendar-auth"):
            auth.load_credentials(client, token)


@pytest.mark.parametrize("contents", ["broken JSON", "{}", '{"web": {}}', "[]"])
def test_invalid_client_configuration(paths, contents):
    """Malformed and web client files produce safe, actionable diagnostics."""
    client, token = paths
    client.write_text(contents)
    with pytest.raises(auth.CalendarAuthError, match="Desktop app"):
        auth.load_credentials(client, token, interactive=True)


def test_missing_client_for_first_authorization(paths):
    """First authorization explains how to obtain the required client JSON."""
    client, token = paths
    client.unlink()
    with pytest.raises(auth.CalendarAuthError, match="missing"):
        auth.load_credentials(client, token, interactive=True)


@pytest.mark.parametrize(
    "error, message",
    [
        (WSGITimeoutError("secret"), "timed out"),
        (AccessDeniedError(description="secret"), "Authorization failed"),
        (OSError("secret"), "Authorization failed"),
    ],
)
def test_authorization_failure_preserves_cache(monkeypatch, paths, error, message):
    """Denied, timed-out, or unavailable browser flows leave previous tokens intact."""
    client, token = paths
    token.write_text("previous-cache")
    install_flow(monkeypatch, error=error)
    with pytest.raises(auth.CalendarAuthError, match=message) as caught:
        auth.load_credentials(client, token, interactive=True)
    assert "secret" not in str(caught.value)
    assert token.read_text() == "previous-cache"


def test_incomplete_consent_does_not_save_tokens(monkeypatch, paths):
    """Partial permissions do not replace a cache with unusable authorization."""
    client, token = paths
    install_flow(monkeypatch, make_credentials(scopes=[auth.SCOPES[0]]))
    with pytest.raises(auth.CalendarAuthError, match="required permissions"):
        auth.load_credentials(client, token, interactive=True)
    assert not token.exists()


def test_narrower_granted_scopes_are_rejected(monkeypatch, paths):
    """Requested permissions must not conceal a smaller set actually granted."""
    client, token = paths
    credentials = make_credentials()
    credentials._granted_scopes = [auth.SCOPES[0]]
    install_flow(monkeypatch, credentials)
    with pytest.raises(auth.CalendarAuthError, match="required permissions"):
        auth.load_credentials(client, token, interactive=True)
    assert not token.exists()


def test_missing_token_directory(monkeypatch, paths):
    """A nonexistent destination directory produces a storage diagnostic."""
    client, token = paths
    install_flow(monkeypatch)
    with pytest.raises(auth.CalendarAuthError, match="Cannot save tokens"):
        auth.load_credentials(
            client, token.parent / "absent" / "token.json", interactive=True
        )


def test_atomic_write_failure_preserves_cache(monkeypatch, paths):
    """A failed replacement keeps the old cache and removes temporary tokens."""
    client, token = paths
    token.write_text("previous-cache")
    install_flow(monkeypatch)
    monkeypatch.setattr(auth.os, "replace", Mock(side_effect=OSError("secret")))
    with pytest.raises(auth.CalendarAuthError, match="Cannot save tokens"):
        auth.load_credentials(client, token, interactive=True)
    assert token.read_text() == "previous-cache"
    assert set(token.parent.iterdir()) == {client, token}


def test_equal_paths_are_rejected(paths):
    """Tokens must never overwrite downloaded client configuration."""
    client, _ = paths
    with pytest.raises(auth.CalendarAuthError, match="paths must differ"):
        auth.load_credentials(client, client, interactive=True)


def test_service_construction(monkeypatch):
    """The service factory only configures Calendar v3 with supplied credentials."""
    build = Mock()
    monkeypatch.setattr(google, "build", build)
    credentials = make_credentials()
    assert google.build_calendar_service(credentials) is build.return_value
    build.assert_called_once_with(
        "calendar", "v3", credentials=credentials, cache_discovery=False
    )


def test_auth_cli_uses_explicit_paths(monkeypatch, paths):
    """CLI authorization passes its client to the availability reader."""
    client, token = paths
    install_flow(monkeypatch)
    build = Mock()
    monkeypatch.setattr(google, "build_calendar_service", build)
    read = Mock(return_value=())
    monkeypatch.setattr(google, "get_busy_times", read)
    result = CliRunner().invoke(
        app, ["calendar-auth", "--credentials", str(client), "--token", str(token)]
    )
    assert result.exit_code == 0, result.output
    assert "setup succeeded" in result.output
    assert "test-access-token" not in result.output
    build.assert_called_once()
    assert read.call_args.args == (build.return_value,)
    build.return_value.assert_not_called()


def test_auth_cli_default_paths(monkeypatch, paths):
    """Relative defaults work from a directory containing desktop credentials."""
    client, token = paths
    monkeypatch.chdir(client.parent)
    install_flow(monkeypatch)
    monkeypatch.setattr(google, "build_calendar_service", Mock())
    monkeypatch.setattr(google, "get_busy_times", Mock(return_value=()))
    result = CliRunner().invoke(app, ["calendar-auth"])
    assert result.exit_code == 0, result.output
    assert token.exists()


@pytest.mark.parametrize("stage", ["auth", "service"])
def test_auth_cli_sanitizes_failures(monkeypatch, stage):
    """Failures return nonzero without exposing provider responses or tracebacks."""
    monkeypatch.setattr(
        auth,
        "load_credentials",
        Mock(
            return_value=make_credentials(),
            side_effect=auth.CalendarAuthError("Run calendar-auth again.")
            if stage == "auth"
            else None,
        ),
    )
    monkeypatch.setattr(
        google, "build_calendar_service", Mock(side_effect=OSError("test-secret"))
    )
    result = CliRunner().invoke(app, ["calendar-auth"])
    assert result.exit_code == 1
    assert "test-secret" not in result.output
    assert "Traceback" not in result.output
