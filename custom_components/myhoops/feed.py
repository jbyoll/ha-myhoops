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
from datetime import timedelta

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from .calendar import team_events
from .const import CONF_FEED_TOKEN, CONF_PLAYER_NAME, CONF_TEAM_NAME, DOMAIN
from .ics import build_calendar

URL = f"/api/{DOMAIN}/calendar/{{key}}.ics"

# Wide enough for a whole season either side of today.
BACK = timedelta(days=200)
AHEAD = timedelta(days=400)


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
            now = dt_util.utcnow()
            events = team_events(
                coordinator.data, coordinator.game_length, now - BACK, now + AHEAD
            )
            # Named like the device: the player, else the team.
            name = entry.data.get(CONF_PLAYER_NAME) or entry.data[CONF_TEAM_NAME]
            body = build_calendar(
                f"{name} basketball", events, f"{entry.entry_id}.{DOMAIN}"
            )
            return web.Response(
                text=body,
                content_type="text/calendar",
                charset="utf-8",
                headers={"Cache-Control": "no-cache"},
            )
        # Wrong or old key, feed turned off, or the entry is not loaded.
        return web.Response(status=404)
