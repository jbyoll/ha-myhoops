"""Record what PlayHQ publishes about a team's game while it is being played.

MyHoops (the app) shows live scores, but nobody has looked at what PlayHQ's
public API returns mid-game. This asks the same two public questions the
integration asks (the team's fixture, and the current game's scoresheet) once
a minute and saves every reply, so the live fields can be read afterwards.

Needs only aiohttp (for importing the integration's queries). Read-only, no sign-in.

    python tools/live_capture.py <team-id> <until HH:MM> [out-dir] [tenant]
    e.g. python tools/live_capture.py 1bd28c8c 18:30

Each poll writes <out-dir>/<HHMMSS>-fixture.json and -game.json and prints a
one-line summary (game status and scores).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

# Reuse the integration's own queries so the capture matches what it asks.
# api.py needs only aiohttp (no Home Assistant).
# Load api.py by path: putting its folder on sys.path would let the
# integration's calendar.py shadow Python's own calendar module.
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("myhoops_api", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "myhoops", "api.py"))
api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(api)

TEAM_FIXTURE, GAME_SHEET = api._TEAM_FIXTURE, api._GAME_SHEET

# The public website's game-centre question: score, status and per-period
# (quarter/half) scores with each period's open/closed state. Captured too in
# case these fill in while the game is played.
GAME_VIEW = """
query gameView($gameId: ID!) {
  discoverGame(gameID: $gameId) {
    id
    status { name value }
    result {
      home { score statistics { count type { value } }
             periods { period { label value } type closureStatus statistics { count type { value } } } }
      away { score statistics { count type { value } }
             periods { period { label value } type closureStatus statistics { count type { value } } } }
    }
    round { grade { hasPeriodScores periods { shortName value } } }
  }
}
"""

URL = "https://api.playhq.com/graphql"
POLL_SECONDS = 60


def ask(tenant: str, operation: str, query: str, variables: dict) -> dict:
    """POST one GraphQL question to PlayHQ and return the whole reply (errors included)."""
    body = json.dumps({"operationName": operation, "query": query, "variables": variables}).encode()
    req = urllib.request.Request(URL, data=body, headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://www.playhq.com",
        "tenant": tenant,
        "User-Agent": "ha-myhoops live capture",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return {"http_error": err.code, "body": err.read().decode(errors="replace")[:2000]}
    except Exception as err:  # network down etc.: record it and keep going
        return {"error": f"{type(err).__name__}: {err}"}


def todays_game(fixture: dict) -> dict | None:
    """The team's game dated today (local), if any. LIVE_CAPTURE_DATE=YYYY-MM-DD overrides "today" for testing."""
    today = os.environ.get("LIVE_CAPTURE_DATE") or dt.date.today().isoformat()
    for rnd in (fixture.get("data") or {}).get("discoverTeamFixture") or []:
        for game in ((rnd.get("fixture") or {}).get("games")) or []:
            if any(str(d).startswith(today) for d in game.get("dates") or []):
                return game
    return None


def main() -> None:
    team_id, until = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else os.path.join(
        os.path.dirname(__file__), "..", "..", "ha-myhoops-live-capture", f"{dt.date.today()}-{team_id}")
    tenant = sys.argv[4] if len(sys.argv) > 4 else "basketball-victoria"
    os.makedirs(out, exist_ok=True)
    stop = dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(until))
    log = open(os.path.join(out, "summary.log"), "a", encoding="utf-8")

    while dt.datetime.now() <= stop:
        stamp = dt.datetime.now().strftime("%H%M%S")
        fixture = ask(tenant, "TeamFixture", TEAM_FIXTURE, {"teamID": team_id})
        json.dump(fixture, open(os.path.join(out, f"{stamp}-fixture.json"), "w", encoding="utf-8"), indent=1)
        game = todays_game(fixture)
        line = f"{stamp} no game today"
        if game:
            sheet = ask(tenant, "DiscoverGame", GAME_SHEET, {"gameID": game["id"]})
            json.dump(sheet, open(os.path.join(out, f"{stamp}-game.json"), "w", encoding="utf-8"), indent=1)
            view = ask(tenant, "gameView", GAME_VIEW, {"gameId": game["id"]})
            json.dump(view, open(os.path.join(out, f"{stamp}-view.json"), "w", encoding="utf-8"), indent=1)
            vg = ((view.get("data") or {}).get("discoverGame") or {})
            periods = sum(len(((vg.get("result") or {}).get(s) or {}).get("periods") or []) for s in ("home", "away"))
            res = game.get("result") or {}
            score = lambda side: ((res.get(side) or {}).get("score"))  # noqa: E731
            rows = sum(len((((sheet.get("data") or {}).get("discoverGame") or {}).get("statistics") or {}).get(s, {}).get("players") or [])
                       for s in ("home", "away")) if isinstance(sheet.get("data"), dict) else 0
            line = (f"{stamp} game {game['id']} status={(game.get('status') or {}).get('value')} "
                    f"home={score('home')} away={score('away')} scoresheet_rows={rows} "
                    f"view_status={(vg.get('status') or {}).get('value')} periods={periods}")
        print(line, flush=True)
        log.write(line + "\n"); log.flush()
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
