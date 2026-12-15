"""Made-up PlayHQ replies for the tests.

The shapes match real replies (checked December 2026) but every club, team,
venue and id is invented.
"""

US = "team0001"      # the team being followed
GRADE = "grade001"


def side(team_id, name):
    """A real team on one side of a game."""
    return {"id": team_id, "name": name}


def game(game_id, day, clock, home, away, status="UPCOMING", scores=None, venue=True):
    """One game the way PlayHQ sends it.

    scores is (home score, away score) for a finished game. venue=False gives
    a game that has a date but no time or court yet.
    """
    result = None
    if scores:
        home_score, away_score = scores
        home_won = home_score > away_score
        result = {
            "home": {
                "score": home_score,
                "outcome": {"name": "Win" if home_won else "Loss",
                            "value": "WON" if home_won else "LOST"},
            },
            "away": {
                "score": away_score,
                "outcome": {"name": "Loss" if home_won else "Win",
                            "value": "LOST" if home_won else "WON"},
            },
        }
    allocation = None
    if venue:
        allocation = {
            "time": clock,
            "timezone": "Australia/Melbourne",
            "court": {
                "name": "Court 5",
                "venue": {
                    "name": "Northside Stadium",
                    "address": "1 Hoop Street",
                    "suburb": "Exampleton",
                    "state": "VIC",
                    "postcode": "3999",
                    "latitude": "-37.5000",
                    "longitude": "145.2500",
                },
            },
        }
    return {
        "id": game_id,
        "dates": [day],
        "status": {"name": status.capitalize(), "value": status},
        "allocation": allocation,
        "home": home,
        "away": away,
        "result": result,
    }


def round_(name, day, games=(), byes=(), finals=False):
    return {
        "id": "r-" + name,
        "name": name,
        "isFinalsRound": finals,
        "provisionalDate": day,
        "fixture": {"byes": list(byes), "games": list(games)},
    }


WOMBATS = side(US, "Wombats U12 G01")
EMUS = side("team0002", "Emus U12 G03")
QUOLLS = side("team0003", "Quolls U12 G02")

TEAM = {
    "id": US,
    "name": "Wombats U12 G01",
    "grade": {"id": GRADE, "name": "Saturday U12 Girls B", "hideScores": False},
    "organisation": {"id": "club0001", "name": "Wombats Basketball Club"},
    "season": {
        "id": "seas0001",
        "name": "Summer 2026/27",
        "status": {"value": "ACTIVE"},
        "competition": {
            "id": "comp0001",
            "name": "Junior Domestic",
            "organisation": {"id": "assoc001", "name": "Exampleton Basketball"},
        },
    },
}

# A season in miniature: two results, a bye, a game this Saturday, a game
# with no time yet, and a final against a team not known yet.
ROUNDS = [
    round_("Round 1", "2026-11-28",
           [game("g1", "2026-11-28", "14:40:00", EMUS, WOMBATS, "FINAL", (13, 41))]),
    round_("Round 2", "2026-12-05",
           [game("g2", "2026-12-05", "15:30:00", WOMBATS, QUOLLS, "FINAL", (26, 30))]),
    round_("Round 3", "2026-12-12",
           [game("g3", "2026-12-12", "15:30:00", WOMBATS, EMUS)]),
    round_("Round 4", "2026-12-19", byes=[WOMBATS]),
    round_("Round 5", "2027-01-30",
           [game("g5", "2027-01-30", None, QUOLLS, WOMBATS, venue=False)]),
    round_("Grand Final", "2027-03-20",
           [game("g9", "2027-03-20", "10:00:00", {"name": "1st"}, {"name": "2nd"})],
           finals=True),
]


def standing(team, played, won, lost, points, pf, pa, pct):
    return {
        "team": team, "played": played, "won": won, "lost": lost, "drawn": 0,
        "byes": 0, "forfeits": 0, "competitionPoints": points,
        "pointsFor": pf, "pointsAgainst": pa, "percentage": pct,
    }


LADDER = {
    "id": GRADE,
    "name": "Saturday U12 Girls B",
    "ladder": [
        {
            "pool": None,
            "standings": [
                standing(QUOLLS, 2, 2, 0, 6, 70, 40, 175.0),
                standing(WOMBATS, 2, 1, 1, 4, 67, 43, 155.81),
                standing(EMUS, 2, 0, 2, 2, 27, 81, 33.33),
            ],
        }
    ],
}


PROFILE = "00000000-1111-2222-3333-444444444444"   # an invented player


def player_team(team_id, name, season, start, status, competition=("comp0001", "Junior Domestic")):
    """One entry of a player's team list, the way PlayHQ sends it."""
    return {
        "id": team_id,
        "name": name,
        "grade": {"id": "g-" + team_id, "name": "Saturday U12 Girls B"},
        "season": {
            "id": "s-" + team_id,
            "name": season,
            "startDate": start,
            "status": {"value": status},
            "competition": {
                "id": competition[0],
                "name": competition[1],
                "organisation": {"id": "assoc001", "name": "Exampleton Basketball"},
            },
        },
    }


# Deliberately out of order, as PlayHQ does not promise an order.
PLAYER_TEAMS = [
    player_team("old00001", "Wombats G14", "Winter 2026", "2026-04-21", "COMPLETED"),
    player_team(US, "Wombats U12 G01", "Summer 2026/27", "2026-10-06", "ACTIVE"),
    player_team("old00000", "Wombats G21", "Summer 2025/26", "2025-10-07", "COMPLETED"),
]


