"""Setup dialog: follow a player by name, or pick a team from its club.

There is no sign-in: MyHoops shows public PlayHQ data. Each config entry
shows one team.

- Follow a player: type the player's name and pick them. The entry then
  shows whichever team that player is in, and moves to the new team by
  itself each season.
- Follow a team: find the club, then pick the season and the team. PlayHQ
  gives a team a new identity each season, so "Reconfigure" walks the steps
  again to switch the entry to the new season's team.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TENANTS, MyHoopsClient, MyHoopsError
from .const import (
    CONF_CALENDAR_FEED,
    CONF_CLUB_ID,
    CONF_CLUB_NAME,
    CONF_COMPETITION,
    CONF_COMPETITION_ID,
    CONF_FEED_TOKEN,
    CONF_GAME_MINUTES,
    CONF_ICLOUD,
    CONF_ICLOUD_CALENDAR,
    CONF_ICLOUD_PASSWORD,
    CONF_ICLOUD_SYNC,
    CONF_ICLOUD_USER,
    CONF_NEW_LINK,
    CONF_PLAYER_NAME,
    CONF_PROFILE_ID,
    CONF_TEAM_ID,
    CONF_TEAM_NAME,
    CONF_TENANT,
    DEFAULT_ICLOUD_CALENDAR,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from .cloudsync import CALENDAR, PASSWORD, USER, async_check_login
from .feed import base_url, feed_link, new_token
from .model import PlayerTeam, current_teams, parse_player_teams

# Field names used only inside the dialog.
_CLUB_SEARCH = "club_search"
_SEASON_ID = "season_id"
_FULL_NAME = "full_name"

# Seasons worth offering first: under way, or published and about to start.
_CURRENT = ("ACTIVE", "UPCOMING")


def _dropdown(choices: list[tuple[str, str]]) -> selector.SelectSelector:
    """A pick-one list from [(value, label)]."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=value, label=label)
                for value, label in choices
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


class MyHoopsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a team to follow."""

    VERSION = 1

    def __init__(self) -> None:
        # What the earlier steps found, kept for the later steps.
        self._tenant = ""
        self._clubs: list[dict[str, str]] = []
        self._club: dict[str, str] = {}
        self._seasons: list[dict[str, Any]] = []
        self._teams: list[dict[str, str]] = []
        self._players: list[dict[str, str]] = []
        self._player: dict[str, str] = {}
        self._player_teams: tuple[PlayerTeam, ...] = ()

    def _client(self) -> MyHoopsClient:
        return MyHoopsClient(async_get_clientsession(self.hass), self._tenant)

    def _tenant_field(self, defaults: dict[str, Any]) -> dict[Any, Any]:
        """The "state basketball body" dropdown, shared by both paths."""
        default = defaults.get(CONF_TENANT, self._tenant or next(iter(TENANTS)))
        return {
            vol.Required(CONF_TENANT, default=default): _dropdown(list(TENANTS.items()))
        }

    async def _save(self, unique_id: str, title: str, data: dict[str, Any]) -> ConfigFlowResult:
        """Last step of both paths: create the entry, or re-point an old one."""
        # One entry per team or player. Returns the entry already using this
        # id, if any.
        existing = await self.async_set_unique_id(unique_id)
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            if existing is not None and existing.entry_id != entry.entry_id:
                return self.async_abort(reason="already_configured")
            # Point the existing entry (and so its entities) at the new
            # choice. The entry's update listener then reloads it.
            self.hass.config_entries.async_update_entry(
                entry, unique_id=unique_id, title=title, data=data
            )
            return self.async_abort(reason="reconfigure_successful")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=title, data=data)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First screen: follow a player, or follow a team."""
        return self.async_show_menu(step_id="user", menu_options=["player", "club_search"])

    # ---- Follow a player --------------------------------------------------------

    async def async_step_player(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Type the player's full name."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._tenant = user_input[CONF_TENANT]
            try:
                self._players = await self._client().search_players(
                    user_input[_FULL_NAME].strip()
                )
            except (MyHoopsError, KeyError, TypeError):
                errors["base"] = "cannot_connect"
            else:
                if self._players:
                    return await self.async_step_profile()
                errors[_FULL_NAME] = "no_players"

        defaults = user_input or {}
        schema = vol.Schema(
            {
                **self._tenant_field(defaults),
                vol.Required(
                    _FULL_NAME, default=defaults.get(_FULL_NAME, vol.UNDEFINED)
                ): str,
            }
        )
        return self.async_show_form(step_id="player", data_schema=schema, errors=errors)

    async def async_step_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the right player from the search results."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._player = next(
                p for p in self._players if p["id"] == user_input[CONF_PROFILE_ID]
            )
            try:
                teams = parse_player_teams(
                    await self._client().player_teams(self._player["id"])
                )
            except (MyHoopsError, KeyError, TypeError):
                errors["base"] = "cannot_connect"
            else:
                self._player_teams = current_teams(teams)
                if len(self._player_teams) == 1:
                    # The usual case: one competition, nothing more to ask.
                    return await self._save_player(self._player_teams[0])
                if self._player_teams:
                    return await self.async_step_competition()
                errors["base"] = "no_player_teams"

        schema = vol.Schema(
            {
                vol.Required(CONF_PROFILE_ID): _dropdown(
                    [
                        # e.g. "Sam Lee (Wombats Basketball Club)"
                        (
                            player["id"],
                            f"{player['name']} ({player['club']})"
                            if player["club"]
                            else player["name"],
                        )
                        for player in self._players
                    ]
                )
            }
        )
        return self.async_show_form(step_id="profile", data_schema=schema, errors=errors)

    async def async_step_competition(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A player in several competitions: pick which one this entry shows."""
        if user_input is not None:
            team = next(t for t in self._player_teams if t.id == user_input[CONF_TEAM_ID])
            return await self._save_player(team)

        schema = vol.Schema(
            {
                vol.Required(CONF_TEAM_ID): _dropdown(
                    [
                        # e.g. "Junior Domestic - Wombats U12 G01 (Summer 2026/27)"
                        (team.id, f"{team.competition} - {team.name} ({team.season})")
                        for team in self._player_teams
                    ]
                )
            }
        )
        return self.async_show_form(
            step_id="competition",
            data_schema=schema,
            description_placeholders={"player": self._player["name"]},
        )

    async def _save_player(self, team: PlayerTeam) -> ConfigFlowResult:
        """Save an entry that follows a player in one competition."""
        # "Sam basketball": short, and it stays right when the team changes.
        first_name = self._player["name"].split(" ")[0] or self._player["name"]
        title = f"{first_name} basketball"
        data = {
            CONF_TENANT: self._tenant,
            CONF_PROFILE_ID: self._player["id"],
            CONF_PLAYER_NAME: title,
            CONF_COMPETITION_ID: team.competition_id,
            CONF_COMPETITION: team.competition,
            # The player's team right now; the coordinator keeps it current.
            CONF_TEAM_ID: team.id,
            CONF_TEAM_NAME: team.name,
        }
        # A player can have one entry per competition (e.g. domestic and rep).
        unique_id = f"player:{self._player['id']}:{team.competition_id}"
        return await self._save(unique_id, title, data)

    # ---- Follow a team ----------------------------------------------------------

    async def async_step_club_search(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which state body, and part of the club's name."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._tenant = user_input[CONF_TENANT]
            try:
                self._clubs = await self._client().search_clubs(
                    user_input[_CLUB_SEARCH].strip()
                )
            except (MyHoopsError, KeyError, TypeError):
                errors["base"] = "cannot_connect"
            else:
                if self._clubs:
                    return await self.async_step_club()
                errors[_CLUB_SEARCH] = "no_clubs"

        defaults = user_input or {}
        schema = vol.Schema(
            {
                **self._tenant_field(defaults),
                vol.Required(
                    _CLUB_SEARCH, default=defaults.get(_CLUB_SEARCH, vol.UNDEFINED)
                ): str,
            }
        )
        return self.async_show_form(
            step_id="club_search", data_schema=schema, errors=errors
        )

    async def async_step_club(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the club from the search results."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._club = next(c for c in self._clubs if c["id"] == user_input[CONF_CLUB_ID])
            try:
                seasons = await self._client().seasons(self._club["id"])
            except (MyHoopsError, KeyError, TypeError):
                errors["base"] = "cannot_connect"
            else:
                # Offer the current seasons; if the club has none (between
                # seasons), offer everything, newest first.
                current = [s for s in seasons if s["status"] in _CURRENT]
                self._seasons = current or seasons
                if self._seasons:
                    return await self.async_step_season()
                errors["base"] = "no_seasons"

        schema = vol.Schema(
            {
                vol.Required(CONF_CLUB_ID): _dropdown(
                    [(club["id"], club["name"]) for club in self._clubs]
                )
            }
        )
        return self.async_show_form(step_id="club", data_schema=schema, errors=errors)

    async def async_step_season(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the competition and season."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._teams = await self._client().teams(
                    self._club["id"], user_input[_SEASON_ID]
                )
            except (MyHoopsError, KeyError, TypeError):
                errors["base"] = "cannot_connect"
            else:
                if self._teams:
                    return await self.async_step_team()
                errors["base"] = "no_teams"

        schema = vol.Schema(
            {
                vol.Required(_SEASON_ID): _dropdown(
                    [
                        # e.g. "Junior Domestic - Summer 2026/27"
                        (season["id"], f"{season['competition']} - {season['name']}")
                        for season in self._seasons
                    ]
                )
            }
        )
        return self.async_show_form(
            step_id="season",
            data_schema=schema,
            errors=errors,
            description_placeholders={"club": self._club["name"]},
        )

    async def async_step_team(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the team, then save."""
        if user_input is not None:
            team = next(t for t in self._teams if t["id"] == user_input[CONF_TEAM_ID])
            data = {
                CONF_TENANT: self._tenant,
                CONF_CLUB_ID: self._club["id"],
                CONF_CLUB_NAME: self._club["name"],
                CONF_TEAM_ID: team["id"],
                CONF_TEAM_NAME: team["name"],
            }
            return await self._save(team["id"], team["name"], data)

        schema = vol.Schema(
            {
                vol.Required(CONF_TEAM_ID): _dropdown(
                    [
                        # e.g. "Redbacks U12 G01 (Saturday U12 Girls B)"
                        (
                            team["id"],
                            f"{team['name']} ({team['grade']})" if team["grade"] else team["name"],
                        )
                        for team in self._teams
                    ]
                )
            }
        )
        return self.async_show_form(step_id="team", data_schema=schema)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Switch this entry to another team or player."""
        # Start the same steps with the state body already chosen.
        self._tenant = self._get_reconfigure_entry().data[CONF_TENANT]
        return await self.async_step_user()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return MyHoopsOptionsFlow()


class MyHoopsOptionsFlow(OptionsFlow):
    """Change how long a game is taken to last, and the calendar link."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Game length, the calendar link and the iCloud calendar."""
        if user_input is not None:
            self._options = user_input
            if user_input[CONF_CALENDAR_FEED]:
                # Keep the current key (the link stays the same), or make one.
                # Off, the key is dropped, so an old link stops working.
                user_input[CONF_FEED_TOKEN] = (
                    self.config_entry.options.get(CONF_FEED_TOKEN) or new_token()
                )
            if user_input[CONF_ICLOUD_SYNC]:
                return await self.async_step_icloud()
            return await self._async_finish()

        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_GAME_MINUTES, default=current[CONF_GAME_MINUTES]
                ): vol.All(
                    selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=20,
                            max=180,
                            step=5,
                            mode=selector.NumberSelectorMode.BOX,
                            unit_of_measurement="minutes",
                        )
                    ),
                    vol.Coerce(int),
                ),
                # A private calendar link for Apple, Outlook or Google
                # (feed.py). The link is shown on the next page.
                vol.Required(
                    CONF_CALENDAR_FEED, default=current[CONF_CALENDAR_FEED]
                ): bool,
                # Write the games straight into the player's iCloud
                # (cloudsync.py). The Apple Account is asked for next.
                vol.Required(
                    CONF_ICLOUD_SYNC, default=current[CONF_ICLOUD_SYNC]
                ): bool,
            }
        )
        # The link is shown here too once the feed is on, so it is easy to
        # find again.
        token = self.config_entry.options.get(CONF_FEED_TOKEN)
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            description_placeholders={
                "link": f"Calendar link: `{feed_link(self.hass, token)}`" if token else ""
            },
        )

    async def _async_finish(self) -> ConfigFlowResult:
        """After the iCloud page: show the link, or save."""
        if self._options[CONF_CALENDAR_FEED]:
            return await self.async_step_feed()
        return self.async_create_entry(data=self._options)

    async def async_step_icloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The Apple Account, app-specific password and calendar name."""
        saved = self.config_entry.options.get(CONF_ICLOUD) or {}
        errors: dict[str, str] = {}
        if user_input is not None:
            user = user_input.get(CONF_ICLOUD_USER, "").strip()
            # A blank password keeps the saved one (it is never shown again).
            # Apple shows them as xxxx-xxxx-xxxx-xxxx; spaces are dropped.
            password = (
                user_input.get(CONF_ICLOUD_PASSWORD, "").replace(" ", "")
                or saved.get(PASSWORD, "")
            )
            calendar = user_input[CONF_ICLOUD_CALENDAR].strip() or DEFAULT_ICLOUD_CALENDAR
            if not user:
                errors[CONF_ICLOUD_USER] = "icloud_user_needed"
            elif not password:
                errors[CONF_ICLOUD_PASSWORD] = "icloud_password_needed"
            elif err := await async_check_login(self.hass, user, password):
                errors["base"] = err
            if not errors:
                self._options[CONF_ICLOUD] = {
                    USER: user,
                    PASSWORD: password,
                    CALENDAR: calendar,
                }
                return await self._async_finish()

        return self.async_show_form(
            step_id="icloud",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ICLOUD_USER,
                        description={"suggested_value": saved.get(USER, "")},
                    ): str,
                    vol.Optional(CONF_ICLOUD_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                    vol.Required(
                        CONF_ICLOUD_CALENDAR,
                        default=saved.get(CALENDAR, DEFAULT_ICLOUD_CALENDAR),
                    ): str,
                }
            ),
            description_placeholders={
                "name": self.config_entry.title,
                "saved": " A password is saved: leave it empty to keep it."
                if saved.get(PASSWORD)
                else "",
            },
            errors=errors,
        )

    async def async_step_feed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the calendar link; optionally replace it."""
        if user_input is not None:
            if not user_input.get(CONF_NEW_LINK):
                return self.async_create_entry(data=self._options)
            # New key: the link changes and the old one stops working.
            self._options[CONF_FEED_TOKEN] = new_token()

        _, from_anywhere = base_url(self.hass)
        return self.async_show_form(
            step_id="feed",
            data_schema=vol.Schema({vol.Optional(CONF_NEW_LINK, default=False): bool}),
            description_placeholders={
                "link": feed_link(self.hass, self._options[CONF_FEED_TOKEN]),
                "warning": ""
                if from_anywhere
                else "**This link only works on your home network.** Apple, "
                "Outlook and Google fetch the feed from the internet, so turn on "
                "Home Assistant Cloud remote access or set an external URL under "
                "Settings > System > Network first.",
            },
        )
