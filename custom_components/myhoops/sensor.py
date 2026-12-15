"""Team sensors: next game, last result, ladder position, season record and live score."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MyHoopsConfigEntry
from .coordinator import MyHoopsCoordinator
from .entity import MyHoopsEntity, team_device
from .live import LiveCoordinator
from .model import (
    LIVE_NO_GAME,
    LIVE_NOT_STARTED,
    LIVE_STATES,
    Game,
    LiveGame,
    LivePlayer,
    Stats,
    TeamData,
    last_result,
    next_game,
    season_record,
)


def _scouted(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    """How many of the next opponent's games have player numbers to go on."""
    return data.scouting.games_scouted if data.scouting else None


def _scouting_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    """The scouting report: insights in words, and a line per shirt number."""
    s = data.scouting
    if s is None:
        return {}
    return {
        "opponent": s.opponent,
        "games_played": s.games_played,
        "record": s.record,
        "form": s.form,
        "points_for": s.points_for,
        "points_against": s.points_against,
        "insights": list(s.insights),
        "players": [
            {
                "number": p.number,
                "games": p.games,
                "points_per_game": p.points_per_game,
                "share_of_points": round(p.share * 100),
                "fouls_per_game": p.fouls_per_game,
                "foul_trouble_games": p.foul_trouble,
                "fouled_out_games": p.fouled_out,
                "points": p.points,
                "fouls": p.fouls,
                "free_throws": p.free_throws,
                "two_pointers": p.two_pointers,
                "three_pointers": p.three_pointers,
            }
            for p in s.players
        ],
        "common_opponents": [
            {"team": c.team, "ours": list(c.ours), "theirs": list(c.theirs)}
            for c in s.common
        ],
    }


def _game_attrs(game: Game | None) -> dict[str, Any]:
    """Details of one game, as attributes a card or template can use."""
    if game is None:
        return {}
    return {
        "opponent": game.opponent,
        "home_or_away": "home" if game.is_home else "away",
        "home_team": game.home,
        "away_team": game.away,
        "round": game.round,
        "finals": game.finals,
        "date": game.day.isoformat() if game.day else None,
        # Local wall-clock time at the venue, e.g. "15:30".
        "time": f"{game.start:%H:%M}" if game.start else None,
        "venue": game.venue,
        "court": game.court,
        "address": game.address,
        "latitude": game.latitude,
        "longitude": game.longitude,
        "status": game.status_name,
    }


@dataclass(frozen=True, kw_only=True)
class MyHoopsSensorDescription(SensorEntityDescription):
    """Adds getters for the value and the extra attributes.

    Both get the coordinator (for the game length), the team's data, and the
    current time.
    """

    value: Callable[[MyHoopsCoordinator, TeamData, datetime], Any]
    attrs: Callable[[MyHoopsCoordinator, TeamData, datetime], dict[str, Any]] = (
        lambda coord, data, now: {}
    )


