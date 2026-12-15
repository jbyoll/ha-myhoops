"""Calendar feed: a private web address for Apple, Outlook or Google.

Calendar apps subscribe to the address and re-read it every so often. They
cannot sign in to Home Assistant, so the address itself is the secret: it
holds a long random key, and anyone without it gets "not found".

The feed is off until turned on in Configure. Each config entry (team or
player) keeps its own random key in its options.
"""

from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from .calendar import team_events
from .const import CONF_FEED_TOKEN, DOMAIN
from .ics import build_calendar
from .model import TeamData

URL = f"/api/{DOMAIN}/calendar/{{key}}.ics"

# Wide enough for a whole season either side of today.
BACK = timedelta(days=200)
AHEAD = timedelta(days=400)

# A reminder this long before each game, as PlayHQ's own calendar has.
ALARM_MINUTES = 30


@dataclass(frozen=True)
class FeedEvent:
    """A calendar event plus the map pin only the feed can carry."""

    start: date | datetime
    end: date | datetime
    summary: str
    description: str | None
    location: str | None
    uid: str
    geo: tuple[float, float] | None = None


def feed_events(team: TeamData, length: timedelta) -> list[FeedEvent]:
    """The calendar's events, dressed for a phone calendar.

    Games get a basketball in front (easy to spot among other calendars) and
    the venue's map pin; byes stay as they are.
    """
    now = dt_util.utcnow()
    pins = {
        f"game-{g.id}": (g.latitude, g.longitude)
        for g in team.games
        if g.latitude is not None and g.longitude is not None
    }
    return [
        FeedEvent(
            start=e.start,
            end=e.end,
            summary=f"\N{BASKETBALL AND HOOP} {e.summary}"
            if e.uid and e.uid.startswith("game-")
            else e.summary,
            description=e.description,
            location=e.location,
            uid=e.uid or "",
            geo=pins.get(e.uid or ""),
        )
        for e in team_events(team, length, now - BACK, now + AHEAD)
    ]


def new_token() -> str:
    """A fresh random key for an entry's feed link."""
    return secrets.token_urlsafe(32)


def base_url(hass: HomeAssistant) -> tuple[str, bool]:
    """Home Assistant's address for the link, and whether it works away from home.

    Apple, Outlook and Google fetch the feed from their own servers, so only
    an internet address (Home Assistant Cloud or your own external URL) works
    for them. The home-network address is a fallback for testing.
    """
    try:
        return get_url(hass, allow_internal=False, prefer_cloud=True), True
    except NoURLAvailableError:
        pass
    try:
        return get_url(hass), False
    except NoURLAvailableError:
        return "", False


def feed_link(hass: HomeAssistant, token: str) -> str:
    """The full feed address for an entry's key."""
    root, _ = base_url(hass)
    return root + URL.format(key=token)


class CalendarFeedView(HomeAssistantView):
    """Serves each team's fixture as an .ics file."""

    url = URL
    name = f"api:{DOMAIN}:calendar"
    # Calendar servers cannot sign in: the key in the address is the check.
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, key: str) -> web.Response:
        """Find the entry whose link this is, and return its games."""
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            token = entry.options.get(CONF_FEED_TOKEN)
            if not token or entry.state is not ConfigEntryState.LOADED:
                continue
            # Constant-time compare, so timing gives nothing away.
            if not hmac.compare_digest(token, key):
                continue
            coordinator = entry.runtime_data
            events = feed_events(coordinator.data, coordinator.game_length)
            # Named like the entry in Home Assistant, e.g. "Sam basketball".
            body = build_calendar(
                entry.title,
                events,
                f"{entry.entry_id}.{DOMAIN}",
                alarm_minutes=ALARM_MINUTES,
            )
            return web.Response(
                text=body,
                content_type="text/calendar",
                charset="utf-8",
                headers={"Cache-Control": "no-cache"},
            )
        # Wrong or old key, feed turned off, or the entry is not loaded.
        return web.Response(status=404)
