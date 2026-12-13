"""Tests for api.py against a fake PlayHQ (no network)."""

import sys
import unittest
from pathlib import Path

import aiohttp

# api.py has no Home Assistant imports, so load it straight from its folder.
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "myhoops"))
sys.path.insert(0, str(Path(__file__).parent))
import api
import sample


class FakeReply:
    """What `async with session.post(...)` hands back."""

    def __init__(self, status, body):
        self.status, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self, content_type=None):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


class FakePlayHQ:
    """A pretend PlayHQ with one club, one season and one team.

    Like the real site it answers 404 with an empty body unless the request
    names a tenant and says it comes from the PlayHQ website.
    """

    def __init__(self):
        self.calls = []            # (url, operation, variables) of every request
        self.raise_error = None    # an exception to raise instead of answering
        self.override = None       # (status, body) to answer with instead

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append((url, json["operationName"], json["variables"]))
        if self.raise_error:
            raise self.raise_error
        if self.override:
            return FakeReply(*self.override)
        headers = headers or {}
        if headers.get("Origin") != "https://www.playhq.com" or not headers.get("tenant"):
            return FakeReply(404, None)
        # The live service only answers to the state body's short code.
        if url == api.SPECTATOR_URL and (
            headers.get("tenant") != "bv" or headers.get("x-phq-tenant") != "bv"
        ):
            return FakeReply(200, {"errors": [{"message": "Unknown tenant"}], "data": None})
        return FakeReply(200, {"data": self._answer(json["operationName"], json["variables"])})

    def _answer(self, operation, variables):
        if operation == "Search":
            wanted = variables["filter"]["organisation"]["query"].lower()
            clubs = [
                {"id": "11111111-aaaa-bbbb-cccc-000000000001", "routingCode": "club0001",
                 "name": "Wombats Basketball Club", "type": "CLUB"},
                {"id": "11111111-aaaa-bbbb-cccc-000000000002", "routingCode": "assoc001",
                 "name": "Exampleton Basketball", "type": "ASSOCIATION"},
                {},  # a result of another kind comes back empty
            ]
            return {"search": {"results": [
                c for c in clubs if not c or wanted in c["name"].lower()
            ]}}
        if operation == "OrganisationCompetitions":
            return {"discoverCompetitions": [{
                "id": "comp0001",
                "name": "Junior Domestic",
                "organisation": {"id": "assoc001", "name": "Exampleton Basketball"},
                "seasons": [
                    {"id": "seas0000", "name": "Winter 2026", "startDate": "2026-04-21",
                     "endDate": "2026-09-19", "status": {"value": "COMPLETED"}},
                    {"id": "seas0001", "name": "Summer 2026/27", "startDate": "2026-10-06",
                     "endDate": "2027-03-24", "status": {"value": "ACTIVE"}},
                ],
            }]}
        if operation == "Teams":
            if variables["filter"]["seasonID"] != "seas0001":
                return {"discoverTeams": []}
            return {"discoverTeams": [
                {"id": sample.US, "name": "Wombats U12 G01",
                 "grade": {"id": sample.GRADE, "name": "Saturday U12 Girls B"}},
                {"id": "team0009", "name": "Wombats U10 G01", "grade": None},
            ]}
        if operation == "TeamFixture":
            if variables["teamID"] != sample.US:
                return {"discoverTeam": None, "discoverTeamFixture": []}
            return {"discoverTeam": sample.TEAM, "discoverTeamFixture": sample.ROUNDS}
        if operation == "ProfileSearch":
            if variables["fullName"].lower() != "sam lee":
                return {"profileSearch": {"result": []}}
            return {"profileSearch": {"result": [
                {"id": sample.PROFILE, "firstName": "Sam", "lastName": "Lee",
                 "lastInteractedOrganisation": {"id": "club0001",
                                                "name": "Wombats Basketball Club"}},
                {"id": "99999999-0000-0000-0000-000000000000", "firstName": "Sam",
                 "lastName": "Lee", "lastInteractedOrganisation": None},
            ]}}
        if operation == "ProfileTeams":
            if variables["profileId"] != sample.PROFILE:
                return {"publicProfileTeams": None}
            return {"publicProfileTeams": sample.PLAYER_TEAMS}
        if operation == "PublicProfileStatistics":
            if variables["profileID"] != sample.PROFILE:
                return {"publicProfileStatistics": None}
            return {"publicProfileStatistics": sample.PLAYER_STATS}
        if operation == "DiscoverGame":
            if variables["gameID"] != "g2":
                return {"discoverGame": None}
            return {"discoverGame": sample.SCORESHEET}
        if operation == "GradeLadder":
            return {"discoverGrade": sample.LADDER}
        if operation == "TenantLabel":
            return {"tenantConfiguration": {"label": "bv"}}
        if operation == "LiveGame":
            return {"game": sample.LIVE_FINAL if variables["id"] == "g9" else None}
        raise AssertionError(operation)


class ClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.site = FakePlayHQ()
        self.client = api.MyHoopsClient(self.site, "basketball-victoria")

    async def test_search_returns_short_codes_and_skips_empty_rows(self):
        clubs = await self.client.search_clubs("wombats")
        self.assertEqual(clubs, [
            {"id": "club0001", "name": "Wombats Basketball Club", "type": "CLUB"}
        ])
        url, _, variables = self.site.calls[0]
        self.assertEqual(url, api.SEARCH_URL)
        # The search is limited to the chosen state body.
        self.assertEqual(variables["filter"]["organisation"]["tenantSlug"], "basketball-victoria")

    async def test_search_with_no_match(self):
        self.assertEqual(await self.client.search_clubs("zzz"), [])

    async def test_seasons_are_flattened_newest_first(self):
        seasons = await self.client.seasons("club0001")
        self.assertEqual([s["name"] for s in seasons], ["Summer 2026/27", "Winter 2026"])
        self.assertEqual(seasons[0], {
            "id": "seas0001", "name": "Summer 2026/27", "competition": "Junior Domestic",
            "status": "ACTIVE", "start": "2026-10-06", "end": "2027-03-24",
        })
        self.assertEqual(self.site.calls[0][2], {"organisationId": "club0001"})

    async def test_teams_in_a_season(self):
        teams = await self.client.teams("club0001", "seas0001")
        self.assertEqual(teams, [
            {"id": sample.US, "name": "Wombats U12 G01", "grade": "Saturday U12 Girls B"},
            {"id": "team0009", "name": "Wombats U10 G01", "grade": ""},
        ])
        self.assertEqual(await self.client.teams("club0001", "seas0000"), [])

    async def test_team_fixture_and_ladder(self):
        team, rounds = await self.client.team_fixture(sample.US)
        self.assertEqual(team["name"], "Wombats U12 G01")
        self.assertEqual(len(rounds), len(sample.ROUNDS))
        grade = await self.client.ladder(sample.GRADE, sample.US)
        self.assertEqual(len(grade["ladder"][0]["standings"]), 3)
        self.assertEqual(self.site.calls[1][2], {"gradeID": sample.GRADE, "teamID": sample.US})
        self.assertEqual(self.site.calls[0][0], api.API_URL)

    async def test_player_search(self):
        players = await self.client.search_players("Sam Lee")
        self.assertEqual(players, [
            {"id": sample.PROFILE, "name": "Sam Lee", "club": "Wombats Basketball Club"},
            {"id": "99999999-0000-0000-0000-000000000000", "name": "Sam Lee", "club": ""},
        ])
        self.assertEqual(self.site.calls[0], (api.API_URL, "ProfileSearch", {"fullName": "Sam Lee"}))
        self.assertEqual(await self.client.search_players("Nobody Here"), [])

    async def test_player_teams(self):
        teams = await self.client.player_teams(sample.PROFILE)
        self.assertEqual(len(teams), 3)
        # A hidden or unknown player comes back as "null": no teams.
        self.assertEqual(await self.client.player_teams("unknown"), [])

    async def test_player_statistics(self):
        stats = await self.client.player_statistics(sample.PROFILE)
        self.assertEqual(len(stats["seasonStatistics"]), 2)
        # A hidden or unknown player comes back as "null": nothing to show.
        self.assertEqual(await self.client.player_statistics("unknown"), {})

    async def test_game_scoresheet(self):
        sheet = await self.client.game_scoresheet("g2")
        self.assertEqual(len(sheet["statistics"]["home"]["players"]), 2)
        self.assertEqual(self.site.calls[0][1:], ("DiscoverGame", {"gameID": "g2"}))
        self.assertEqual(await self.client.game_scoresheet("nope"), {})

    async def test_live_game_uses_the_short_tenant_code(self):
        game = await self.client.live_game("g9")
        self.assertEqual(game["status"], "FINAL")
        # The short code is looked up on the main API, then the live service asked.
        self.assertEqual([c[:2] for c in self.site.calls], [
            (api.API_URL, "TenantLabel"), (api.SPECTATOR_URL, "LiveGame"),
        ])

    async def test_short_tenant_code_is_asked_only_once(self):
        await self.client.live_game("g9")
        await self.client.live_game("g9")
        asked = [c[1] for c in self.site.calls]
        self.assertEqual(asked.count("TenantLabel"), 1)
        self.assertEqual(asked.count("LiveGame"), 2)

    async def test_live_game_the_service_does_not_know(self):
        self.assertEqual(await self.client.live_game("nope"), {})

    async def test_game_not_yet_on_the_live_service(self):
        # The real reply before tip-off (December 2026).
        await self.client.tenant_label()
        self.site.override = (200, {"errors": [{"message":
            "game could not be found or was not electronically scored"}], "data": None})
        self.assertEqual(await self.client.live_game("343fd399"), {})

    async def test_other_live_errors_are_still_errors(self):
        await self.client.tenant_label()
        self.site.override = (200, {"errors": [{"message": "Cannot query field"}], "data": None})
        with self.assertRaises(api.MyHoopsError):
            await self.client.live_game("g9")

    async def test_asking_too_often(self):
        for status in (403, 429):
            self.site.override = (status, None)
            with self.assertRaises(api.MyHoopsRateLimited):
                await self.client.team_fixture(sample.US)

    async def test_unknown_team(self):
        with self.assertRaises(api.MyHoopsNotFound):
            await self.client.team_fixture("gone0000")

    async def test_refused_question_is_an_error_even_with_http_200(self):
        self.site.override = (200, {"errors": [{"message": "Cannot query field"}], "data": None})
        with self.assertRaises(api.MyHoopsError) as caught:
            await self.client.team_fixture(sample.US)
        self.assertIn("Cannot query field", str(caught.exception))
        self.assertNotIsInstance(caught.exception, api.MyHoopsConnectionError)

    async def test_refused_question_with_http_400(self):
        self.site.override = (400, {"errors": [{"message": "Bad field"}]})
        with self.assertRaises(api.MyHoopsError) as caught:
            await self.client.seasons("club0001")
        self.assertIn("Bad field", str(caught.exception))

    async def test_site_down(self):
        # An empty 404 is what PlayHQ sends when it does not like the request.
        self.site.override = (404, None)
        with self.assertRaises(api.MyHoopsConnectionError):
            await self.client.search_clubs("wombats")
        self.site.override = (503, {})
        with self.assertRaises(api.MyHoopsConnectionError):
            await self.client.search_clubs("wombats")
        self.site.override = None
        self.site.raise_error = aiohttp.ClientConnectionError("no route")
        with self.assertRaises(api.MyHoopsConnectionError):
            await self.client.search_clubs("wombats")
        self.site.raise_error = TimeoutError()
        with self.assertRaises(api.MyHoopsConnectionError):
            await self.client.search_clubs("wombats")

    async def test_reply_without_data(self):
        self.site.override = (200, {"data": None})
        with self.assertRaises(api.MyHoopsError):
            await self.client.teams("club0001", "seas0001")

    async def test_malformed_fixture_is_not_mistaken_for_no_games(self):
        self.site.override = (200, {"data": {"discoverTeam": sample.TEAM,
                                             "discoverTeamFixture": None}})
        with self.assertRaises(api.MyHoopsError):
            await self.client.team_fixture(sample.US)

    async def test_missing_ladder(self):
        self.site.override = (200, {"data": {"discoverGrade": None}})
        with self.assertRaises(api.MyHoopsError):
            await self.client.ladder(sample.GRADE, sample.US)


if __name__ == "__main__":
    unittest.main()
