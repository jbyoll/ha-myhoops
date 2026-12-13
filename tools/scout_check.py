"""Print the scouting report for a team's next opponent (no Home Assistant).

Usage:
    python tools/scout_check.py <team-id> [tenant]

The team id is the 8-character code at the end of the team's PlayHQ page
address. Needs only aiohttp. Reads public data; nothing is written anywhere.
"""

import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "myhoops"))
import api
import model

ZONE = ZoneInfo("Australia/Melbourne")
LENGTH = timedelta(minutes=50)


async def main() -> None:
    team_id = sys.argv[1]
    tenant = sys.argv[2] if len(sys.argv) > 2 else "basketball-victoria"
    # trust_env: use HTTPS_PROXY and friends when they are set.
    async with aiohttp.ClientSession(trust_env=True) as session:
        client = api.MyHoopsClient(session, tenant)
        raw_team, rounds = await client.team_fixture(team_id)
        team = model.parse_team(raw_team)
        ours, _ = model.parse_fixture(rounds, team.id, ZONE)
        game = model.next_game(ours, datetime.now(ZONE), LENGTH)
        if game is None or not game.opponent_id:
            print(f"{team.name}: no next opponent to scout.")
            return
        _, their_rounds = await client.team_fixture(game.opponent_id)
        theirs, _ = model.parse_fixture(their_rounds, game.opponent_id, ZONE)
        sheets = {}
        for g in theirs:
            if g.played:
                raw = await client.game_scoresheet(g.id)
                sheets[g.id] = model.parse_sheet_side(raw, "home" if g.is_home else "away")
        s = model.build_scouting(game.opponent, game.opponent_id, theirs, sheets, ours, team.id)

        print(f"{team.grade}: next opponent {s.opponent} ({game.round})")
        print(f"Played {s.games_played}, scoresheets with players: {s.games_scouted}\n")
        for line in s.insights:
            print(" -", line)
        print(f"\n  {'#':>4} {'G':>3} {'Pts/g':>6} {'Share':>6} {'Fls/g':>6} {'4+F':>4} {'Out':>4} {'FT':>3} {'2s':>3} {'3s':>3}")
        for p in s.players:
            print(f"  {p.number:>4} {p.games:>3} {p.points_per_game:>6} {round(p.share * 100):>5}% "
                  f"{p.fouls_per_game:>6} {p.foul_trouble:>4} {p.fouled_out:>4} "
                  f"{p.free_throws:>3} {p.two_pointers:>3} {p.three_pointers:>3}")


asyncio.run(main())
