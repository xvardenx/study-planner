"""Construction of Google Calendar clients for future Calendar operations."""

from collections.abc import Sequence
from datetime import UTC, datetime

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build

from study_planner.calendar.schedule import TimeBlock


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


def get_busy_times(
    service: Resource,
    window_start: datetime,
    window_end: datetime,
) -> Sequence[TimeBlock]:
    """Read busy intervals accross all users calendars as sorted timeblocks."""

    window_start = _ensure_tz_aware(window_start)
    window_end = _ensure_tz_aware(window_end)

    calendar_ids: list[str] = []
    page_token: str | None = None

    while True:
        cal_list = (
            service.calendarList()  # type: ignore
            .list(pageToken=page_token, minAccessRole="freeBusyReader")
            .execute()
        )
        for entry in cal_list.get("items", []):
            cal_id = entry["id"]
            if entry.get("selected", False) or entry.get("primary", False):
                calendar_ids.append(cal_id)

        page_token = cal_list.get("nextPageToken")
        if not page_token:
            break

    if not calendar_ids:
        return ()

    body = {
        "timeMin": window_start.astimezone(UTC).isoformat(),
        "timeMax": window_end.astimezone(UTC).isoformat(),
        "timeZone": "UTC",
        "items": [{"id": cal_id} for cal_id in calendar_ids],
    }
    fb_response = service.free_busy().query(body=body).execute()  # type: ignore

    raw_blocks: list[TimeBlock] = []
    calendars_data = fb_response.get("calendars", {})

    for cal_id in calendar_ids:
        busy_slots = calendars_data.get(cal_id, {}).get("busy", [])
        for slot in busy_slots:
            start_dt = datetime.fromisoformat(slot["start"])
            end_dt = datetime.fromisoformat(slot["end"])

            # Clamp to the requested window case the event spands boundaries
            clamped_start = max(start_dt, window_start)
            clamped_end = min(end_dt, window_end)
            if clamped_start < clamped_end:
                raw_blocks.append(TimeBlock(start=clamped_start, end=clamped_end))

    return tuple(sorted(raw_blocks))
