"""Google Calendar client construction, interval reads, and event API operations."""

from collections.abc import Sequence
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build

from study_planner.calendar.schedule import TimeBlock


class CalendarReadError(Exception):
    """Availability could not be read completely; missing data is not free time."""


def _ensure_tz_aware(dt: datetime) -> datetime:
    """Guarantee timezone-awareness."""
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError("datetime must be timezone-aware")
    return dt


def build_calendar_service(credentials: Credentials) -> Resource:
    """Build a Calendar v3 service without authorizing or executing API requests.

    Callers load credentials once and inject this service into future availability
    and event functions. Google's authorized transport refreshes access tokens as
    needed; this factory does not manage the on-disk token cache.
    """
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def list_calendars(service: Resource, *, include_hidden: bool = False) -> list[dict]:
    """Read every calendar list page, optionally including unchecked hidden entries."""
    entries = []
    token = None
    while True:
        options: dict = {"pageToken": token, "minAccessRole": "freeBusyReader"}
        if include_hidden:
            options["showHidden"] = True
        response = service.calendarList().list(**options).execute()  # type: ignore[attr-defined]
        entries.extend(response.get("items", []))
        token = response.get("nextPageToken")
        if not token:
            return entries


def resolve_school(calendars: Sequence[dict], calendar_id: str | None = None) -> dict:
    """Resolve exactly one owned target; names never silently select a duplicate."""
    matches = [
        entry
        for entry in calendars
        if (
            entry["id"] == calendar_id
            if calendar_id
            else entry.get("summary") == "School"
        )
    ]
    if len(matches) != 1:
        raise ValueError(
            "School is missing or ambiguous; use calendar-list and --target-calendar-id."
        )
    target = matches[0]
    if target.get("accessRole") != "owner":
        raise ValueError("The target calendar must be owned by your Google account.")
    return target


def list_events(
    service: Resource,
    calendar_id: str,
    start: datetime | None,
    end: datetime | None,
    *,
    private_properties: Sequence[str] = (),
    expand: bool = True,
) -> list[dict]:
    """List noncancelled events; expand bounded reads, not ownership searches.

    Unbounded tagged-event searches use expand=False so a user-converted recurring
    series can be detected without enumerating its unlimited future instances.
    """
    if (start is None) != (end is None):
        raise ValueError("Provide both event query endpoints or neither.")
    if expand and start is None:
        raise ValueError("Expanded event queries require a bounded window.")
    options: dict = {
        "calendarId": calendar_id,
        "singleEvents": expand,
        "showDeleted": False,
    }
    if expand:
        options["orderBy"] = "startTime"
    if start is not None and end is not None:
        if _ensure_tz_aware(start).astimezone(UTC) >= _ensure_tz_aware(end).astimezone(
            UTC
        ):
            raise ValueError("Event query start must precede end.")
        options.update(
            timeMin=_ensure_tz_aware(start).isoformat(),
            timeMax=_ensure_tz_aware(end).isoformat(),
        )
    if private_properties:
        options["privateExtendedProperty"] = list(private_properties)
    result = []
    token = None
    while True:
        response = service.events().list(**options, pageToken=token).execute()  # type: ignore[attr-defined]
        result.extend(
            event
            for event in response.get("items", [])
            if event.get("status") != "cancelled"
        )
        token = response.get("nextPageToken")
        if not token:
            return result


def event_block(event: dict, timezone: str) -> TimeBlock:
    """Normalize timed or all-day event endpoints to UTC, using exclusive ends."""
    zone = ZoneInfo(timezone)
    try:
        endpoints = []
        for key in ("start", "end"):
            value = event[key]
            if "dateTime" in value:
                stamp = _ensure_tz_aware(datetime.fromisoformat(value["dateTime"]))
            else:
                stamp = datetime.combine(
                    datetime.fromisoformat(value["date"]).date(), time(), zone
                )
            endpoints.append(stamp.astimezone(UTC))
        return TimeBlock(*endpoints, title=event.get("summary", "(private event)"))
    except (KeyError, TypeError, ValueError) as error:
        raise CalendarReadError("Google returned an invalid event interval.") from error


