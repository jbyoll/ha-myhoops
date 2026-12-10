"""Try api.py and model.py against the real PlayHQ site (no Home Assistant).

Walks the same path as the setup dialog: find a club, pick its current
season, pick a team, then print that team's fixture, results and ladder.

Usage:
    python tools/live_check.py "club name" [team-name-part] [tenant]
e.g. python tools/live_check.py "Wombats" "U12 G01"

Needs only aiohttp. Reads public data; nothing is written anywhere.
"""

import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp

# api.py and model.py have no Home Assistant imports: load them directly.
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "myhoops"))
import api
import model

LENGTH = timedelta(minutes=50)


async def main() -> None:
    club_text = sys.argv[1]
    team_text = sys.argv[2].lower() if len(sys.argv) > 2 else ""
    tenant = sys.argv[3] if len(sys.argv) > 3 else "basketball-victoria"

    async with aiohttp.ClientSession() as session:
        client = api.MyHoopsClient(session, tenant)

        clubs = await client.search_clubs(club_text)
        print("Search results:", [(c["name"], c["type"], c["id"]) for c in clubs])
        club = clubs[0]

        seasons = await client.seasons(club["id"])
        current = [s for s in seasons if s["status"] in ("ACTIVE", "UPCOMING")]
        print(f"{len(seasons)} seasons, current:",
              [(s["competition"], s["name"], s["status"]) for s in current])
        season = current[0]

        teams = await client.teams(club["id"], season["id"])
        print(f"{len(teams)} teams in {season['competition']} {season['name']}")
        team = next(t for t in teams if team_text in t["name"].lower())
        print("Team:", team)

        raw_team, rounds = await client.team_fixture(team["id"])
        info = model.parse_team(raw_team)
        print(info)
        games, byes = model.parse_fixture(rounds, info.id, ZoneInfo("Australia/Melbourne"))
        for game in games:
            print(f"  {game.round:10} {game.start or game.day}  {game.title}"
                  f"  [{game.status}]  {game.result_text or ''}  @ {game.location}")
        print("Byes:", [(b.round, str(b.day)) for b in byes])

        now = datetime.now(ZoneInfo("Australia/Melbourne"))
        print("Next game:", model.next_game(games, now, LENGTH))
        print("Last result:", model.last_result(games))
        print("Record:", model.season_record(games))
        print("Poll seconds:", model.poll_seconds(games, now, LENGTH))

        ladder = model.parse_ladder(await client.ladder(info.grade_id, info.id), info.id)
        for row in ladder:
            mark = "*" if row.team_id == info.id else " "
            print(f" {mark}{row.position:2} {row.team:30} P{row.played} W{row.won} "
                  f"L{row.lost} pts {row.points} {row.percentage}%")

        # What PlayHQ says for a team that does not exist.
        try:
            await client.team_fixture("nope1234")
        except api.MyHoopsNotFound as err:
            print("Unknown team ->", err)


asyncio.run(main())