def stat_rows(**counts):
    """PlayHQ's statistic list, e.g. stat_rows(APPEARANCE=10, TOTAL_SCORE=15)."""
    return [{"count": n, "details": {"value": name.lstrip("_")}} for name, n in counts.items()]


PLAYER_STATS = {
    "careerStatistics": {
        "totalStatistics": stat_rows(
            APPEARANCE=40, TOTAL_FOULS=61, _1_POINT_SCORE=9, _2_POINT_SCORE=30, TOTAL_SCORE=69
        )
    },
    "seasonStatistics": [
        {"name": "Summer 2026/27", "statistics": [{"teamStatistics": [{
            "team": {"id": US, "name": "Wombats U12 G01"},
            "totalStatistics": stat_rows(
                APPEARANCE=10, TOTAL_FOULS=28, _1_POINT_SCORE=1, _2_POINT_SCORE=7, TOTAL_SCORE=15
            ),
        }]}]},
        {"name": "Winter 2026", "statistics": [{"teamStatistics": [{
            "team": {"id": "old00001", "name": "Wombats G14"},
            "totalStatistics": stat_rows(APPEARANCE=17, TOTAL_SCORE=58),
        }]}]},
    ],
}


def sheet_line(profile_id, number, **counts):
    """One player's line on a game scoresheet."""
    return {
        "playerNumber": number,
        "player": {"profile": {"id": profile_id}},
        "statistics": [{"count": n, "type": {"value": name.lstrip("_")}}
                       for name, n in counts.items()],
    }


# The scoresheet of game g2: our player wears 47 for the home side.
SCORESHEET = {
    "id": "g2",
    "statistics": {
        "home": {"players": [
            sheet_line("someone-else", "2", _2_POINT_SCORE=1, TOTAL_SCORE=2),
            sheet_line(PROFILE, "47", _2_POINT_SCORE=3, _1_POINT_SCORE=1,
                       TOTAL_FOULS=4, TOTAL_SCORE=7),
        ]},
        "away": {"players": [sheet_line("opponent", "9", TOTAL_FOULS=2)]},
    },
}


# ---- Live scores (the "game centre" service) ------------------------------------

def _live_side(total, periods):
    """One side of a live reply: total score and {period value: points}."""
    return {
        "statistics": [{"type": {"value": "TOTAL_SCORE"}, "count": total}],
        "periods": [
            {"period": {"value": value},
             "statistics": [{"type": {"value": "TOTAL_SCORE"}, "count": points},
                            {"type": {"value": "2_POINT_SCORE"}, "count": points // 2}]}
            for value, points in periods.items()
        ],
    }


# A finished under-7 game, shaped exactly like a real reply (December 2026).
def _live_player(number, name, profile, counts):
    """One player line of a live reply: {statistic value: count}."""
    return {
        "playerNumber": number, "name": name, "profileID": profile,
        "statistics": [{"count": n, "type": {"value": v}} for v, n in counts.items()],
    }


LIVE_FINAL = {
    "id": "g9", "status": "FINAL", "break": "END_OF_PERIOD",
    "updatedAt": "2026-12-08T10:28:21Z", "lastEventRecordedAt": "2026-12-08T06:14:51Z",
    "clock": {"period": "1st Half", "periodValue": "FIRST_HALF", "time": "00:00",
              "status": "RESUME", "lastUpdatedAt": "1796725701319", "overtimeSequenceNo": None},
    "result": {"currentPeriod": {"value": None},
               "home": _live_side(10, {"FIRST_HALF": 10}),
               "away": _live_side(22, {"FIRST_HALF": 22})},
}

# A game in the second half, clock running (invented from the same shape).
LIVE_SECOND_HALF = {
    "id": "g9", "status": "IN_PROGRESS", "break": None,
    "updatedAt": "2026-12-15T07:40:00Z", "lastEventRecordedAt": "2026-12-15T07:39:50Z",
    "clock": {"period": "2nd Half", "periodValue": "SECOND_HALF", "time": "07:42",
              "status": "RESUME", "lastUpdatedAt": "1797320390000", "overtimeSequenceNo": None},
    "result": {"currentPeriod": {"value": "SECOND_HALF"},
               "home": _live_side(18, {"FIRST_HALF": 12, "SECOND_HALF": 6}),
               "away": _live_side(14, {"FIRST_HALF": 8, "SECOND_HALF": 6})},
    # Player lines, shaped like the real reply (one unscored player has only
    # zero rows; PlayHQ also sends rows for kinds that never happened).
    "statistics": {
        "home": {"players": [
            _live_player("4", "Sam Example", "p-sam", {"TOTAL_SCORE": 10, "2_POINT_SCORE": 5,
                                                       "TOTAL_FOULS": 1, "PERSONAL_FOUL": 1}),
            _live_player("8", "Our Player", "p-ours", {"TOTAL_SCORE": 6, "2_POINT_SCORE": 3,
                                                       "TOTAL_FOULS": 3, "PERSONAL_FOUL": 3}),
            _live_player("11", "Kim Example", "p-kim", {"TOTAL_SCORE": 0, "TOTAL_FOULS": 0}),
        ]},
        "away": {"players": [
            _live_player("23", "Alex Other", "p-x", {"TOTAL_SCORE": 14, "TOTAL_FOULS": 4}),
        ]},
    },
}

# A game not yet started: nothing scored, no clock, no events.
LIVE_NOT_STARTED = {
    "id": "g9", "status": "UPCOMING", "break": None, "updatedAt": None,
    "lastEventRecordedAt": None, "clock": None,
    "result": {"currentPeriod": None, "home": {"statistics": [], "periods": []},
               "away": {"statistics": [], "periods": []}},
}
