"""Authentication, inspection, preview, and publication commands for Calendar."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import typer
from google.auth.exceptions import GoogleAuthError
from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError, UnknownApiNameOrVersion
from rich.console import Console
from rich.table import Table

from study_planner.calendar import auth, google, live
from study_planner.calendar.schedule import TimeBlock
from study_planner.display import show_daily_plan

CredentialsOption = Annotated[Path, typer.Option("--credentials")]
TokenOption = Annotated[Path, typer.Option("--token")]
DateOption = Annotated[
    str | None, typer.Option("--date", help="Local date, YYYY-MM-DD.")
]
TimezoneOption = Annotated[
    str | None, typer.Option("--timezone", help="IANA timezone override.")
]
TargetOption = Annotated[str | None, typer.Option("--target-calendar-id")]
SourcesOption = Annotated[list[str] | None, typer.Option("--busy-calendar-id")]
StartOption = Annotated[
    str | None, typer.Option("--start", help="Local study window start, HH:MM.")
]
EndOption = Annotated[
    str | None, typer.Option("--end", help="Local study window end, HH:MM.")
]
TASK_NOTICE = "Calendar events only: Google Tasks are excluded. Reserve commitments as Busy events."


@contextmanager
def calendar_errors() -> Generator[None]:
    """Translate provider failures without printing private HTTP responses or tokens."""
    try:
        yield
    except (
        auth.CalendarAuthError,
        google.CalendarReadError,
        live.CalendarSyncError,
    ) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    except HttpError as error:
        if error.resp.status == 403:
            message = "Calendar access denied (403): run calendar-auth to renew permissions; check Calendar API enablement and sharing."
        else:
            message = f"Calendar request failed (HTTP {error.resp.status}); retry after checking connectivity and permissions."
        typer.echo(message, err=True)
        raise typer.Exit(1) from None
    except (GoogleAuthError, UnknownApiNameOrVersion, OSError):
        typer.echo(
            "Calendar setup or network access failed; check file paths, installation, and connectivity.",
            err=True,
        )
        raise typer.Exit(1) from None
    except (ValueError, ZoneInfoNotFoundError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


def service_for(credentials: Path, token: Path) -> Resource:
    """Construct one noninteractive service for the current command."""
    return google.build_calendar_service(auth.load_credentials(credentials, token))


def calendar_auth(
    credentials: CredentialsOption = Path("credentials.json"),
    token: TokenOption = Path("token.json"),
) -> None:
    """Authorize and cache credentials only; never read or change a schedule."""
    with calendar_errors():
        authorized = auth.load_credentials(credentials, token, interactive=True)
        google.build_calendar_service(authorized)
        typer.echo(
            "Calendar authorization and client setup succeeded. No calendar data was read or changed."
        )


def calendar_list(
    credentials: CredentialsOption = Path("credentials.json"),
    token: TokenOption = Path("token.json"),
) -> None:
    """List calendar IDs, names, access roles, and selection state."""
    with calendar_errors():
        calendars = google.list_calendars(
            service_for(credentials, token), include_hidden=True
        )
        table = Table("Name", "Calendar ID", "Access", "Selected", "Primary")
        for entry in calendars:
            table.add_row(
                entry.get("summary", "(unnamed)"),
                entry["id"],
                entry.get("accessRole", "unknown"),
                str(bool(entry.get("selected"))),
                str(bool(entry.get("primary"))),
            )
        Console().print(table)


def show_window(day: str | None, timezone: str) -> tuple[date, datetime, datetime]:
    """Resolve a full local day, allowing historical inspection."""
    zone = ZoneInfo(timezone)
    selected = date.fromisoformat(day) if day else datetime.now(zone).date()
    if day and selected.isoformat() != day:
        raise ValueError("Date must use YYYY-MM-DD.")
    return (
        selected,
        datetime.combine(selected, time(), zone),
        datetime.combine(selected + timedelta(days=1), time(), zone),
    )


def calendar_show(
    date: DateOption = None,
    timezone: TimezoneOption = None,
    calendar_id: Annotated[list[str] | None, typer.Option("--calendar-id")] = None,
    study_only: Annotated[bool, typer.Option("--study-only")] = False,
    target_calendar_id: TargetOption = None,
    credentials: CredentialsOption = Path("credentials.json"),
    token: TokenOption = Path("token.json"),
) -> None:
    """Show events (or anonymous busy ranges) for one day without writing."""
    with calendar_errors():
        if study_only and calendar_id:
            raise ValueError(
                "Use --target-calendar-id with --study-only, not --calendar-id."
            )
        zone = timezone or "America/Vancouver"
        day, first, last = show_window(date, zone)
        service = service_for(credentials, token)
        calendars = google.list_calendars(service, include_hidden=True)
        if study_only:
            selected = [google.resolve_school(calendars, target_calendar_id)]
        elif calendar_id:
            selected = [entry for entry in calendars if entry["id"] in calendar_id]
            if set(calendar_id) != {entry["id"] for entry in selected}:
                raise ValueError("Unknown calendar ID; consult calendar-list.")
        else:
            selected = [
                entry
                for entry in calendars
                if entry.get("selected") or entry.get("primary")
            ]
        table = Table("Calendar", "Start", "End", "Event", "Time")
        for entry in selected:
            name = entry.get("summary", entry["id"])
            if entry.get("accessRole") == "freeBusyReader":
                for block in google.get_busy_times(
                    service, first, last, calendar_ids=[entry["id"]]
                ):
                    table.add_row(
                        name,
                        str(block.start.astimezone(ZoneInfo(zone))),
                        str(block.end.astimezone(ZoneInfo(zone))),
                        "(private busy interval)",
                        "Busy",
                    )
                continue
            for event in google.list_events(service, entry["id"], first, last):
                if study_only and not live.is_managed(event):
                    continue
                block = google.event_block(event, entry.get("timeZone", zone))
                table.add_row(
                    name,
                    str(block.start.astimezone(ZoneInfo(zone))),
                    str(block.end.astimezone(ZoneInfo(zone))),
                    block.title,
                    "Free" if event.get("transparency") == "transparent" else "Busy",
                )
        Console().print(table)
        typer.echo(f"{day.isoformat()} ({zone}). {TASK_NOTICE}")


def display_plan(plan: live.LivePlan) -> None:
    """Show sources, evidence, action comparisons, and the proposed local schedule."""
    local_sessions = tuple(
        TimeBlock(
            session.start.astimezone(ZoneInfo(plan.timezone)),
            session.end.astimezone(ZoneInfo(plan.timezone)),
            title=session.title,
            concept_index=session.concept_index,
        )
        for session in plan.daily.schedule.sessions
    )
    local_daily = replace(
        plan.daily, schedule=replace(plan.daily.schedule, sessions=local_sessions)
    )
    typer.echo(f"Target: {plan.target.get('summary', 'School')} [{plan.target['id']}]")
    typer.echo(
        "Availability sources: "
        + ", ".join(
            f"{entry.get('summary', entry['id'])} [{entry['id']}]"
            for entry in plan.sources
        )
    )
    typer.echo(
        f"Plan: {plan.data.plan_id}; date: {plan.day}; timezone: {plan.timezone}"
    )
    typer.echo(TASK_NOTICE)
    show_daily_plan(Console(), local_daily)


def run_live(
    input_path: Path,
    date: str | None,
    timezone: str | None,
    start: str | None,
    end: str | None,
    target: str | None,
    sources: list[str] | None,
    credentials: Path,
    token: Path,
    *,
    write: bool,
) -> None:
    """Validate before connecting, prepare one daily plan, and optionally synchronize."""
    with calendar_errors():
        data = live.load_input(input_path)
        day, zone, window = live.resolve_window(data, date, timezone, start, end)
        service = service_for(credentials, token)
        plan = live.prepare_plan(
            service, data, day, zone, window, target, tuple(sources or ())
        )
        display_plan(plan)
        if not write:
            typer.echo("Preview only: no calendars or events were changed.")
            return
        result = live.sync_plan(service, plan)
        typer.echo(
            f"Sync complete: created={result.created}, updated={result.updated}, unchanged={result.unchanged}, deleted={result.deleted}."
        )
        for link in result.links:
            typer.echo(link)


def calendar_plan(
    input_path: Path,
    date: DateOption = None,
    timezone: TimezoneOption = None,
    start: StartOption = None,
    end: EndOption = None,
    target_calendar_id: TargetOption = None,
    busy_calendar_id: SourcesOption = None,
    credentials: CredentialsOption = Path("credentials.json"),
    token: TokenOption = Path("token.json"),
) -> None:
    """Preview a daily plan from JSON evidence and live availability, without writes."""
    run_live(
        input_path,
        date,
        timezone,
        start,
        end,
        target_calendar_id,
        busy_calendar_id,
        credentials,
        token,
        write=False,
    )


def calendar_sync(
    input_path: Path,
    date: DateOption = None,
    timezone: TimezoneOption = None,
    start: StartOption = None,
    end: EndOption = None,
    target_calendar_id: TargetOption = None,
    busy_calendar_id: SourcesOption = None,
    credentials: CredentialsOption = Path("credentials.json"),
    token: TokenOption = Path("token.json"),
) -> None:
    """Read, plan, and synchronize only this plan's future study events on School."""
    run_live(
        input_path,
        date,
        timezone,
        start,
        end,
        target_calendar_id,
        busy_calendar_id,
        credentials,
        token,
        write=True,
    )


def register_commands(app: typer.Typer) -> None:
    """Register independent Calendar commands alongside the existing offline CLI."""
    for name, function in (
        ("calendar-auth", calendar_auth),
        ("calendar-list", calendar_list),
        ("calendar-show", calendar_show),
        ("calendar-plan", calendar_plan),
        ("calendar-sync", calendar_sync),
    ):
        app.command(name=name)(function)
