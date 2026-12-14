"""Reads one team's fixture and ladder from PlayHQ on a schedule."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta, tzinfo
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import MyHoopsClient, MyHoopsError
from .const import (
    CONF_COMPETITION_ID,
    CONF_GAME_MINUTES,
    CONF_PROFILE_ID,
    CONF_TEAM_ID,
    CONF_TEAM_NAME,
    CONF_TENANT,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .model import (
    POLL_NORMAL,
    GameStats,
    LadderRow,
    PlayerStats,
    Scouting,
    SheetLine,
    TeamData,
    build_scouting,
    last_result,
    next_game,
    parse_fixture,
    zone_names,
    parse_game_stats,
    parse_ladder,
    parse_player_stats,
    parse_player_teams,
    parse_sheet_side,
    parse_team,
    pick_team,
    poll_seconds,
)

_LOGGER = logging.getLogger(__name__)

# How often to ask which team a followed player is in. Teams change twice a
# year, so a few times a day is plenty.
_PLAYER_CHECK = timedelta(hours=6)
# How often to scout the next opponent again. Their results only change once
# a week, and each finished scoresheet is read only once (see _sheets).
_SCOUT_EVERY = timedelta(hours=6)



async def _async_zones(rounds: list[dict]) -> dict[str, tzinfo]:
    """Load the time zones the games are played in, without blocking.

    The first use of a zone reads its file from disk, so Home Assistant's
    async helper does that in a worker thread. An unknown name is left out;
    parse_fixture then uses Home Assistant's own zone for that game.
    """
    zones: dict[str, tzinfo] = {}
    for name in zone_names(rounds):
        if (zone := await dt_util.async_get_time_zone(name)) is not None:
            zones[name] = zone
    return zones

class MyHoopsCoordinator(DataUpdateCoordinator[TeamData]):
    """Holds the latest TeamData for one team."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, session: Any
    ) -> None:
        # Options the user has not set yet fall back to the defaults.
        options = {**DEFAULT_OPTIONS, **entry.options}
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=POLL_NORMAL),
        )
        self.entry = entry
        self.team_id: str = entry.data[CONF_TEAM_ID]
        self.client = MyHoopsClient(session, entry.data[CONF_TENANT])
        # How long a game lasts, for the calendar and "is a game on now".
        self.game_length = timedelta(minutes=options[CONF_GAME_MINUTES])
        # Set when the entry follows a player: the team is then looked up
        # from the player, so a new season is picked up without any clicks.
        self.profile_id: str | None = entry.data.get(CONF_PROFILE_ID)
        self._player_checked: datetime | None = None
        # When PlayHQ last answered properly (shown by the "last update" sensor).
        self.last_success: datetime | None = None
        # Scouting: when it was last done, and the opponents' scoresheet lines
        # by game id. A finished game's sheet does not change, so it is kept.
        self._scouted_at: datetime | None = None
        self._sheets: dict[str, tuple[SheetLine, ...]] = {}
        # The live-score follower (live.LiveCoordinator), set up in __init__.py.
        self.live: Any = None

    @callback
    def async_tick(self, now: datetime) -> None:
        """Once a minute: let the entities work out "next game" again.

        No call to PlayHQ is made; the entities just re-read the stored data.
        """
        if self.data:
            self.async_update_listeners()

    async def _async_follow_player(self) -> None:
        """Switch to the player's new team when a new season has started."""
        now = dt_util.utcnow()
        if self._player_checked and now - self._player_checked < _PLAYER_CHECK:
            return
        try:
            teams = parse_player_teams(await self.client.player_teams(self.profile_id))
        except (MyHoopsError, KeyError, TypeError, ValueError) as err:
            # Not fatal: carry on with the team we already know.
            _LOGGER.debug("Could not list the player's teams: %s", err)
            return
        self._player_checked = now
        team = pick_team(
            teams, self.entry.data.get(CONF_COMPETITION_ID, ""), self.team_id
        )
        if team is None or team.id == self.team_id:
            return
        _LOGGER.info("Now following %s (%s)", team.name, team.season)
        self.team_id = team.id
        # Remember the new team. (Once set up, the entry's update listener
        # reloads the entry, which also refreshes the device details.)
        self.hass.config_entries.async_update_entry(
            self.entry,
            data={
                **self.entry.data,
                CONF_TEAM_ID: team.id,
                CONF_TEAM_NAME: team.name,
            },
        )

    async def _async_last_game(
        self, games: tuple, previous: TeamData | None
    ) -> GameStats | None:
        """What the followed player scored and fouled in the latest game."""
        game = last_result(games)
        if game is None:
            return None
        # A finished game's scoresheet does not change, so read it only once.
        old = previous.player.last_game if previous and previous.player else None
        if old is not None and old.game_id == game.id:
            return old
        try:
            return parse_game_stats(
                await self.client.game_scoresheet(game.id), self.profile_id
            )
        except (MyHoopsError, KeyError, TypeError, ValueError) as err:
            _LOGGER.debug("No scoresheet for the last game: %s", err)
            return None

    async def _async_scouting(
        self, team_id: str, games: tuple, previous: Scouting | None
    ) -> Scouting | None:
        """The next opponent's season, from their fixture and scoresheets.

        A bonus like the ladder: any problem keeps the last report for the
        same opponent, and never affects the fixture.
        """
        now = dt_util.utcnow()
        game = next_game(games, dt_util.now(), self.game_length)
        if game is None or not game.opponent_id:
            return None
        same = previous is not None and previous.opponent_id == game.opponent_id
        if same and self._scouted_at and now - self._scouted_at < _SCOUT_EVERY:
            return previous
        try:
            _, rounds = await self.client.team_fixture(game.opponent_id)
            theirs, _ = parse_fixture(
                rounds,
                game.opponent_id,
                dt_util.get_default_time_zone(),
                await _async_zones(rounds),
            )
        except (MyHoopsError, KeyError, TypeError, ValueError) as err:
            _LOGGER.debug("Could not scout %s: %s", game.opponent, err)
            return previous if same else None
        sheets: dict[str, tuple[SheetLine, ...]] = {}
        for their_game in theirs:
            if not their_game.played:
                continue
            if their_game.id not in self._sheets:
                try:
                    raw = await self.client.game_scoresheet(their_game.id)
                    lines = parse_sheet_side(
                        raw, "home" if their_game.is_home else "away"
                    )
                except (MyHoopsError, KeyError, TypeError, ValueError) as err:
                    _LOGGER.debug("No scoresheet for game %s: %s", their_game.id, err)
                    continue
                if not lines:
                    # Not filled in yet, perhaps: ask again next time.
                    continue
                self._sheets[their_game.id] = lines
            sheets[their_game.id] = self._sheets[their_game.id]
        self._scouted_at = now
        return build_scouting(
            game.opponent, game.opponent_id, theirs, sheets, games, team_id
        )

    async def _async_update_data(self) -> TeamData:
        previous = self.data
        if self.profile_id:
            await self._async_follow_player()
        try:
            raw_team, rounds = await self.client.team_fixture(self.team_id)
            team = parse_team(raw_team)
            # Game times come with their own time zone; Home Assistant's is
            # only used if PlayHQ leaves it out.
            games, byes = parse_fixture(
                rounds,
                team.id,
                dt_util.get_default_time_zone(),
                await _async_zones(rounds),
            )
        except (MyHoopsError, KeyError, TypeError, ValueError) as err:
            raise UpdateFailed(f"{type(err).__name__}: {err}") from err

        # The ladder is a bonus: a problem there must never take the fixture
        # down with it. Keep the last known ladder instead.
        same_team = previous is not None and previous.team.id == team.id
        ladder: tuple[LadderRow, ...] = previous.ladder if same_team else ()
        if team.grade_id:  # a team not yet placed in a grade has no ladder
            try:
                ladder = parse_ladder(
                    await self.client.ladder(team.grade_id, team.id), team.id
                )
            except (MyHoopsError, KeyError, TypeError, ValueError) as err:
                _LOGGER.debug("No ladder for %s: %s", team.name, err)

        # The player's own numbers are a bonus too, and only exist for an
        # entry that follows a player.
        player: PlayerStats | None = previous.player if same_team else None
        if self.profile_id:
            try:
                player = (
                    parse_player_stats(
                        await self.client.player_statistics(self.profile_id), team.id
                    )
                    or player
                )
            except (MyHoopsError, KeyError, TypeError, ValueError) as err:
                _LOGGER.debug("No player statistics: %s", err)
            if player is not None:
                player = replace(
                    player, last_game=await self._async_last_game(games, previous)
                )

        scouting = await self._async_scouting(
            team.id, games, previous.scouting if same_team else None
        )

        # Check more often around a game, so the score arrives soon after.
        self.update_interval = timedelta(
            seconds=poll_seconds(games, dt_util.now(), self.game_length)
        )
        self.last_success = dt_util.utcnow()
        return TeamData(
            team=team,
            games=games,
            byes=byes,
            ladder=ladder,
            player=player,
            scouting=scouting,
        )