def _next(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> Game | None:
    return next_game(data.games, now, coord.game_length)


def _next_start(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> datetime | None:
    """Start of the next game; unknown while its time is not published."""
    game = _next(coord, data, now)
    return game.start if game else None


def _next_opponent(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> str | None:
    game = _next(coord, data, now)
    return game.opponent if game else None


def _last_text(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> str | None:
    """'Won 41-26' for the latest played game."""
    game = last_result(data.games)
    return game.result_text if game else None


def _last_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    game = last_result(data.games)
    if game is None:
        return {}
    return {
        **_game_attrs(game),
        "outcome": game.outcome,
        "our_score": game.our_score,
        "their_score": game.their_score,
    }


def _position(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    row = data.ladder_row
    return row.position if row else None


def _ladder_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    """Our own line, plus the whole ladder as a list for a table card."""
    row = data.ladder_row
    attrs: dict[str, Any] = {"grade": data.team.grade, "teams": len(data.ladder)}
    if row is not None:
        attrs.update(
            played=row.played,
            won=row.won,
            lost=row.lost,
            drawn=row.drawn,
            points=row.points,
            points_for=row.points_for,
            points_against=row.points_against,
            percentage=row.percentage,
        )
    attrs["ladder"] = [
        {
            "position": x.position,
            "team": x.team,
            "played": x.played,
            "won": x.won,
            "lost": x.lost,
            "points": x.points,
            "percentage": x.percentage,
        }
        for x in data.ladder
    ]
    return attrs


def _record(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> str:
    return season_record(data.games).text


def _record_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    record = season_record(data.games)
    team = data.team
    return {
        "wins": record.wins,
        "losses": record.losses,
        "draws": record.draws,
        "points_for": record.points_for,
        "points_against": record.points_against,
        "streak": record.streak,
        # The same in words, e.g. "Lost last 2".
        "streak_text": record.streak_text,
        "games_left": sum(1 for g in data.games if not g.played and not g.called_off),
        "team": team.name,
        "club": team.club,
        "grade": team.grade,
        "competition": team.competition,
        "season": team.season,
        # Becomes COMPLETED when it is time to pick the new season's team.
        "season_status": team.season_status,
    }


def _stats_attrs(stats: Stats) -> dict[str, Any]:
    """A player's numbers as attributes."""
    return {
        "games": stats.games,
        "points_per_game": stats.points_per_game,
        "fouls": stats.fouls,
        "free_throws": stats.free_throws,
        "two_pointers": stats.two_pointers,
        "three_pointers": stats.three_pointers,
    }


def _season_points(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    return data.player.season.points if data.player else None


def _season_points_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    if data.player is None:
        return {}
    return {
        **_stats_attrs(data.player.season),
        "team": data.team.name,
        "season": data.team.season,
    }


def _career_points(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    return data.player.career.points if data.player else None


def _career_points_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    return _stats_attrs(data.player.career) if data.player else {}


def _season_fouls(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    return data.player.season.fouls if data.player else None


def _season_fouls_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    """Fouls a game this season, and the career total."""
    if data.player is None:
        return {}
    season = data.player.season
    return {
        "games": season.games,
        "fouls_per_game": round(season.fouls / season.games, 1) if season.games else None,
        "career_fouls": data.player.career.fouls,
    }


def _last_game_points(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    """Unknown when the player missed the latest game."""
    line = data.player.last_game if data.player else None
    return line.points if line else None


def _last_game_fouls(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> int | None:
    line = data.player.last_game if data.player else None
    return line.fouls if line else None


def _last_game_attrs(coord: MyHoopsCoordinator, data: TeamData, now: datetime) -> dict[str, Any]:
    """Which game the numbers are from."""
    line = data.player.last_game if data.player else None
    game = last_result(data.games)
    if line is None or game is None:
        return {}
    return {
        "opponent": game.opponent,
        "date": game.day.isoformat() if game.day else None,
        "result": game.result_text,
        "shirt_number": line.number,
    }


# Extra sensors for an entry that follows a player.
PLAYER_SENSORS: tuple[MyHoopsSensorDescription, ...] = (
    MyHoopsSensorDescription(
        key="last_game_points", value=_last_game_points, attrs=_last_game_attrs
    ),
    MyHoopsSensorDescription(
        key="last_game_fouls", value=_last_game_fouls, attrs=_last_game_attrs
    ),
    MyHoopsSensorDescription(
        key="season_fouls",
        state_class=SensorStateClass.TOTAL,
        value=_season_fouls,
        attrs=_season_fouls_attrs,
    ),
    MyHoopsSensorDescription(
        key="season_points",
        state_class=SensorStateClass.TOTAL,
        value=_season_points,
        attrs=_season_points_attrs,
    ),
    MyHoopsSensorDescription(
        key="career_points",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value=_career_points,
        attrs=_career_points_attrs,
    ),
)

SENSORS: tuple[MyHoopsSensorDescription, ...] = (
    MyHoopsSensorDescription(
        key="next_game",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=_next_start,
        attrs=lambda coord, data, now: _game_attrs(_next(coord, data, now)),
    ),
    MyHoopsSensorDescription(key="next_opponent", value=_next_opponent),
    MyHoopsSensorDescription(key="last_result", value=_last_text, attrs=_last_attrs),
    MyHoopsSensorDescription(
        key="ladder_position",
        state_class=SensorStateClass.MEASUREMENT,
        value=_position,
        attrs=_ladder_attrs,
    ),
    MyHoopsSensorDescription(key="season_record", value=_record, attrs=_record_attrs),
    MyHoopsSensorDescription(
        key="scouting",
        native_unit_of_measurement="games",
        value=_scouted,
        attrs=_scouting_attrs,
    ),
    MyHoopsSensorDescription(
        key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda coord, data, now: coord.last_success,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MyHoopsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    descriptions = SENSORS + (PLAYER_SENSORS if coordinator.profile_id else ())
    async_add_entities(MyHoopsSensor(coordinator, description) for description in descriptions)
    live = LIVE_SENSORS + (LIVE_PLAYER_SENSORS if coordinator.profile_id else ())
    async_add_entities(
        MyHoopsLiveSensor(coordinator.live, description) for description in live
    )


class MyHoopsSensor(MyHoopsEntity, SensorEntity):
    """One value read from the team's fixture or ladder."""

    entity_description: MyHoopsSensorDescription
    # The whole ladder is for cards; no need to keep every copy in history.
    _unrecorded_attributes = frozenset(
        {"ladder", "insights", "players", "common_opponents"}
    )

    def __init__(
        self, coordinator: MyHoopsCoordinator, description: MyHoopsSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(
            self.coordinator, self.team_data, dt_util.now()
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attrs(
            self.coordinator, self.team_data, dt_util.now()
        )


# ---- Live score ------------------------------------------------------------------


def _live_state(live: LiveGame | None, game: Game | None, profile: str | None) -> str:
    """no_game, not_started, live, break, final or called_off."""
    if game is None:
        return LIVE_NO_GAME
    return live.state if live else LIVE_NOT_STARTED


def _ours(live: LiveGame | None, game: Game | None, profile: str | None = None) -> int | None:
    if live is None or game is None:
        return None
    return live.home_score if game.is_home else live.away_score


def _theirs(
    live: LiveGame | None, game: Game | None, profile: str | None = None
) -> int | None:
    if live is None or game is None:
        return None
    return live.away_score if game.is_home else live.home_score


def _our_side(live: LiveGame, game: Game) -> tuple[LivePlayer, ...]:
    """The followed team's players in the live reply."""
    return live.home_players if game.is_home else live.away_players


def _their_side(live: LiveGame, game: Game) -> tuple[LivePlayer, ...]:
    """The opposing team's players in the live reply."""
    return live.away_players if game.is_home else live.home_players


def _mine(live: LiveGame | None, game: Game | None, profile: str | None) -> LivePlayer | None:
    """The followed player's line in the live game, if they are on the sheet."""
    if live is None or game is None or not profile:
        return None
    for player in _our_side(live, game) + _their_side(live, game):
        if player.profile_id == profile:
            return player
    return None


def _my_points(live: LiveGame | None, game: Game | None, profile: str | None) -> int | None:
    player = _mine(live, game, profile)
    return player.points if player else None


def _my_fouls(live: LiveGame | None, game: Game | None, profile: str | None) -> int | None:
    player = _mine(live, game, profile)
    return player.fouls if player else None


def _live_attrs(
    live: LiveGame | None, game: Game | None, profile: str | None
) -> dict[str, Any]:
    """Everything a scoreboard card needs, from the fixture and the live service."""
    if game is None:
        return {}
    attrs: dict[str, Any] = {
        "game_id": game.id,
        "opponent": game.opponent,
        "home_or_away": "home" if game.is_home else "away",
        "home_team": game.home,
        "away_team": game.away,
        "round": game.round,
        "start": game.start.isoformat() if game.start else None,
        "venue": game.venue,
        "court": game.court,
    }
    if live is None:
        return attrs
    attrs.update(
        home_score=live.home_score,
        away_score=live.away_score,
        our_score=_ours(live, game),
        their_score=_theirs(live, game),
        period=live.period,
        clock=live.clock,
        clock_running=live.clock_running,
        clock_updated=live.clock_updated.isoformat() if live.clock_updated else None,
        break_name=live.break_name,
        periods=[
            {"period": p.label, "home": p.home, "away": p.away} for p in live.periods
        ],
        last_event=live.last_event.isoformat() if live.last_event else None,
        playhq_status=live.status,
        playhq_break=live.raw_break,
        playhq_clock_status=live.raw_clock_status,
    )
    ours, theirs = _our_side(live, game), _their_side(live, game)
    # Our players by name (it is our own team); theirs by shirt number only,
    # which is all the scouting card uses. Top scorers first.
    attrs["our_players"] = [
        {"number": p.number, "name": p.name, "points": p.points, "fouls": p.fouls}
        for p in sorted(ours, key=lambda p: -p.points)
    ]
    attrs["their_players"] = [
        {"number": p.number, "points": p.points, "fouls": p.fouls}
        for p in sorted(theirs, key=lambda p: -p.points)
    ]
    # Team fouls: None (not 0) when the scorer has not entered any players.
    attrs["our_team_fouls"] = sum(p.fouls for p in ours) if ours else None
    attrs["their_team_fouls"] = sum(p.fouls for p in theirs) if theirs else None
    mine = _mine(live, game, profile)
    attrs["player"] = (
        {"number": mine.number, "points": mine.points, "fouls": mine.fouls}
        if mine
        else None
    )
    return attrs


@dataclass(frozen=True, kw_only=True)
class MyHoopsLiveDescription(SensorEntityDescription):
    """A live sensor: its value and attributes from (live state, fixture game)."""

    # Both get (live state, fixture game, followed player's profile id or None).
    value: Callable[[LiveGame | None, Game | None, str | None], Any]
    attrs: Callable[[LiveGame | None, Game | None, str | None], dict[str, Any]] = (
        lambda live, game, profile: {}
    )


LIVE_SENSORS: tuple[MyHoopsLiveDescription, ...] = (
    MyHoopsLiveDescription(
        key="live_game",
        device_class=SensorDeviceClass.ENUM,
        options=list(LIVE_STATES),
        value=_live_state,
        attrs=_live_attrs,
    ),
    MyHoopsLiveDescription(
        key="live_our_score",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="points",
        value=_ours,
    ),
    MyHoopsLiveDescription(
        key="live_their_score",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="points",
        value=_theirs,
    ),
)

# Only for an entry that follows a player: their points and fouls so far.
LIVE_PLAYER_SENSORS: tuple[MyHoopsLiveDescription, ...] = (
    MyHoopsLiveDescription(
        key="live_player_points",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="points",
        value=_my_points,
    ),
    MyHoopsLiveDescription(
        key="live_player_fouls",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="fouls",
        value=_my_fouls,
    ),
)


class MyHoopsLiveSensor(CoordinatorEntity[LiveCoordinator], SensorEntity):
    """The current game's live state or score, updated every 20 s during a game."""

    _attr_has_entity_name = True
    entity_description: MyHoopsLiveDescription
    # Per-period scores are for the card; history only needs the state.
    _unrecorded_attributes = frozenset({"periods", "our_players", "their_players"})

    def __init__(
        self, coordinator: LiveCoordinator, description: MyHoopsLiveDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.fixture.entry.entry_id}_{description.key}"
        self._attr_translation_key = description.key
        self._attr_device_info = team_device(coordinator.fixture)

    @property
    def available(self) -> bool:
        # "No game" is a real answer, so these are always available.
        return True

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(
            self.coordinator.data, self.coordinator.game, self.coordinator.fixture.profile_id
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attrs(
            self.coordinator.data, self.coordinator.game, self.coordinator.fixture.profile_id
        )
