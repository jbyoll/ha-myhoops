"""Constants and option defaults for the MyHoops integration."""

from __future__ import annotations

from typing import Any

DOMAIN = "myhoops"

# ---- What a config entry stores (one entry = one team) -----------------------
CONF_TENANT = "tenant"          # state body, e.g. "basketball-victoria"
CONF_CLUB_ID = "club_id"        # PlayHQ's short code for the club
CONF_CLUB_NAME = "club_name"
CONF_TEAM_ID = "team_id"        # PlayHQ's short code for the team (per season)
CONF_TEAM_NAME = "team_name"

# Only on entries that follow a player rather than a fixed team. The team
# fields above then hold the player's current team and are updated by the
# coordinator when a new season starts.
CONF_PROFILE_ID = "profile_id"          # the player's PlayHQ profile id
CONF_PLAYER_NAME = "player_name"
CONF_COMPETITION_ID = "competition_id"  # which competition to follow them in
CONF_COMPETITION = "competition"        # its name, e.g. "Junior Domestic"

# ---- Options (Configure dialog) ----------------------------------------------
# PlayHQ gives a start time but no end time, so the calendar needs to be told
# how long a game takes.
CONF_GAME_MINUTES = "game_minutes"
CONF_CALENDAR_FEED = "calendar_feed"  # private .ics link (feed.py)
CONF_FEED_TOKEN = "feed_token"        # its random key; not a form field
CONF_NEW_LINK = "new_link"            # form-only tick box: replace the key

DEFAULT_OPTIONS: dict[str, Any] = {
    # Junior domestic games are usually fixtured in 45 to 50 minute slots.
    CONF_GAME_MINUTES: 50,
    # Off until turned on: the link shows where a child plays each week.
    CONF_CALENDAR_FEED: False,
}

# Where the setup dialog sends people to look at the public fixture.
PLAYHQ_URL = "https://www.playhq.com"
