"""The team's fixture as a calendar: every game, plus byes as all-day notes."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import quote_plus

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import MyHoopsCoordinator
from .entity import MyHoopsEntity
from .model import Bye, Game, Team, TeamData, next_game

if TYPE_CHECKING:
    # Type only: feed.py imports this module while the package is loading.
    from . import MyHoopsConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MyHoopsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([MyHoopsCalendar(entry.runtime_data)])


def _all_day(
    day: date,
    summary: str,
    description: str | None,
    uid: str,
    location: str | None = None,
) -> CalendarEvent:
    """An all-day event (the end date is the day after, as calendars expect)."""
    return CalendarEvent(
        start=day,
        end=day + timedelta(days=1),
        summary=summary,
        description=description,
        location=location,
        uid=uid,
    )


def directions_url(game: Game) -> str | None:
    """A Google Maps directions link to the venue (opens on any phone)."""
    if game.latitude is not None and game.longitude is not None:
        return (
            "https://www.google.com/maps/dir/?api=1&destination="
            f"{game.latitude},{game.longitude}"
        )
    if game.address:
        return "https://www.google.com/maps/dir/?api=1&destination=" + quote_plus(
            game.address
        )
    return None


def _game_event(
    game: Game, length: timedelta, team: Team | None = None
) -> CalendarEvent | None:
    """One game as a calendar event; None if PlayHQ gives it no date at all."""
    # "Home v Away", with the status in front when it is off and the score
    # behind once it is played: "(Postponed) A v B", "A v B (Won 41-26)".
    summary = game.title
    if game.called_off:
        summary = f"({game.status_name or 'Called off'}) {summary}"
    elif game.result_text:
        summary = f"{summary} ({game.result_text})"
    # Like PlayHQ's own calendar: the competition first, e.g.
    # "Junior Domestic, Tuesday U07 Miniball Pool 3, Summer 2026/27", then
    # "Round 9 · Home game · Court 1", then a directions link.
    lines = []
    if team is not None:
        lines.append(
            ", ".join(p for p in (team.competition, team.grade, team.season) if p)
        )
    notes = [game.round, "Home game" if game.is_home else "Away game", game.court]
    lines.append(" · ".join(note for note in notes if note))
    if url := directions_url(game):
        lines.append(f"Directions: {url}")
    description = "\n".join(line for line in lines if line)
    uid = f"game-{game.id}"

    if game.start is not None:
        return CalendarEvent(
            start=game.start,
            end=game.start + length,
            summary=summary,
            location=game.location or None,
            description=description,
            uid=uid,
        )
    if game.day is not None:
        # Fixtured for a day, but the time is not out yet.
        return _all_day(
            game.day,
            f"{summary} (time to be confirmed)",
            description,
            uid,
            game.location or None,
        )
    return None


def _bye_event(bye: Bye) -> CalendarEvent | None:
    """An all-day 'Bye' note on the round's date."""
    if bye.day is None:
        return None
    return _all_day(bye.day, f"Bye ({bye.round})", "No game this round.", f"bye-{bye.round}")


def team_events(
    team: TeamData, length: timedelta, start_date: datetime, end_date: datetime
) -> list[CalendarEvent]:
    """Games and byes between two moments.

    Used by the calendar entity and by the calendar feed (feed.py), so both
    always show the same events.
    """
    # All-day entries are compared by local date.
    first = dt_util.as_local(start_date).date()
    last = dt_util.as_local(end_date).date()
    events: list[CalendarEvent] = []
    for game in team.games:
        event = _game_event(game, length, team.team)
        if event is None:
            continue
        if game.start is not None:
            # Keep only games that overlap the requested window.
            if event.end > start_date and event.start < end_date:
                events.append(event)
        elif first <= event.start <= last:
            events.append(event)
    for bye in team.byes:
        event = _bye_event(bye)
        if event is not None and first <= event.start <= last:
            events.append(event)
    return events


class MyHoopsCalendar(MyHoopsEntity, CalendarEntity):
    """The team's games as a Home Assistant calendar."""

    def __init__(self, coordinator: MyHoopsCoordinator) -> None:
        super().__init__(coordinator, "fixture")

    @property
    def event(self) -> CalendarEvent | None:
        """The game on now, else the next game.

        Only games count here, so the calendar is "on" during a game and
        "off" otherwise. Byes still show in the calendar.
        """
        length = self.coordinator.game_length
        game = next_game(self.team_data.games, dt_util.now(), length)
        return _game_event(game, length, self.team_data.team) if game else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Everything between two moments, for the calendar page and cards."""
        return team_events(
            self.team_data, self.coordinator.game_length, start_date, end_date
        )
