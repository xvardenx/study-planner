"""Construction of Google Calendar clients for future Calendar operations."""

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build


def build_calendar_service(credentials: Credentials) -> Resource:
    """Build a Calendar v3 service without authorizing or executing API requests.

    Callers load credentials once and inject this service into future availability
    and event functions. Google's authorized transport refreshes access tokens as
    needed; this factory does not manage the on-disk token cache.
    """
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)
