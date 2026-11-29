"""Google Calendar client construction and read-only busy interval discovery."""

from collections.abc import Sequence
from datetime import UTC, datetime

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


def get_busy_times(
    service: Resource,
    window_start: datetime,
    window_end: datetime,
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

    calendar_ids: list[str] = []
    page_token: str | None = None

    while True:
        cal_list = (
            service.calendarList()  # type: ignore[attr-defined]
            .list(pageToken=page_token, minAccessRole="freeBusyReader")
            .execute()
        )
        for entry in cal_list.get("items", []):
            cal_id = entry["id"]
            if (
                entry.get("selected", False) or entry.get("primary", False)
            ) and cal_id not in calendar_ids:
                calendar_ids.append(cal_id)

        page_token = cal_list.get("nextPageToken")
        if not page_token:
            break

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
