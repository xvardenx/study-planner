"""Daily live planning and scoped synchronization of planner-owned events."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from google.auth.exceptions import GoogleAuthError
from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from study_planner.calendar import google
from study_planner.calendar.schedule import TimeBlock, days_until_exam
from study_planner.pipeline import DailyPlan, plan_day
from study_planner.scenarios import Scenario

Difficulty = Literal["easy", "medium", "hard"]
Mastery = Literal["low", "medium", "high"]
APPLICATION = "study-planner"


class StudyWindow(BaseModel):
    """Same-day local study hours in strict HH:MM notation."""

    model_config = ConfigDict(extra="forbid")
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    end: str = Field(pattern=r"^\d{2}:\d{2}$")


class PlanningInput(BaseModel):
    """Current observations for three concepts, with no supplied busy blocks."""

    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    exam_date: date
    concept_difficulties: tuple[Difficulty, Difficulty, Difficulty]
    concept_masteries: tuple[Mastery, Mastery, Mastery]
    stress: Mastery
    timezone: str = "America/Vancouver"
    study_window: StudyWindow

    @field_validator("exam_date", mode="before")
    @classmethod
    def validate_exam_date(cls, value: object) -> date:
        """Accept calendar dates rather than timestamps or numeric coercions."""
        if type(value) is date:
            return value
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
        ):
            raise ValueError("exam_date must use YYYY-MM-DD.")
        return date.fromisoformat(value)


def load_input(path: Path) -> PlanningInput:
    """Validate a JSON evidence file before constructing any Google client."""
    try:
        return PlanningInput.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as error:
        details = "; ".join(
            f"{'.'.join(map(str, item['loc'])) or 'JSON'}: {item['msg']}"
            for item in error.errors(include_input=False)
        )
        raise ValueError(f"Invalid planning input: {details}") from None


def local_datetime(day: date, hour: str, zone: ZoneInfo) -> datetime:
    """Reject invalid, ambiguous, or nonexistent local wall times."""
    if not re.fullmatch(r"\d{2}:\d{2}", hour):
        raise ValueError("Study hours must use HH:MM.")
    naive = datetime.combine(day, time.fromisoformat(hour))
    candidates = [naive.replace(tzinfo=zone, fold=fold) for fold in (0, 1)]
    valid = [
        candidate
        for candidate in candidates
        if candidate.astimezone(UTC).astimezone(zone).replace(tzinfo=None) == naive
    ]
    if not valid or len({value.utcoffset() for value in valid}) != 1:
        raise ValueError(
            "Study hours are ambiguous or nonexistent during a timezone transition."
        )
    return valid[0]


def resolve_window(
    data: PlanningInput,
    planning_date: str | None = None,
    timezone: str | None = None,
    start: str | None = None,
    end: str | None = None,
    *,
    now: datetime | None = None,
) -> tuple[date, str, TimeBlock]:
    """Apply CLI overrides, validate the day, and retain only future study time."""
    zone_name = timezone or data.timezone
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Unknown IANA timezone.") from error
    now = now or datetime.now(UTC)
    day = (
        date.fromisoformat(planning_date)
        if planning_date
        else now.astimezone(zone).date()
    )
    if planning_date and day.isoformat() != planning_date:
        raise ValueError("Date must use YYYY-MM-DD.")
    if day < now.astimezone(zone).date():
        raise ValueError("Live planning requires today or a future date.")
    days_until_exam(data.exam_date, day)
    if (start is None) != (end is None):
        raise ValueError("Provide both --start and --end, or neither.")
    first = local_datetime(day, start or data.study_window.start, zone).astimezone(UTC)
    last = local_datetime(day, end or data.study_window.end, zone).astimezone(UTC)
    if first >= last:
        raise ValueError("Study window start must precede end on the same day.")
    if first < now:
        first = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if first >= last:
        raise ValueError("No future study time remains in this window.")
    return day, zone_name, TimeBlock(first, last)


def private_tags(event: dict) -> dict:
    """Return application metadata without relying on editable event titles."""
    return event.get("extendedProperties", {}).get("private", {})


def is_managed(
    event: dict, plan_id: str | None = None, day: date | None = None
) -> bool:
    """Identify only this application's events and optionally one plan/day."""
    tags = private_tags(event)
    return (
        tags.get("application") == APPLICATION
        and (plan_id is None or tags.get("plan_id") == plan_id)
        and (day is None or tags.get("planning_date") == day.isoformat())
    )


