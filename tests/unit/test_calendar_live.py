"""Live integration checks using an in-memory Google API, with no real credentials."""

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from googleapiclient.errors import HttpError
from httplib2 import Response
from typer.testing import CliRunner

from study_planner.calendar import auth, google, live
from study_planner.cli import app
from study_planner.pipeline import plan_day
from study_planner.scenarios import Scenario

DAY = date(2030, 1, 10)
NOW = datetime(2030, 1, 9, 18, tzinfo=UTC)
SCHOOL = {
    "id": "school",
    "summary": "School",
    "accessRole": "owner",
    "timeZone": "America/Vancouver",
}
PRIMARY = {
    "id": "primary",
    "summary": "Personal",
    "accessRole": "owner",
    "primary": True,
    "selected": True,
}


def input_data(**changes):
    """Create valid evidence with weak mastery so the model recommends study."""
    return live.PlanningInput.model_validate(
        {
            "plan_id": "course",
            "exam_date": "2030-01-16",
            "concept_difficulties": ["hard", "medium", "medium"],
            "concept_masteries": ["low", "low", "low"],
            "stress": "medium",
            "study_window": {"start": "09:00", "end": "18:00"},
            **changes,
        }
    )


def stamp(hour):
    """Return an aware local timestamp on the test planning day."""
    return datetime.combine(
        DAY, datetime.min.time(), ZoneInfo("America/Vancouver")
    ).replace(hour=hour)


def event(identity="personal", start=10, end=11, **changes):
    """Create a normal Calendar event, optionally with application tags."""
    return {
        "id": identity,
        "summary": "Personal commitment",
        "etag": '"v1"',
        "start": {"dateTime": stamp(start).isoformat()},
        "end": {"dateTime": stamp(end).isoformat()},
        **changes,
    }


class FakeGoogle:
    """Implement the API request boundary and retain events between command runs."""

    def __init__(self):
        """Initialize isolated calendars, stored events, and failure switches."""
        self.calendars = [deepcopy(PRIMARY), deepcopy(SCHOOL)]
        self.store = {"school": {}, "primary": {}}
        self.calls = []
        self.fail_insert = False
        self.fail_delete = False
        self.fail_patch = False
        self.busy = []

    def calendarList(self):
        """Expose the calendar-list resource."""
        return self

    def events(self):
        """Expose the event resource."""
        return self

    def freebusy(self):
        """Expose the FreeBusy resource."""
        return self

    def list(self, **options):
        """Return matching calendar entries or filtered events as API requests."""
        if "calendarId" not in options:
            return Mock(execute=lambda: {"items": deepcopy(self.calendars)})
        records = list(self.store[options["calendarId"]].values())
        if options.get("privateExtendedProperty"):
            tags = dict(
                value.split("=", 1) for value in options["privateExtendedProperty"]
            )
            records = [
                item
                for item in records
                if all(live.private_tags(item).get(k) == v for k, v in tags.items())
            ]
        elif options.get("timeMin"):
            first = datetime.fromisoformat(options["timeMin"])
            last = datetime.fromisoformat(options["timeMax"])
            records = [
                item
                for item in records
                if (block := google.event_block(item, "America/Vancouver")).end > first
                and block.start < last
            ]
        return Mock(execute=lambda: {"items": deepcopy(records)})

    def query(self, body):
        """Return anonymous availability for the requested calendar IDs."""
        return Mock(
            execute=lambda: {
                "calendars": {
                    item["id"]: {"busy": deepcopy(self.busy)} for item in body["items"]
                }
            }
        )

    def insert(self, calendarId, body, sendUpdates):
        """Simulate an event insertion, including configurable provider failure."""

        def execute():
            """Execute the in-memory API request or its configured failure."""
            if self.fail_insert:
                raise HttpError(Response({"status": "503"}), b"{}")
            self.calls.append(("insert", body["id"]))
            value = {
                **deepcopy(body),
                "etag": '"v1"',
                "htmlLink": "https://calendar.google.com/test",
            }
            self.store[calendarId][body["id"]] = value
            return deepcopy(value)

        assert sendUpdates == "none"
        return Mock(execute=execute)

    def patch(self, calendarId, eventId, body, sendUpdates):
        """Simulate an existing event update without changing its identity."""

        def execute():
            """Execute the in-memory API request or its configured failure."""
            if self.fail_patch:
                raise HttpError(Response({"status": "412"}), b"{}")
            self.calls.append(("patch", eventId))
            self.store[calendarId][eventId].update(deepcopy(body))
            return deepcopy(self.store[calendarId][eventId])

        return Mock(execute=execute, headers={})

    def delete(self, calendarId, eventId, sendUpdates):
        """Simulate deletion while allowing failure before mutation."""

        def execute():
            """Execute the in-memory API request or its configured failure."""
            if self.fail_delete:
                raise HttpError(Response({"status": "503"}), b"{}")
            self.calls.append(("delete", eventId))
            del self.store[calendarId][eventId]
            return {}

        return Mock(execute=execute, headers={})


