"""Small read-only client for the public PlayHQ data behind the MyHoops app.

MyHoops is PlayHQ's basketball app. PlayHQ has no documented public API for
ordinary people, so these are the same GraphQL calls the public PlayHQ
website makes when anyone looks up a club, a fixture or a ladder. No account
or sign-in is involved, and nothing here writes to PlayHQ.

Nothing in this file imports Home Assistant, so it can be unit-tested with a
fake session (see tests/test_api.py).
"""

from __future__ import annotations

from typing import Any

import aiohttp

# Fixtures, teams and ladders.
API_URL = "https://api.playhq.com/graphql"
# Looking a club up by name.
SEARCH_URL = "https://search.playhq.com/graphql"
# Live scores while a game is on: the "game centre" service the MyHoops app
# itself uses (seen in the app's own traffic, December 2026). It is public too,
# but wants the state body's short code ("bv") instead of its long name.
SPECTATOR_URL = "https://spectator.playhq.com/graphql"
TIMEOUT = aiohttp.ClientTimeout(total=30)

# The state bodies that run their competitions on PlayHQ (and so appear in
# MyHoops). The key is PlayHQ's "tenant": the first part of the address of any
# of that body's PlayHQ pages, e.g. playhq.com/basketball-victoria/...
TENANTS: dict[str, str] = {
    "basketball-victoria": "Basketball Victoria",
    "basketball-wa": "Basketball WA",
    "basketball-act": "Basketball ACT",
    "basketball-tasmania": "Basketball Tasmania",
}


class MyHoopsError(Exception):
    """Any problem reading from PlayHQ."""


class MyHoopsConnectionError(MyHoopsError):
    """PlayHQ could not be reached or did not answer properly."""


class MyHoopsNotFound(MyHoopsError):
    """PlayHQ no longer knows the team (for example it was withdrawn)."""


class MyHoopsRateLimited(MyHoopsConnectionError):
    """PlayHQ refused us for asking too often (HTTP 403 or 429).

    Seen in December 2026: after many quick questions every PlayHQ address
    answered 403 for about an hour. Asking again only makes it last longer.
    """


# ---- The questions we ask PlayHQ ---------------------------------------------
# Field names were checked against live PlayHQ replies in December 2026. PlayHQ
# can change them without notice; a change shows up as MyHoopsError.

_SEARCH = """
query Search($filter: SearchFilter!) {
  search(filter: $filter) {
    results { ... on Organisation { id routingCode name type } }
  }
}
"""

_SEASONS = """
query OrganisationCompetitions($organisationId: ID!) {
  discoverCompetitions(organisationID: $organisationId) {
    id
    name
    organisation { id name }
    seasons(organisationID: $organisationId) {
      id name startDate endDate status { value }
    }
  }
}
"""

_TEAMS = """
query Teams($filter: DiscoverTeamsFilter!) {
  discoverTeams(filter: $filter) { id name grade { id name } }
}
"""

# Finding a player by name, and the teams that player has been in. Both are
# public: they are what the PlayHQ website's own player search uses.
_PLAYER_SEARCH = """
query ProfileSearch($fullName: String!) {
  profileSearch(fullName: $fullName) {
    result { id firstName lastName lastInteractedOrganisation { id name } }
  }
}
"""

_PLAYER_TEAMS = """
query ProfileTeams($profileId: ID!) {
  publicProfileTeams(profileID: $profileId) {
    id
    name
    grade { id name }
    season {
      id name startDate status { value }
      competition { id name organisation { id name } }
    }
  }
}
"""

# A player's own numbers: games played, points and fouls, for their whole
# career and for each season and team. Also public.
_STAT = "count details { value }"
_PLAYER_STATS = (
    """
query PublicProfileStatistics($profileID: ID!) {
  publicProfileStatistics(profileID: $profileID) {
    careerStatistics { totalStatistics { STAT } }
    seasonStatistics {
      name
      statistics {
        teamStatistics {
          team { ... on DiscoverTeam { id name } ... on ProvisionalTeam { name } }
          totalStatistics { STAT }
        }
      }
    }
  }
}
"""
).replace("STAT", _STAT)