@dataclass(frozen=True)
class Snapshot:
    """Availability plus original managed events for conflict detection."""

    busy: tuple[TimeBlock, ...]
    managed: tuple[dict, ...]


def read_snapshot(
    service: Resource,
    data: PlanningInput,
    day: date,
    zone: str,
    window: TimeBlock,
    target: dict,
    sources: tuple[dict, ...],
) -> Snapshot:
    """Read target events separately so replaceable blocks never hide personal time."""
    target_events = google.list_events(service, target["id"], window.start, window.end)
    managed = tuple(
        google.list_events(
            service,
            target["id"],
            None,
            None,
            private_properties=[
                f"application={APPLICATION}",
                f"plan_id={data.plan_id}",
                f"planning_date={day.isoformat()}",
            ],
            expand=False,
        )
    )
    # Recheck tags locally even when the API was asked to filter them.
    managed = tuple(event for event in managed if is_managed(event, data.plan_id, day))
    replaceable = {event["id"] for event in managed}
    others = [entry["id"] for entry in sources if entry["id"] != target["id"]]
    busy = list(
        google.get_busy_times(service, window.start, window.end, calendar_ids=others)
    )
    for event in target_events:
        if event["id"] in replaceable or event.get("transparency") == "transparent":
            continue
        if any(
            person.get("self") and person.get("responseStatus") == "declined"
            for person in event.get("attendees", [])
        ):
            continue
        block = google.event_block(event, target.get("timeZone", zone))
        first, last = max(block.start, window.start), min(block.end, window.end)
        if first < last:
            busy.append(TimeBlock(first, last))
    return Snapshot(tuple(sorted(busy)), managed)


@dataclass(frozen=True)
class LivePlan:
    """A computed plan and the precise Google snapshot on which it depends."""

    data: PlanningInput
    day: date
    timezone: str
    window: TimeBlock
    target: dict
    sources: tuple[dict, ...]
    snapshot: Snapshot
    daily: DailyPlan


def prepare_plan(
    service: Resource,
    data: PlanningInput,
    day: date,
    zone: str,
    window: TimeBlock,
    target_id: str | None = None,
    source_ids: tuple[str, ...] = (),
) -> LivePlan:
    """Resolve calendars and execute the same daily decision pipeline as replay."""
    calendars = google.list_calendars(service, include_hidden=True)
    target = google.resolve_school(calendars, target_id)
    if source_ids:
        by_id = {entry["id"]: entry for entry in calendars}
        if set(source_ids) - by_id.keys():
            raise ValueError("Unknown busy calendar ID; consult calendar-list.")
        selected = [by_id[key] for key in dict.fromkeys(source_ids)]
    else:
        selected = [
            entry
            for entry in calendars
            if entry.get("primary") or entry.get("selected")
        ]
    sources = tuple({entry["id"]: entry for entry in [*selected, target]}.values())
    snapshot = read_snapshot(service, data, day, zone, window, target, sources)
    evidence = Scenario(
        days_until_exam(data.exam_date, day),
        data.concept_difficulties,
        data.concept_masteries,
        data.stress,
    )
    daily = plan_day(day, evidence, window, snapshot.busy)
    return LivePlan(data, day, zone, window, target, sources, snapshot, daily)


@dataclass
class SyncResult:
    """Successful mutations and event links, including counts for partial failures."""

    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    links: tuple[str, ...] = ()


class CalendarSyncError(Exception):
    """A possibly partial synchronization failed; successful changes are reported."""

    def __init__(self, result: SyncResult):
        """Retain successful counts while exposing a sanitized recovery message."""
        self.result = result
        super().__init__(
            f"Calendar sync failed and may be partial: created={result.created}, "
            f"updated={result.updated}, unchanged={result.unchanged}, deleted={result.deleted}. "
            "Inspect calendar-show, then retry; obsolete blocks are removed only after all desired writes."
        )