@pytest.fixture
def service():
    """Provide a fresh in-memory Google account."""
    return FakeGoogle()


def prepare(service, data=None, source_ids=()):
    """Prepare a future-day plan with a stable clock and no browser."""
    data = data or input_data()
    day, zone, window = live.resolve_window(data, str(DAY), now=NOW)
    return live.prepare_plan(service, data, day, zone, window, source_ids=source_ids)


def test_live_planning_uses_shared_pipeline_and_personal_blocks(service):
    """Busy personal events remain constraints; transparent events do not."""
    service.store["school"] = {
        "busy": event("busy", 9, 12),
        "free": event("free", 12, 18, transparency="transparent"),
    }
    plan = prepare(service)
    expected = plan_day(
        DAY,
        Scenario(
            6,
            plan.data.concept_difficulties,
            plan.data.concept_masteries,
            plan.data.stress,
        ),
        plan.window,
        plan.snapshot.busy,
    )
    assert plan.daily == expected
    assert plan.daily.available_study_hours == 6
    assert all(session.start >= stamp(12) for session in plan.daily.schedule.sessions)
    assert service.calls == []


def test_sync_rerun_reconciles_without_duplicates_and_preserves_personal_events(
    service,
):
    """Repeated runs replace only private-tagged blocks for this plan/day."""
    service.store["school"]["personal"] = event()
    first = prepare(service)
    result = live.sync_plan(service, first, now=NOW)
    assert result.created == len(first.daily.schedule.sessions) > 0
    original_ids = set(service.store["school"])
    second = prepare(service)
    result = live.sync_plan(service, second, now=NOW)
    assert result.unchanged == len(first.daily.schedule.sessions)
    assert result.created == result.updated == result.deleted == 0
    assert set(service.store["school"]) == original_ids
    assert service.store["school"]["personal"]["summary"] == "Personal commitment"
    assert len(result.links) == result.unchanged


def test_replan_updates_blocks_before_removing_obsolete(service):
    """Changed windows update existing sessions and remove leftover tagged blocks."""
    first = prepare(service)
    live.sync_plan(service, first, now=NOW)
    second = prepare(
        service, input_data(study_window={"start": "14:00", "end": "16:00"})
    )
    result = live.sync_plan(service, second, now=NOW)
    assert result.updated == 2
    assert result.deleted > 0
    operations = [
        action for action, _ in service.calls[len(first.daily.schedule.sessions) :]
    ]
    assert operations[:2] == ["patch", "patch"]
    assert all(action == "delete" for action in operations[2:])


def test_other_plans_are_busy_and_rest_only_removes_this_plan(service):
    """Rest cleans this plan's blocks while preserving other plans and personal data."""
    live.sync_plan(service, prepare(service), now=NOW)
    other = event(
        "other",
        17,
        18,
        extendedProperties={
            "private": {
                "application": live.APPLICATION,
                "plan_id": "other",
                "planning_date": str(DAY),
                "session": "0",
            }
        },
    )
    service.store["school"]["other"] = other
    service.store["school"]["personal"] = event()
    rest = prepare(service, input_data(concept_masteries=["high"] * 3))
    assert rest.daily.schedule.sessions == ()
    assert any(block.start == stamp(17) for block in rest.snapshot.busy)
    result = live.sync_plan(service, rest, now=NOW)
    assert result.deleted > 0
    assert set(service.store["school"]) == {"other", "personal"}


