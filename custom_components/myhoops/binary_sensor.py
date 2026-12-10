"""'Game today': on for the whole of a day that has a game."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import MyHoopsConfigEntry
from .coordinator import MyHoopsCoordinator
from .entity import MyHoopsEntity
from .model import Game, games_on


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MyHoopsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([GameTodaySensor(entry.runtime_data)])


class GameTodaySensor(MyHoopsEntity, BinarySensorEntity):
    """On when the team plays today (handy for a morning reminder)."""

    def __init__(self, coordinator: MyHoopsCoordinator) -> None:
        super().__init__(coordinator, "game_today")

    def _today(self) -> tuple[Game, ...]:
        """Today's games that are going ahead, by Home Assistant's local date."""
        return games_on(self.team_data.games, dt_util.now().date())

    @property
    def is_on(self) -> bool:
        return bool(self._today())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        games = self._today()
        if not games:
            return {}
        first = games[0]
        return {
            "time": f"{first.start:%H:%M}" if first.start else None,
            "opponent": first.opponent,
            "venue": first.venue,
            "court": first.court,
            "games": len(games),
        }