def event_payload(plan: LivePlan, session: TimeBlock, identity: str) -> dict:
    """Serialize one ordinary Busy event with private ownership and session tags."""
    concept = session.concept_index
    if concept is None:
        raise ValueError("Published study sessions must have an assigned concept.")
    zone = ZoneInfo(plan.timezone)
    return {
        "summary": session.title or f"Study concept {concept + 1}",
        "description": f"Study Planner: {plan.daily.decision.recommended.action.value}; plan {plan.data.plan_id}.",
        "start": {
            "dateTime": session.start.astimezone(zone).isoformat(),
            "timeZone": plan.timezone,
        },
        "end": {
            "dateTime": session.end.astimezone(zone).isoformat(),
            "timeZone": plan.timezone,
        },
        "transparency": "opaque",
        "extendedProperties": {
            "private": {
                "application": APPLICATION,
                "plan_id": plan.data.plan_id,
                "planning_date": plan.day.isoformat(),
                "session": identity,
            }
        },
    }


def sync_plan(
    service: Resource, plan: LivePlan, *, now: datetime | None = None
) -> SyncResult:
    """Recheck availability, upsert desired blocks, then delete obsolete owned blocks.

    Requests are not retried automatically: if a response is lost, a later run
    reconciles private session tags. This is not a transaction and concurrent
    invocations are unsupported. ETags guard edits/deletions of existing events.
    """
    now = now or datetime.now(UTC)
    for event in plan.snapshot.managed:
        if event.get("recurrence") or event.get("recurringEventId"):
            raise ValueError(
                "A managed block became recurring; resolve it manually before syncing."
            )
        if google.event_block(event, plan.timezone).start <= now:
            raise ValueError(
                "A planner block has already started; this plan/day cannot be synchronized again."
            )
    if any(session.start <= now for session in plan.daily.schedule.sessions):
        raise ValueError(
            "The proposed plan has started; preview a fresh plan before syncing."
        )
    current = read_snapshot(
        service,
        plan.data,
        plan.day,
        plan.timezone,
        plan.window,
        plan.target,
        plan.sources,
    )
    original = sorted(
        json.dumps(event, sort_keys=True) for event in plan.snapshot.managed
    )
    refreshed = sorted(json.dumps(event, sort_keys=True) for event in current.managed)
    if current.busy != plan.snapshot.busy or original != refreshed:
        raise ValueError(
            "Calendar commitments changed; run the command again to recompute."
        )
    result = SyncResult()
    existing = {}
    obsolete = []
    for event in current.managed:
        key = private_tags(event).get("session")
        if key in existing or not key:
            obsolete.append(event)
        else:
            existing[key] = event
    try:
        for index, session in enumerate(plan.daily.schedule.sessions):
            identity = str(index)
            payload = event_payload(plan, session, identity)
            previous = existing.pop(identity, None)
            if previous is None:
                # Google accepts hexadecimal UUIDs as event IDs. No automatic insert retries.
                response = google.insert_event(
                    service, plan.target["id"], {"id": uuid4().hex, **payload}
                )
                result.created += 1
            else:
                same = all(
                    previous.get(key) == payload[key]
                    for key in (
                        "summary",
                        "description",
                        "transparency",
                        "extendedProperties",
                    )
                )
                same = same and google.event_block(
                    previous, plan.timezone
                ) == google.event_block(payload, plan.timezone)
                if same:
                    response = previous
                    result.unchanged += 1
                else:
                    response = google.patch_event(
                        service, plan.target["id"], previous, payload
                    )
                    result.updated += 1
            if response.get("htmlLink"):
                result.links += (response["htmlLink"],)
        for event in [*obsolete, *existing.values()]:
            google.delete_event(service, plan.target["id"], event)
            result.deleted += 1
    except (HttpError, GoogleAuthError, OSError) as error:
        raise CalendarSyncError(result) from error
    return result