@pytest.mark.parametrize("kind", ["busy", "managed"])
def test_changed_snapshot_aborts_before_mutation(service, kind):
    """Calendar changes between preview and write force recomputation."""
    if kind == "managed":
        live.sync_plan(service, prepare(service), now=NOW)
    plan = prepare(service)
    if kind == "busy":
        service.store["school"]["new"] = event("new", 15, 16)
    else:
        next(iter(service.store["school"].values()))["etag"] = '"changed"'
    before = list(service.calls)
    with pytest.raises(ValueError, match="changed"):
        live.sync_plan(service, plan, now=NOW)
    assert service.calls == before


def test_started_or_recurring_blocks_cannot_be_synchronized(service):
    """Started days and user-modified recurring blocks require manual resolution."""
    live.sync_plan(service, prepare(service), now=NOW)
    plan = prepare(service)
    with pytest.raises(ValueError, match="already started"):
        live.sync_plan(service, plan, now=stamp(20))
    next(iter(service.store["school"].values()))["recurrence"] = ["RRULE:FREQ=DAILY"]
    with pytest.raises(ValueError, match="recurring"):
        live.sync_plan(service, prepare(service), now=NOW)


@pytest.mark.parametrize("failure", ["insert", "patch", "delete"])
def test_partial_failure_reports_counts_and_preserves_obsolete_until_upserts_succeed(
    service, failure
):
    """Failed upserts never delete old blocks, and failures are explicitly partial."""
    if failure != "insert":
        live.sync_plan(service, prepare(service), now=NOW)
    plan = prepare(service, input_data(study_window={"start": "14:00", "end": "16:00"}))
    setattr(service, f"fail_{failure}", True)
    original_ids = set(service.store["school"])
    with pytest.raises(live.CalendarSyncError, match="may be partial") as caught:
        live.sync_plan(service, plan, now=NOW)
    assert caught.value.result.deleted == 0
    assert set(service.store["school"]) == original_ids


def test_successful_insert_then_lost_response_is_reconciled(service):
    """Retry discovers a server-created event even when its response was lost."""
    original_insert = service.insert
    first = True

    def lost_response(**kwargs):
        """Simulate a committed insert whose response never reaches the caller."""
        request = original_insert(**kwargs)

        def execute():
            """Execute the in-memory API request or its configured failure."""
            nonlocal first
            response = request.execute()
            if first:
                first = False
                raise OSError("connection lost after commit")
            return response

        return Mock(execute=execute)

    service.insert = lost_response
    with pytest.raises(live.CalendarSyncError):
        live.sync_plan(service, prepare(service), now=NOW)
    result = live.sync_plan(service, prepare(service), now=NOW)
    assert result.unchanged == 1
    assert len(service.store["school"]) == len(prepare(service).daily.schedule.sessions)


def test_explicit_sources_replace_selection_but_keep_school(service):
    """The target is included even when hidden or explicitly omitted as a source."""
    service.calendars.append(
        {"id": "shared", "summary": "Shared", "accessRole": "freeBusyReader"}
    )
    service.store["shared"] = {}
    plan = prepare(service, source_ids=("shared",))
    assert [entry["id"] for entry in plan.sources] == ["shared", "school"]
    with pytest.raises(ValueError, match="Unknown busy"):
        prepare(service, source_ids=("missing",))


@pytest.mark.parametrize(
    "calendars,identity",
    [
        ([PRIMARY], None),
        ([SCHOOL, SCHOOL], None),
        ([{**SCHOOL, "accessRole": "writer"}], None),
    ],
)
def test_missing_ambiguous_or_unowned_school_fails(calendars, identity):
    """Name resolution never creates a calendar or chooses an arbitrary duplicate."""
    with pytest.raises(ValueError):
        google.resolve_school(calendars, identity)
    assert (
        google.resolve_school([SCHOOL, {**SCHOOL, "id": "second"}], "school") == SCHOOL
    )


def test_all_day_and_recurrence_api_options(service):
    """All-day end dates are exclusive; recurrence expansion and paging are requested."""
    block = google.event_block(
        {"start": {"date": "2030-01-10"}, "end": {"date": "2030-01-11"}},
        "America/Vancouver",
    )
    assert block.start == stamp(0)
    assert block.end == stamp(0) + timedelta(days=1)
    mock = Mock()
    mock.events.return_value.list.return_value.execute.side_effect = [
        {"items": [event()], "nextPageToken": "next"},
        {"items": [event("cancelled", status="cancelled"), event("instance")]},
    ]
    records = google.list_events(mock, "school", stamp(0), stamp(0) + timedelta(days=1))
    assert [item["id"] for item in records] == ["personal", "instance"]
    options = mock.events.return_value.list.call_args.kwargs
    assert options["singleEvents"] is True
    assert options["pageToken"] == "next"
    assert options["showDeleted"] is False