# One game's scoresheet: what each player on each side scored and fouled.
_SHEET = (
    "players { playerNumber "
    "player { ... on DiscoverParticipant { profile { id } } } "
    "statistics { count type { value } } }"
)
_GAME_SHEET = (
    """
query DiscoverGame($gameID: ID!) {
  discoverGame(gameID: $gameID) {
    id
    statistics { home { SHEET } away { SHEET } }
  }
}
"""
).replace("SHEET", _SHEET)

# One side of a game: a real team, or a placeholder such as "1st Pool A" that
# PlayHQ shows in finals before the teams are known.
_SIDE = "... on DiscoverTeam { id name } ... on ProvisionalTeam { name }"

_TEAM_FIXTURE = (
    """
query TeamFixture($teamID: ID!) {
  discoverTeam(teamID: $teamID) {
    id
    name
    grade { id name hideScores }
    organisation { id name }
    season {
      id name status { value }
      competition { id name organisation { id name } }
    }
  }
  discoverTeamFixture(teamID: $teamID) {
    id
    name
    isFinalsRound
    provisionalDate
    fixture {
      byes { id name }
      games {
        id
        dates
        status { name value }
        allocation {
          time
          timezone
          court {
            name
            venue { name address suburb state postcode latitude longitude }
          }
        }
        home { SIDE }
        away { SIDE }
        result {
          home { score outcome { name value } }
          away { score outcome { name value } }
        }
      }
    }
  }
}
"""
).replace("SIDE", _SIDE)

_LADDER = """
query GradeLadder($gradeID: ID!, $teamID: ID) {
  discoverGrade(gradeID: $gradeID) {
    id
    name
    ladder(filter: { teamID: $teamID }) {
      pool { id name }
      standings {
        team { id name }
        played won lost drawn byes forfeits
        competitionPoints pointsFor pointsAgainst percentage
      }
    }
  }
}
"""


# The state body's short code (e.g. "bv" for Basketball Victoria), which the
# live service wants in place of the long name.
_TENANT_LABEL = """
query TenantLabel {
  tenantConfiguration { label }
}
"""

# One game as it happens: status, break, game clock and the score so far, in
# total and per period (quarter or half). A slimmed-down copy of what the
# MyHoops app asks for on its game page.
_LIVE_SCORES = "statistics { type { value } count }"
# Each player's points and fouls so far, as the app's game page shows them.
_LIVE_PLAYERS = "players { playerNumber name profileID statistics { count type { value } } }"
_LIVE_GAME = (
    """
query LiveGame($id: ID!) {
  game(id: $id) {
    id
    status
    break
    updatedAt
    lastEventRecordedAt
    clock { period periodValue time status lastUpdatedAt overtimeSequenceNo }
    result {
      currentPeriod { value }
      home { SCORES periods(scope: BY_PERIOD) { period { value } SCORES } }
      away { SCORES periods(scope: BY_PERIOD) { period { value } SCORES } }
    }
    statistics { home { PLAYERS } away { PLAYERS } }
  }
}
"""
).replace("SCORES", _LIVE_SCORES).replace("PLAYERS", _LIVE_PLAYERS)


