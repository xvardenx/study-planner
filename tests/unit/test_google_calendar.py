"""Availability reader and manual CLI checks without Google network access."""

from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock, call

import pytest
from googleapiclient.errors import HttpError
from httplib2 import Response
from typer.testing import CliRunner

from study_planner.calendar import auth, google
from study_planner.calendar.schedule import TimeBlock, get_free_blocks
from study_planner.cli import app


def at(hour: int) -> datetime:
    """Return a fixed UTC timestamp for availability assertions."""
    return datetime(2026, 11, 29, hour, tzinfo=UTC)


@pytest.fixture
def service():
    """Restrict mocked service methods to the Google discovery API spellings."""
    client = Mock(spec=["calendarList", "freebusy"])
    client.calendarList.return_value.list.return_value.execute.return_value = {
        "items": [{"id": "primary-id", "primary": True}]
    }
    client.freebusy.return_value.query.return_value.execute.return_value = {
        "calendars": {"primary-id": {"busy": []}}
    }
    return client


def test_paginated_selected_calendars_are_read_once(service):
    """Include primary and selected shared calendars, ignoring unchecked ones."""
    service.calendarList.return_value.list.return_value.execute.side_effect = [
        {
            "items": [
                {"id": "primary-id", "primary": True, "selected": False},
                {"id": "unchecked", "selected": False},
            ],
            "nextPageToken": "page-two",
        },
        {
            "items": [
                {"id": "shared", "selected": True},
                {"id": "primary-id", "selected": True},
            ]
        },
    ]
    service.freebusy.return_value.query.return_value.execute.return_value = {
        "calendars": {
            "primary-id": {
                "busy": [{"start": at(11).isoformat(), "end": at(12).isoformat()}]
            },
            "shared": {
                "busy": [{"start": at(9).isoformat(), "end": at(10).isoformat()}]
            },
        }
    }
    assert google.get_busy_times(service, at(8), at(18)) == (
        TimeBlock(at(9), at(10)),
        TimeBlock(at(11), at(12)),
    )
    assert service.calendarList.return_value.list.call_args_list == [
        call(pageToken=None, minAccessRole="freeBusyReader"),
        call(pageToken="page-two", minAccessRole="freeBusyReader"),
    ]
    body = service.freebusy.return_value.query.call_args.kwargs["body"]
    assert body == {
        "timeMin": at(8).isoformat(),
        "timeMax": at(18).isoformat(),
        "timeZone": "UTC",
        "items": [{"id": "primary-id"}, {"id": "shared"}],
    }


def test_no_selected_calendars_skips_availability_request(service):
    """An empty selection requires no FreeBusy query."""
    service.calendarList.return_value.list.return_value.execute.return_value = {
        "items": [{"id": "unchecked"}]
    }
    assert google.get_busy_times(service, at(9), at(18)) == ()
    service.freebusy.assert_not_called()


def test_empty_availability(service):
    """A successful result with no busy intervals is free time."""
    assert google.get_busy_times(service, at(9), at(18)) == ()


def test_timezone_conversion_clipping_and_overlaps(service):
    """Offset timestamps, all-day spans, overlaps, and boundaries stay correct."""
    service.freebusy.return_value.query.return_value.execute.return_value = {
        "calendars": {
            "primary-id": {
                "busy": [
                    {
                        "start": "2026-11-29T06:00:00-08:00",
                        "end": "2026-11-29T08:00:00-08:00",
                    },
                    {"start": "2026-11-29T15:00:00Z", "end": "2026-11-29T19:00:00Z"},
                    {"start": "2026-11-29T00:00:00Z", "end": "2026-11-30T00:00:00Z"},
                    {"start": at(8).isoformat(), "end": at(9).isoformat()},
                    {"start": at(18).isoformat(), "end": at(19).isoformat()},
                ]
            }
        }
    }
    offset = timezone(timedelta(hours=-8))
    result = google.get_busy_times(
        service, at(9).astimezone(offset), at(18).astimezone(offset)
    )
    assert result == (
        TimeBlock(at(9), at(18)),
        TimeBlock(at(14), at(16)),
        TimeBlock(at(15), at(18)),
    )
    assert all(
        block.start.tzinfo is UTC and block.end.tzinfo is UTC for block in result
    )
    assert get_free_blocks(result, at(9), at(18)) == []


@pytest.mark.parametrize(
    "start,end",
    [
        (at(9).replace(tzinfo=None), at(18)),
        (at(9), at(18).replace(tzinfo=None)),
        (at(9), at(9)),
        (at(18), at(9)),
    ],
)
def test_invalid_windows_make_no_requests(service, start, end):
    """Reject naive timestamps and nonpositive windows before contacting Google."""
    with pytest.raises(ValueError):
        google.get_busy_times(service, start, end)
    service.calendarList.assert_not_called()
    service.freebusy.assert_not_called()


def test_more_than_fifty_calendars_are_batched(service):
    """All selected calendars are queried within Google's expansion limit."""
    ids = [f"calendar-{index}" for index in range(51)]
    service.calendarList.return_value.list.return_value.execute.return_value = {
        "items": [{"id": name, "selected": True} for name in ids]
    }
    service.freebusy.return_value.query.return_value.execute.side_effect = [
        {"calendars": {name: {"busy": []} for name in ids[:50]}},
        {
            "calendars": {
                ids[50]: {
                    "busy": [{"start": at(9).isoformat(), "end": at(10).isoformat()}]
                }
            }
        },
    ]
    assert google.get_busy_times(service, at(9), at(18)) == (TimeBlock(at(9), at(10)),)
    calls = service.freebusy.return_value.query.call_args_list
    assert [len(item.kwargs["body"]["items"]) for item in calls] == [50, 1]