def insert_event(service: Resource, calendar_id: str, payload: dict) -> dict:
    """Insert one study event without invitations or automatic request retries."""
    return (
        service.events()  # type: ignore[attr-defined]
        .insert(calendarId=calendar_id, body=payload, sendUpdates="none")
        .execute()
    )


def patch_event(
    service: Resource, calendar_id: str, previous: dict, payload: dict
) -> dict:
    """Update an owned block conditionally when Google supplies an ETag."""
    request = service.events().patch(  # type: ignore[attr-defined]
        calendarId=calendar_id, eventId=previous["id"], body=payload, sendUpdates="none"
    )
    if previous.get("etag"):
        request.headers["If-Match"] = previous["etag"]
    return request.execute()


def delete_event(service: Resource, calendar_id: str, previous: dict) -> None:
    """Remove an obsolete owned block, honoring the previously read ETag."""
    request = service.events().delete(  # type: ignore[attr-defined]
        calendarId=calendar_id, eventId=previous["id"], sendUpdates="none"
    )
    if previous.get("etag"):
        request.headers["If-Match"] = previous["etag"]
    request.execute()


def get_busy_times(
    service: Resource,
    window_start: datetime,
    window_end: datetime,
    *,
    calendar_ids: Sequence[str] | None = None,
) -> Sequence[TimeBlock]:
    """Return sorted UTC busy blocks from primary and selected calendars.

    The window must have aware endpoints and positive duration. Calendar list
    pages are exhausted and availability requests are limited to 50 calendars
    each. Results are clipped to the requested window; overlapping blocks are
    retained for the scheduler to merge. No event titles or details are read.

    HTTP failures propagate to the caller. Missing calendar results, per-calendar
    errors, and malformed intervals raise CalendarReadError rather than silently
    treating unavailable information as free time.
    """

    window_start = _ensure_tz_aware(window_start).astimezone(UTC)
    window_end = _ensure_tz_aware(window_end).astimezone(UTC)
    if window_start >= window_end:
        raise ValueError("window start must precede end")

    if calendar_ids is None:
        calendar_ids = [
            entry["id"]
            for entry in list_calendars(service)
            if entry.get("selected") or entry.get("primary")
        ]
    calendar_ids = list(dict.fromkeys(calendar_ids))

    if not calendar_ids:
        return ()

    raw_blocks: list[TimeBlock] = []
    for offset in range(0, len(calendar_ids), 50):
        batch = calendar_ids[offset : offset + 50]
        body = {
            "timeMin": window_start.isoformat(),
            "timeMax": window_end.isoformat(),
            "timeZone": "UTC",
            "items": [{"id": cal_id} for cal_id in batch],
        }
        fb_response = service.freebusy().query(body=body).execute()  # type: ignore[attr-defined]
        calendars_data = fb_response.get("calendars", {})

        for cal_id in batch:
            calendar = calendars_data.get(cal_id)
            if calendar is None or calendar.get("errors"):
                raise CalendarReadError(
                    "Cannot read availability for every selected calendar; "
                    "check calendar sharing permissions and retry."
                )
            for slot in calendar.get("busy", []):
                try:
                    start_dt = _ensure_tz_aware(
                        datetime.fromisoformat(slot["start"])
                    ).astimezone(UTC)
                    end_dt = _ensure_tz_aware(
                        datetime.fromisoformat(slot["end"])
                    ).astimezone(UTC)
                    if start_dt >= end_dt:
                        raise ValueError("busy start must precede end")
                except (KeyError, TypeError, ValueError) as error:
                    raise CalendarReadError(
                        "Google returned an invalid busy interval; retry the read."
                    ) from error

                clamped_start = max(start_dt, window_start)
                clamped_end = min(end_dt, window_end)
                if clamped_start < clamped_end:
                    raw_blocks.append(TimeBlock(start=clamped_start, end=clamped_end))

    return tuple(sorted(raw_blocks))