class MyHoopsClient:
    """Reads public PlayHQ data for one state body (tenant)."""

    def __init__(self, session: aiohttp.ClientSession, tenant: str) -> None:
        self._session = session
        self._tenant = tenant
        # Looked up once, the first time live scores are wanted.
        self._label: str | None = None
        # PlayHQ answers "not found" unless the request names the tenant and
        # says it comes from the PlayHQ website (checked December 2026).
        self._headers = {
            "Accept": "application/json",
            "Origin": "https://www.playhq.com",
            "tenant": tenant,
            "User-Agent": "ha-myhoops (Home Assistant integration)",
        }

    async def _ask(
        self,
        url: str,
        operation: str,
        query: str,
        variables: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Send one question and return the "data" part of PlayHQ's answer.

        headers, if given, replace the usual ones (the live service wants
        the tenant's short code rather than its name).
        """
        body = {"operationName": operation, "query": query, "variables": variables}
        try:
            async with self._session.post(
                url, json=body, headers=headers or self._headers, timeout=TIMEOUT
            ) as resp:
                status = resp.status
                try:
                    # content_type=None: accept JSON whatever header is sent.
                    reply = await resp.json(content_type=None)
                except ValueError:  # the reply was not JSON
                    reply = None
        except (TimeoutError, aiohttp.ClientError) as err:
            raise MyHoopsConnectionError(f"{operation}: {type(err).__name__}") from err

        if status in (403, 429):
            raise MyHoopsRateLimited(f"{operation}: HTTP {status}")
        if not isinstance(reply, dict):
            raise MyHoopsConnectionError(f"{operation}: HTTP {status}, not a PlayHQ reply")
        # PlayHQ reports a refused question in "errors", with or without an
        # HTTP error status. Never treat such a reply as real data.
        errors = reply.get("errors")
        if errors:
            first = errors[0] if isinstance(errors, list) else errors
            message = first.get("message") if isinstance(first, dict) else first
            raise MyHoopsError(f"{operation}: {message}")
        if status >= 400:
            raise MyHoopsConnectionError(f"{operation}: HTTP {status}")
        data = reply.get("data")
        if not isinstance(data, dict):
            raise MyHoopsError(f"{operation}: PlayHQ sent no data")
        return data

    async def search_clubs(self, text: str) -> list[dict[str, str]]:
        """Find clubs and associations by name.

        Returns [{"id", "name", "type"}]. The id is PlayHQ's short 8-character
        code, which is what every other call wants (not the long id).
        """
        data = await self._ask(
            SEARCH_URL,
            "Search",
            _SEARCH,
            {
                "filter": {
                    "meta": {"limit": 25, "page": 1},
                    "organisation": {
                        "query": text,
                        "types": ["CLUB", "ASSOCIATION"],
                        "tenantSlug": self._tenant,
                    },
                }
            },
        )
        results = (data.get("search") or {}).get("results") or []
        return [
            {
                "id": row["routingCode"],
                "name": row["name"],
                "type": row.get("type") or "",
            }
            for row in results
            # Rows of any other kind come back as empty objects: skip them.
            if row.get("routingCode") and row.get("name")
        ]

    async def seasons(self, organisation_id: str) -> list[dict[str, Any]]:
        """Every season of every competition a club plays in, newest first.

        Returns [{"id", "name", "competition", "status", "start", "end"}],
        where status is PlayHQ's value such as ACTIVE, UPCOMING or COMPLETED.
        """
        data = await self._ask(
            API_URL,
            "OrganisationCompetitions",
            _SEASONS,
            {"organisationId": organisation_id},
        )
        found = []
        for competition in data.get("discoverCompetitions") or []:
            for season in competition.get("seasons") or []:
                found.append(
                    {
                        "id": season["id"],
                        "name": season.get("name") or "",
                        "competition": competition.get("name") or "",
                        "status": (season.get("status") or {}).get("value") or "",
                        "start": season.get("startDate") or "",
                        "end": season.get("endDate") or "",
                    }
                )
        # Dates are text like "2026-10-06", which sorts correctly as text.
        found.sort(key=lambda season: season["start"], reverse=True)
        return found

    async def teams(self, organisation_id: str, season_id: str) -> list[dict[str, str]]:
        """A club's teams in one season: [{"id", "name", "grade"}]."""
        data = await self._ask(
            API_URL,
            "Teams",
            _TEAMS,
            {"filter": {"seasonID": season_id, "organisationID": organisation_id}},
        )
        return [
            {
                "id": team["id"],
                "name": team.get("name") or "",
                "grade": (team.get("grade") or {}).get("name") or "",
            }
            for team in data.get("discoverTeams") or []
        ]

    async def search_players(self, full_name: str) -> list[dict[str, str]]:
        """Find players by full name: [{"id", "name", "club"}].

        The id is the player's PlayHQ profile id. "club" is the club the
        player was last seen with, which helps tell namesakes apart.
        """
        data = await self._ask(
            API_URL, "ProfileSearch", _PLAYER_SEARCH, {"fullName": full_name}
        )
        results = (data.get("profileSearch") or {}).get("result") or []
        return [
            {
                "id": row["id"],
                "name": " ".join(
                    part for part in (row.get("firstName"), row.get("lastName")) if part
                ),
                "club": (row.get("lastInteractedOrganisation") or {}).get("name") or "",
            }
            for row in results
            if row.get("id")
        ]

    async def player_teams(self, profile_id: str) -> list[dict[str, Any]]:
        """Every team a player has been in, as PlayHQ sends them.

        model.parse_player_teams tidies these. An unknown or hidden player is
        answered with "null", which is returned here as an empty list.
        """
        data = await self._ask(
            API_URL, "ProfileTeams", _PLAYER_TEAMS, {"profileId": profile_id}
        )
        teams = data.get("publicProfileTeams")
        return teams if isinstance(teams, list) else []

    async def player_statistics(self, profile_id: str) -> dict[str, Any]:
        """A player's career and per-team statistics, as PlayHQ sends them.

        model.parse_player_stats tidies these. An unknown or hidden player is
        answered with "null", which is returned here as an empty dict.
        """
        data = await self._ask(
            API_URL, "PublicProfileStatistics", _PLAYER_STATS, {"profileID": profile_id}
        )
        stats = data.get("publicProfileStatistics")
        return stats if isinstance(stats, dict) else {}

    async def game_scoresheet(self, game_id: str) -> dict[str, Any]:
        """One game's per-player scoresheet, as PlayHQ sends it.

        model.parse_game_stats picks one player's line out of it. A game with
        no scoresheet is returned as an empty dict.
        """
        data = await self._ask(API_URL, "DiscoverGame", _GAME_SHEET, {"gameID": game_id})
        game = data.get("discoverGame")
        return game if isinstance(game, dict) else {}

    async def team_fixture(self, team_id: str) -> tuple[dict[str, Any], list[dict]]:
        """Return (team details, rounds) exactly as PlayHQ sends them.

        model.parse_team and model.parse_fixture turn these into tidy objects.
        """
        data = await self._ask(API_URL, "TeamFixture", _TEAM_FIXTURE, {"teamID": team_id})
        team = data.get("discoverTeam")
        # An unknown team id is answered with "null" and no rounds.
        if not isinstance(team, dict):
            raise MyHoopsNotFound(f"PlayHQ does not list team {team_id}")
        rounds = data.get("discoverTeamFixture")
        # Fail loudly: a malformed reply must not look like "no games".
        if not isinstance(rounds, list):
            raise MyHoopsError("PlayHQ sent an unexpected fixture")
        return team, rounds

    async def tenant_label(self) -> str:
        """The state body's short code, e.g. "bv"; asked once, then remembered."""
        if self._label is None:
            data = await self._ask(API_URL, "TenantLabel", _TENANT_LABEL, {})
            label = (data.get("tenantConfiguration") or {}).get("label")
            if not isinstance(label, str) or not label:
                raise MyHoopsError("PlayHQ sent no short code for the state body")
            self._label = label
        return self._label

    async def live_game(self, game_id: str) -> dict[str, Any]:
        """One game's live status, clock and score, as PlayHQ sends them.

        model.parse_live tidies this. A game the live service does not know
        is returned as an empty dict. That is normal before tip-off: a game
        only appears there once the scorer starts it on the electronic
        scoresheet, and a game scored on paper never appears at all.
        """
        label = await self.tenant_label()
        # Exactly the headers the MyHoops app sends to this service.
        headers = {
            **self._headers,
            "tenant": label,
            "x-phq-tenant": label,
        }
        try:
            data = await self._ask(
                SPECTATOR_URL, "LiveGame", _LIVE_GAME, {"id": game_id}, headers
            )
        except MyHoopsConnectionError:
            raise
        except MyHoopsError as err:
            # Seen December 2026, before tip-off: "game could not be found
            # or was not electronically scored".
            if "could not be found" in str(err) or "not electronically scored" in str(err):
                return {}
            raise
        game = data.get("game")
        return game if isinstance(game, dict) else {}

    async def ladder(self, grade_id: str, team_id: str) -> dict[str, Any]:
        """Return the grade with its ladder(s), as PlayHQ sends it."""
        data = await self._ask(
            API_URL, "GradeLadder", _LADDER, {"gradeID": grade_id, "teamID": team_id}
        )
        grade = data.get("discoverGrade")
        if not isinstance(grade, dict):
            raise MyHoopsError("PlayHQ sent no ladder for this grade")
        return grade
