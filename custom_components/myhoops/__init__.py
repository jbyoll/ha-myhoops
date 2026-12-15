"""MyHoops: a basketball team's fixture, results and ladder from PlayHQ."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .cloudsync import CALENDAR, PASSWORD, USER, Events, ICloudSync, Target
from .const import CONF_ICLOUD, DOMAIN
from .coordinator import MyHoopsCoordinator
from .feed import AHEAD, ALARM_MINUTES, BACK, CalendarFeedView, feed_events
from .live import LiveCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.CALENDAR, Platform.SENSOR]

# Set up from the UI only (no YAML).
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type MyHoopsConfigEntry = ConfigEntry[MyHoopsCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the calendar feed address once, for every entry.

    It answers "not found" for any entry whose feed is off (see feed.py).
    """
    hass.http.register_view(CalendarFeedView(hass))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MyHoopsConfigEntry) -> bool:
    """Read the team's fixture once, then create the entities."""
    # Home Assistant's shared web session is fine: there is no sign-in and
    # so no cookies to keep apart.
    coordinator = MyHoopsCoordinator(hass, entry, async_get_clientsession(hass))
    # Raises "not ready" (retried later) when PlayHQ cannot be reached.
    await coordinator.async_config_entry_first_refresh()
    # Live scores during a game. A first look now; a live-service problem
    # never stops the integration from loading (async_refresh does not raise).
    coordinator.live = LiveCoordinator(hass, coordinator)
    await coordinator.live.async_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # "Next game" and "game today" depend on the clock, not on new data.
    entry.async_on_unload(
        async_track_time_change(hass, coordinator.async_tick, second=0)
    )
    # Write the games into the player's iCloud, now and after each refresh
    # (only changed games are sent).
    if account := entry.options.get(CONF_ICLOUD):
        sync = ICloudSync(hass, entry, DOMAIN, [_icloud_target(entry, coordinator, account)])
        entry.async_on_unload(sync.clear_issues)
        entry.async_on_unload(coordinator.async_add_listener(sync.kick))
        sync.kick()
    # Options changes, and choosing a new season's team, take effect via a reload.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


def _icloud_target(
    entry: MyHoopsConfigEntry, coordinator: MyHoopsCoordinator, account: dict[str, str]
) -> Target:
    """The iCloud calendar set in Configure, filled like the calendar feed."""

    def events() -> Events | None:
        if coordinator.data is None:
            return None
        now = dt_util.utcnow()
        return Events(
            # The feed's events: basketball icon, map pin and directions.
            feed_events(coordinator.data, coordinator.game_length),
            now - BACK,
            now + AHEAD,
            f"{entry.entry_id}.{DOMAIN}",
            alarm_minutes=ALARM_MINUTES,
        )

    return Target(
        key="games",
        name=entry.title,
        user=account[USER],
        password=account[PASSWORD],
        calendar=account[CALENDAR],
        events=events,
    )


async def async_unload_entry(hass: HomeAssistant, entry: MyHoopsConfigEntry) -> bool:
    """Remove the entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: MyHoopsConfigEntry) -> None:
    """Reload after an options change."""
    await hass.config_entries.async_reload(entry.entry_id)