@pytest.mark.parametrize(
    "calendar",
    [
        None,
        {"errors": [{"reason": "notFound"}]},
        {"busy": [], "errors": [{"reason": "internalError"}]},
    ],
)
def test_missing_or_failed_calendar_is_not_free_time(service, calendar):
    """HTTP 200 with unavailable calendar data must fail the complete read."""
    service.freebusy.return_value.query.return_value.execute.return_value = {
        "calendars": {} if calendar is None else {"primary-id": calendar}
    }
    with pytest.raises(google.CalendarReadError, match="every selected calendar"):
        google.get_busy_times(service, at(9), at(18))


@pytest.mark.parametrize(
    "slot",
    [
        {},
        {"start": "not-a-date", "end": at(10).isoformat()},
        {"start": "2026-11-29T09:00:00", "end": at(10).isoformat()},
        {"start": at(11).isoformat(), "end": at(10).isoformat()},
        {"start": at(10).isoformat(), "end": at(10).isoformat()},
    ],
)
def test_invalid_busy_intervals_are_not_ignored(service, slot):
    """Invalid responses cannot lead to an apparently free schedule."""
    service.freebusy.return_value.query.return_value.execute.return_value = {
        "calendars": {"primary-id": {"busy": [slot]}}
    }
    with pytest.raises(google.CalendarReadError, match="invalid busy interval"):
        google.get_busy_times(service, at(9), at(18))


@pytest.mark.parametrize("stage", ["list", "freebusy"])
def test_http_errors_propagate(service, stage):
    """Request errors remain visible instead of yielding empty availability."""
    error = HttpError(
        Response({"status": "403"}), b'{"error":{"message":"insufficient permissions"}}'
    )
    resource = service.calendarList() if stage == "list" else service.freebusy()
    request = resource.list() if stage == "list" else resource.query()
    request.execute.side_effect = error
    with pytest.raises(HttpError) as caught:
        google.get_busy_times(service, at(9), at(18))
    assert caught.value is error


@pytest.fixture
def cli_reader(monkeypatch):
    """Mock authorization and API access for manual-command behavior tests."""
    authorize = Mock()
    monkeypatch.setattr(auth, "load_credentials", authorize)
    monkeypatch.setattr(google, "build_calendar_service", Mock())
    reader = Mock(return_value=(TimeBlock(at(9), at(10)),))
    monkeypatch.setattr(google, "get_busy_times", reader)
    return reader, authorize


def test_cli_displays_busy_times_for_explicit_window(cli_reader):
    """Manual verification accepts an aware window and prints actual intervals."""
    reader, _ = cli_reader
    result = CliRunner().invoke(
        app,
        ["calendar-auth", "--start", at(9).isoformat(), "--end", at(18).isoformat()],
    )
    assert result.exit_code == 0, result.output
    assert reader.call_args.kwargs == {"window_start": at(9), "window_end": at(18)}
    assert "Start: 2026-11-29 09:00:00+00:00" in result.output
    assert "availability was read" in result.output
    assert "No calendars or events were changed" in result.output


def test_cli_default_window_is_today_in_vancouver(cli_reader):
    """The default reads a single current day rather than a hardcoded century."""
    reader, _ = cli_reader
    result = CliRunner().invoke(app, ["calendar-auth"])
    assert result.exit_code == 0, result.output
    start = reader.call_args.kwargs["window_start"]
    end = reader.call_args.kwargs["window_end"]
    assert start.hour == 9 and end.hour == 18
    assert start.date() == end.date() == datetime.now(start.tzinfo).date()
    assert start.tzinfo.key == "America/Vancouver"


@pytest.mark.parametrize("status", [403, 500])
def test_cli_http_errors_are_actionable_and_sanitized(cli_reader, status):
    """Display permission recovery without leaking Google's raw response."""
    reader, _ = cli_reader
    reader.side_effect = HttpError(
        Response({"status": str(status)}), b'{"error":{"message":"private details"}}'
    )
    result = CliRunner().invoke(app, ["calendar-auth"])
    assert result.exit_code == 1
    assert str(status) in result.output
    assert "private details" not in result.output
    if status == 403:
        assert "calendar.calendarlist.readonly" in result.output
        assert "calendar.events.freebusy" in result.output


def test_cli_reports_partial_read_failure(cli_reader):
    """Incomplete reads must not produce success output or partial busy blocks."""
    reader, _ = cli_reader
    reader.side_effect = google.CalendarReadError("Cannot read availability.")
    result = CliRunner().invoke(app, ["calendar-auth"])
    assert result.exit_code == 1
    assert "Cannot read availability" in result.output
    assert "succeeded" not in result.output


@pytest.mark.parametrize(
    "options",
    [
        ["--start", at(9).isoformat()],
        ["--start", "2026-11-29T09:00:00", "--end", at(18).isoformat()],
        ["--start", at(18).isoformat(), "--end", at(9).isoformat()],
    ],
)
def test_cli_invalid_windows_fail_before_authorization(cli_reader, options):
    """Invalid manual arguments do not open a browser or read calendars."""
    reader, authorize = cli_reader
    result = CliRunner().invoke(app, ["calendar-auth", *options])
    assert result.exit_code != 0
    authorize.assert_not_called()
    reader.assert_not_called()