@pytest.mark.parametrize(
    "changes",
    [
        {"stress": "invalid"},
        {"concept_masteries": ["low"]},
        {"busy_blocks": []},
        {"exam_date": "not-a-date"},
        {"plan_id": ""},
    ],
)
def test_invalid_evidence(changes):
    """Malformed observations do not reach Google or the inference engine."""
    with pytest.raises(ValueError):
        input_data(**changes)


@pytest.mark.parametrize(
    "day,start,end",
    [
        ("2030-01-08", None, None),
        ("2030-01-16", None, None),
        (str(DAY), "12:00", None),
        (str(DAY), "18:00", "09:00"),
        (str(DAY), "25:00", "26:00"),
    ],
)
def test_invalid_window(day, start, end):
    """Invalid window."""
    with pytest.raises(ValueError):
        live.resolve_window(input_data(), day, start=start, end=end, now=NOW)


def test_timezone_overrides_and_remaining_window():
    """CLI hours/timezone override JSON, and elapsed time is rounded out."""
    day, zone, window = live.resolve_window(
        input_data(),
        str(DAY),
        "UTC",
        "13:00",
        "18:00",
        now=datetime(2030, 1, 10, 14, 20, 30, tzinfo=UTC),
    )
    assert day == DAY and zone == "UTC"
    assert window.start == datetime(2030, 1, 10, 14, 21, tzinfo=UTC)
    assert window.end.hour == 18
    with pytest.raises(ValueError, match="No future"):
        live.resolve_window(input_data(), str(DAY), now=stamp(19))


@pytest.mark.parametrize(
    "day,hour", [(date(2030, 3, 10), "02:30"), (date(2030, 11, 3), "01:30")]
)
def test_dst_ambiguous_and_nonexistent_hours(day, hour):
    """Dst ambiguous and nonexistent hours."""
    with pytest.raises(ValueError, match="ambiguous or nonexistent"):
        live.local_datetime(day, hour, ZoneInfo("America/New_York"))


@pytest.fixture
def cli_environment(monkeypatch, tmp_path, service):
    """Connect CLI commands to the in-memory API with noninteractive credentials."""
    load = Mock()
    monkeypatch.setattr(auth, "load_credentials", load)
    monkeypatch.setattr(google, "build_calendar_service", Mock(return_value=service))
    path = tmp_path / "study.json"
    path.write_text(input_data().model_dump_json())
    return service, path, load


def test_auth_is_self_contained(cli_environment, monkeypatch):
    """Auth is self contained."""
    service, _, load = cli_environment
    reader = Mock(side_effect=AssertionError("Must not read"))
    monkeypatch.setattr(google, "list_calendars", reader)
    result = CliRunner().invoke(app, ["calendar-auth"])
    assert result.exit_code == 0, result.output
    assert load.call_args.kwargs == {"interactive": True}
    reader.assert_not_called()
    assert not service.calls


def test_cli_preview_and_sync(cli_environment):
    """Cli preview and sync."""
    service, path, load = cli_environment
    for command in ("calendar-plan", "calendar-sync"):
        result = CliRunner().invoke(app, [command, str(path), "--date", str(DAY)])
        assert result.exit_code == 0, result.output
        assert "Availability sources" in result.output
        assert "Google Tasks are excluded" in result.output
        assert not load.call_args.kwargs.get("interactive", False)
        if command == "calendar-plan":
            assert "Preview only" in result.output
            assert not service.calls
        else:
            assert "Sync complete" in result.output
            assert service.calls


