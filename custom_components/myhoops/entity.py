"""Shared base entity: one Home Assistant device per team."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_PLAYER_NAME, CONF_TEAM_NAME, DOMAIN, PLAYHQ_URL
from .coordinator import MyHoopsCoordinator
from .model import TeamData


def team_device(coordinator: MyHoopsCoordinator) -> DeviceInfo:
    """The one device per entry that all of a team's entities belong to."""
    entry = coordinator.entry
    team = coordinator.data.team
    team_name = team.name or entry.data[CONF_TEAM_NAME]
    # An entry that follows a player is named after the player, so the
    # entity names stay the same when the team changes each season.
    player = entry.data.get(CONF_PLAYER_NAME)
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=player or team_name,
        manufacturer="PlayHQ",
        model=", ".join(part for part in (team_name, team.grade) if part) or None,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=PLAYHQ_URL,
    )


class MyHoopsEntity(CoordinatorEntity[MyHoopsCoordinator]):
    """Base class wiring an entity to the coordinator and the team's device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MyHoopsCoordinator, key: str) -> None:
        super().__init__(coordinator)
        # Based on the entry, not the team: the same entities carry on when a
        # new season's team is chosen with "Reconfigure".
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = team_device(coordinator)

    @property
    def team_data(self) -> TeamData:
        """The latest fixture, results and ladder."""
        return self.coordinator.data

    @property
    def available(self) -> bool:
        # A published fixture stays valid while PlayHQ is briefly down, so
        # keep showing it. The "last update" sensor shows how old it is.
        return self.coordinator.data is not None
