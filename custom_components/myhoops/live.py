"""Follows a game's live score while it is being played.

The fixture coordinator (coordinator.py) knows when games are. This one asks
PlayHQ's live service for the score every 20 seconds, but only from shortly
before tip-off until a while after the game should have ended. The rest of
the time it makes no calls at all.

It asks less often when there is nothing to see yet (the game is not on the
live service until the scorer starts it), slows down step by step after
errors, and stops for the rest of the game if PlayHQ says we ask too often.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import MyHoopsError, MyHoopsRateLimited
from .coordinator import MyHoopsCoordinator
from .model import LIVE_FINAL, POLL_LIVE, Game, LiveGame, live_window_game, parse_live

_LOGGER = logging.getLogger(__name__)

# Outside a game: just look at the stored fixture once a minute (no network).
_IDLE = timedelta(minutes=1)
# In the window but the game is not on the live service yet.
_WAITING = timedelta(minutes=1)
# After 1, 2, 3+ errors in a row.
_BACKOFF = (timedelta(minutes=1), timedelta(minutes=2), timedelta(minutes=5))


class LiveCoordinator(DataUpdateCoordinator[LiveGame | None]):
    """Holds the live state of the team's current game (None when no game)."""

    def __init__(self, hass: HomeAssistant, fixture: MyHoopsCoordinator) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=fixture.entry,
            name=f"{fixture.entry.title} live",
            update_interval=_IDLE,
        )
        self.fixture = fixture
        # The fixture game being followed, for names and home/away.
        self.game: Game | None = None
        # Game ids whose final whistle has already prompted a fixture refresh.
        self._final_seen: set[str] = set()
        # Errors in a row, for the back-off.
        self._errors = 0
        # A game PlayHQ told us to stop asking about (rate limit).
        self._blocked_game: str | None = None

    async def _async_update_data(self) -> LiveGame | None:
        data = self.fixture.data
        game = (
            live_window_game(data.games, dt_util.now(), self.fixture.game_length)
            if data
            else None
        )
        if game is None:
            self.game = None
            self._errors = 0
            self._blocked_game = None
            self.update_interval = _IDLE
            return None

        # A different game from last time: forget the old score.
        previous = self.data if self.game and self.game.id == game.id else None
        self.game = game
        if self._blocked_game == game.id:
            # Rate limited earlier in this game: keep quiet until the next one.
            self.update_interval = _IDLE
            return previous

        try:
            live = parse_live(await self.fixture.client.live_game(game.id))
        except MyHoopsRateLimited as err:
            _LOGGER.warning(
                "PlayHQ asked us to slow down (%s); no more live scores for this game",
                err,
            )
            self._blocked_game = game.id
            self.update_interval = _IDLE
            return previous
        except (MyHoopsError, KeyError, TypeError, ValueError) as err:
            # Never fatal: keep the last score shown and try again later.
            self._errors += 1
            self.update_interval = _BACKOFF[min(self._errors, len(_BACKOFF)) - 1]
            _LOGGER.debug("No live score for game %s: %s", game.id, err)
            return previous

        self._errors = 0
        # Every 20 s once the game is on the live service; every minute before.
        self.update_interval = timedelta(seconds=POLL_LIVE) if live else _WAITING

        if live and live.state == LIVE_FINAL and game.id not in self._final_seen:
            # Over: ask the fixture for the official result straight away,
            # instead of waiting up to five minutes for its next check.
            self._final_seen.add(game.id)
            await self.fixture.async_request_refresh()
        return live or previous