def test_cli_list_and_show_include_events_and_private_busy(cli_environment):
    """Cli list and show include events and private busy."""
    service, _, _ = cli_environment
    service.store["school"]["personal"] = event()
    service.calendars.append(
        {
            "id": "shared",
            "summary": "Shared",
            "selected": True,
            "accessRole": "freeBusyReader",
        }
    )
    service.busy = [{"start": stamp(12).isoformat(), "end": stamp(13).isoformat()}]
    result = CliRunner().invoke(app, ["calendar-list"])
    assert result.exit_code == 0 and "School" in result.output
    result = CliRunner().invoke(
        app,
        [
            "calendar-show",
            "--date",
            str(DAY),
            "--calendar-id",
            "school",
            "--calendar-id",
            "shared",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Personal" in result.output and "commitment" in result.output
    assert "private busy" in result.output


def test_cli_study_only_filters_by_tags(cli_environment):
    """Cli study only filters by tags."""
    service, _, _ = cli_environment
    live.sync_plan(service, prepare(service), now=NOW)
    service.store["school"]["personal"] = event()
    result = CliRunner().invoke(
        app, ["calendar-show", "--date", str(DAY), "--study-only"]
    )
    assert result.exit_code == 0, result.output
    assert "Study concept" in result.output
    assert "Personal commitment" not in result.output


def test_invalid_cli_input_does_not_load_credentials(cli_environment):
    """Invalid cli input does not load credentials."""
    _, path, load = cli_environment
    path.write_text('{"stress":"invalid"}')
    result = CliRunner().invoke(app, ["calendar-sync", str(path), "--date", str(DAY)])
    assert result.exit_code == 1
    load.assert_not_called()


def test_cli_http_failure_is_sanitized(cli_environment, monkeypatch):
    """Cli http failure is sanitized."""
    monkeypatch.setattr(
        google,
        "list_calendars",
        Mock(
            side_effect=HttpError(
                Response({"status": "403"}), b'{"error":{"message":"secret-response"}}'
            )
        ),
    )
    result = CliRunner().invoke(app, ["calendar-list"])
    assert result.exit_code == 1
    assert "403" in result.output and "calendar-auth" in result.output
    assert "secret-response" not in result.output


def test_ownership_query_does_not_expand_unbounded_recurrence():
    """Find managed recurrence masters without potentially infinite instance pages."""
    client = Mock()
    client.events.return_value.list.return_value.execute.return_value = {"items": []}
    google.list_events(
        client,
        "school",
        None,
        None,
        private_properties=["application=study-planner"],
        expand=False,
    )
    options = client.events.return_value.list.call_args.kwargs
    assert options["singleEvents"] is False
    assert "orderBy" not in options and "timeMin" not in options
    with pytest.raises(ValueError, match="bounded"):
        google.list_events(client, "school", None, None)


def test_unexpected_json_fields_never_echo_sensitive_contents(tmp_path):
    """A mistakenly supplied credential file must not be printed in validation errors."""
    path = tmp_path / "input.json"
    path.write_text('{"installed":{"client_secret":"do-not-print-this"}}')
    with pytest.raises(ValueError) as caught:
        live.load_input(path)
    assert "do-not-print-this" not in str(caught.value)


def test_event_mutations_use_etags_and_no_notifications():
    """Update and delete requests include the cached ETag and suppress notifications."""
    client = Mock()
    previous = {"id": "owned", "etag": '"version"'}
    client.events.return_value.patch.return_value.headers = {}
    client.events.return_value.delete.return_value.headers = {}
    google.patch_event(client, "school", previous, {"summary": "Study"})
    google.delete_event(client, "school", previous)
    for method in (client.events.return_value.patch, client.events.return_value.delete):
        assert method.call_args.kwargs["sendUpdates"] == "none"
        assert method.return_value.headers["If-Match"] == '"version"'


def test_tagged_duplicates_are_reconciled_and_bare_titles_are_preserved(service):
    """Only duplicate matching ownership tags can trigger cleanup, never a title."""
    live.sync_plan(service, prepare(service), now=NOW)
    original = deepcopy(next(iter(service.store["school"].values())))
    original["id"] = "duplicate"
    service.store["school"]["duplicate"] = original
    service.store["school"]["not-owned"] = event(
        "not-owned", 17, 18, summary="Study concept 1"
    )
    plan = prepare(service)
    result = live.sync_plan(service, plan, now=NOW)
    assert result.deleted >= 1
    assert "not-owned" in service.store["school"]
    owned = [item for item in service.store["school"].values() if live.is_managed(item)]
    assert len(owned) == len(plan.daily.schedule.sessions)


def test_source_change_aborts_before_writes(service):
    """A commitment added on a nontarget source invalidates the prepared plan."""
    plan = prepare(service)
    service.busy = [{"start": stamp(12).isoformat(), "end": stamp(13).isoformat()}]
    with pytest.raises(ValueError, match="changed"):
        live.sync_plan(service, plan, now=NOW)
    assert not service.calls
