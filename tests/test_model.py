"""Tests for model.py: reading PlayHQ's replies and the time-based questions."""

import copy
import sys
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# model.py has no Home Assistant imports, so load it straight from its folder.
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "myhoops"))
sys.path.insert(0, str(Path(__file__).parent))
import model
import sample

MELBOURNE = ZoneInfo("Australia/Melbourne")
# The coordinator loads each zone off the event loop and passes them in.
ZONES = {"Australia/Melbourne": MELBOURNE}
LENGTH = timedelta(minutes=50)


def at(text):
    """'2026-12-12 15:00' as Melbourne time."""
    return datetime.fromisoformat(text).replace(tzinfo=MELBOURNE)


def fixture(rounds=None):
    """(games, byes) for the sample season, or for the rounds given."""
    return model.parse_fixture(rounds or sample.ROUNDS, sample.US, UTC, ZONES)


class ParseTeam(unittest.TestCase):
    def test_reads_club_grade_and_season(self):
        team = model.parse_team(sample.TEAM)
        self.assertEqual(team.name, "Wombats U12 G01")
        self.assertEqual(team.grade_id, sample.GRADE)
        self.assertEqual(team.grade, "Saturday U12 Girls B")
        self.assertEqual(team.club, "Wombats Basketball Club")
        self.assertEqual(team.competition, "Junior Domestic")
        self.assertEqual(team.association, "Exampleton Basketball")
        self.assertEqual(team.season, "Summer 2026/27")
        self.assertEqual(team.season_status, "ACTIVE")
        self.assertFalse(team.scores_hidden)

    def test_team_not_yet_in_a_grade(self):
        raw = {**sample.TEAM, "grade": None}
        team = model.parse_team(raw)
        self.assertEqual(team.grade_id, "")
        self.assertEqual(team.grade, "")


class ParseFixture(unittest.TestCase):
    def test_games_are_in_date_order_and_only_ours(self):
        games, _ = fixture()
        # The grand final is between two placeholders, so it is not ours yet.
        self.assertEqual([g.id for g in games], ["g1", "g2", "g3", "g5"])

    def test_away_win_is_seen_from_our_side(self):
        games, _ = fixture()
        first = games[0]
        self.assertFalse(first.is_home)
        self.assertEqual(first.opponent, "Emus U12 G03")
        self.assertEqual((first.our_score, first.their_score), (41, 13))
        self.assertEqual(first.outcome, model.WON)
        self.assertEqual(first.result_text, "Won 41-13")
        self.assertTrue(first.played)

    def test_home_loss(self):
        games, _ = fixture()
        second = games[1]
        self.assertTrue(second.is_home)
        self.assertEqual(second.outcome, model.LOST)
        self.assertEqual(second.result_text, "Lost 26-30")

    def test_start_uses_the_venue_time_zone(self):
        games, _ = fixture()
        upcoming = games[2]
        # 3:30 pm in Melbourne (daylight saving) is 4:30 am UTC.
        self.assertEqual(upcoming.start, datetime(2026, 12, 12, 4, 30, tzinfo=UTC))
        self.assertEqual(upcoming.start.utcoffset(), timedelta(hours=11))
        self.assertIsNone(upcoming.outcome)
        self.assertIsNone(upcoming.result_text)
        self.assertFalse(upcoming.played)

    def test_missing_time_zone_falls_back(self):
        rounds = copy.deepcopy(sample.ROUNDS)
        rounds[2]["fixture"]["games"][0]["allocation"]["timezone"] = None
        games, _ = model.parse_fixture(rounds, sample.US, UTC)
        self.assertEqual(games[2].start, datetime(2026, 12, 12, 15, 30, tzinfo=UTC))

    def test_zone_not_loaded_falls_back(self):
        # A name the coordinator could not load is not in the mapping.
        games, _ = model.parse_fixture(sample.ROUNDS, sample.US, UTC, {})
        self.assertEqual(games[2].start, datetime(2026, 12, 12, 15, 30, tzinfo=UTC))

    def test_zone_names_lists_each_zone_once(self):
        self.assertEqual(model.zone_names(sample.ROUNDS), {"Australia/Melbourne"})

    def test_zone_names_skips_missing_zones(self):
        rounds = copy.deepcopy(sample.ROUNDS)
        for round_ in rounds:
            for game in (round_.get("fixture") or {}).get("games") or []:
                (game.get("allocation") or {})["timezone"] = None
        self.assertEqual(model.zone_names(rounds), set())

    def test_venue_court_and_address(self):
        games, _ = fixture()
        game = games[2]
        self.assertEqual(game.venue, "Northside Stadium")
        self.assertEqual(game.court, "Court 5")
        self.assertEqual(game.address, "1 Hoop Street, Exampleton VIC 3999")
        self.assertEqual(
            game.location,
            "Northside Stadium (Court 5), 1 Hoop Street, Exampleton VIC 3999",
        )
        self.assertEqual((game.latitude, game.longitude), (-37.5, 145.25))
        self.assertEqual(game.title, "Wombats U12 G01 v Emus U12 G03")

    def test_game_without_time_or_court(self):
        games, _ = fixture()
        tba = games[3]
        self.assertEqual(tba.day, date(2027, 1, 30))
        self.assertIsNone(tba.start)
        self.assertEqual(tba.location, "")
        self.assertIsNone(tba.latitude)

    def test_bye_round(self):
        _, byes = fixture()
        self.assertEqual(byes, (model.Bye("Round 4", date(2026, 12, 19)),))

    def test_date_falls_back_to_the_round(self):
        rounds = copy.deepcopy(sample.ROUNDS)
        rounds[2]["fixture"]["games"][0]["dates"] = []
        games, _ = fixture(rounds)
        self.assertEqual(games[2].day, date(2026, 12, 12))

    def test_empty_fixture(self):
        self.assertEqual(fixture([sample.round_("Round 1", "2026-12-12")]), ((), ()))

    def test_final_without_scores(self):
        # A grade with hidden scores: the game is over but no result is sent.
        rounds = [sample.round_("Round 1", "2026-11-28", [
            sample.game("g1", "2026-11-28", "09:00:00", sample.WOMBATS, sample.EMUS, "FINAL")
        ])]
        games, _ = fixture(rounds)
        self.assertTrue(games[0].played)
        self.assertIsNone(games[0].outcome)
        self.assertEqual(games[0].result_text, "Final")

    def test_outcome_from_scores_when_playhq_gives_no_verdict(self):
        rounds = copy.deepcopy(sample.ROUNDS[:1])
        result = rounds[0]["fixture"]["games"][0]["result"]
        result["home"]["outcome"] = result["away"]["outcome"] = None
        games, _ = fixture(rounds)
        self.assertEqual(games[0].outcome, model.WON)
        result["home"]["score"] = result["away"]["score"] = 20
        games, _ = fixture(rounds)
        self.assertEqual(games[0].outcome, model.DRAWN)
        self.assertEqual(games[0].result_text, "Drew 20-20")

    def test_called_off(self):
        rounds = [sample.round_("Round 1", "2026-12-12", [
            sample.game("g1", "2026-12-12", "09:00:00", sample.WOMBATS, sample.EMUS, "POSTPONED")
        ])]
        games, _ = fixture(rounds)
        self.assertTrue(games[0].called_off)
        self.assertFalse(games[0].played)


class ParseLadder(unittest.TestCase):
    def test_positions_follow_playhq_order(self):
        rows = model.parse_ladder(sample.LADDER, sample.US)
        self.assertEqual([r.position for r in rows], [1, 2, 3])
        self.assertEqual(rows[0].team, "Quolls U12 G02")
        ours = rows[1]
        self.assertEqual(ours.team_id, sample.US)
        self.assertEqual((ours.played, ours.won, ours.lost), (2, 1, 1))
        self.assertEqual(ours.points, 4)
        self.assertEqual((ours.points_for, ours.points_against), (67, 43))
        self.assertEqual(ours.percentage, 155.81)

    def test_picks_the_pool_our_team_is_in(self):
        grade = copy.deepcopy(sample.LADDER)
        other_pool = {
            "pool": {"id": "p1", "name": "Pool A"},
            "standings": [sample.standing(sample.side("x", "Bilbies"), 1, 1, 0, 3, 9, 1, 900)],
        }
        grade["ladder"].insert(0, other_pool)
        rows = model.parse_ladder(grade, sample.US)
        self.assertEqual(len(rows), 3)
        self.assertIn(sample.US, [r.team_id for r in rows])

    def test_no_ladder_published(self):
        self.assertEqual(model.parse_ladder({"ladder": []}, sample.US), ())
        self.assertEqual(model.parse_ladder({"ladder": None}, sample.US), ())

    def test_team_data_finds_our_row(self):
        data = model.TeamData(
            team=model.parse_team(sample.TEAM),
            ladder=model.parse_ladder(sample.LADDER, sample.US),
        )
        self.assertEqual(data.ladder_row.position, 2)
        self.assertIsNone(model.TeamData(team=data.team).ladder_row)


class PlayerTeams(unittest.TestCase):
    REP = ("comp0002", "Representative")

    def teams(self, *extra, base=None):
        raw = list(sample.PLAYER_TEAMS if base is None else base) + list(extra)
        return model.parse_player_teams(raw)

    def test_parsed_newest_season_first(self):
        teams = self.teams()
        self.assertEqual([t.id for t in teams], [sample.US, "old00001", "old00000"])
        first = teams[0]
        self.assertEqual(first.name, "Wombats U12 G01")
        self.assertEqual(first.season, "Summer 2026/27")
        self.assertEqual(first.season_status, "ACTIVE")
        self.assertEqual((first.competition_id, first.competition), ("comp0001", "Junior Domestic"))
        self.assertEqual(first.association, "Exampleton Basketball")

    def test_setup_offers_one_team_per_current_competition(self):
        self.assertEqual([t.id for t in model.current_teams(self.teams())], [sample.US])
        rep = sample.player_team("rep00001", "Wombats Rep", "2027", "2027-02-01", "UPCOMING", self.REP)
        offered = model.current_teams(self.teams(rep))
        # The season under way is listed before the one about to start.
        self.assertEqual([t.id for t in offered], [sample.US, "rep00001"])

    def test_setup_between_seasons_offers_the_latest_team(self):
        finished = [t for t in sample.PLAYER_TEAMS if t["id"] != sample.US]
        offered = model.current_teams(self.teams(base=finished))
        self.assertEqual([t.id for t in offered], ["old00001"])
        self.assertEqual(model.current_teams(()), ())

    def test_new_season_takes_over(self):
        # We were following last winter's team; summer is now under way.
        picked = model.pick_team(self.teams(), "comp0001", "old00001")
        self.assertEqual(picked.id, sample.US)

    def test_stays_put_during_the_season(self):
        self.assertEqual(model.pick_team(self.teams(), "comp0001", sample.US).id, sample.US)

    def test_keeps_last_season_in_the_break(self):
        finished = [t for t in sample.PLAYER_TEAMS if t["id"] != sample.US]
        teams = self.teams(base=finished)
        self.assertEqual(model.pick_team(teams, "comp0001", "old00001").id, "old00001")

    def test_moves_to_a_published_season_once_the_old_one_is_over(self):
        finished = [t for t in sample.PLAYER_TEAMS if t["id"] != sample.US]
        coming = sample.player_team("new00001", "Wombats U13 G01", "Winter 2027",
                                    "2027-04-20", "UPCOMING")
        teams = self.teams(coming, base=finished)
        self.assertEqual(model.pick_team(teams, "comp0001", "old00001").id, "new00001")

    def test_other_competitions_are_ignored(self):
        rep = sample.player_team("rep00001", "Wombats Rep", "2027", "2027-02-01", "ACTIVE", self.REP)
        teams = self.teams(rep)
        self.assertEqual(model.pick_team(teams, "comp0001", "old00001").id, sample.US)
        self.assertEqual(model.pick_team(teams, "comp0002", "x").id, "rep00001")

    def test_two_teams_in_one_season_keeps_the_one_followed(self):
        second = sample.player_team("two00001", "Wombats U14 G02", "Summer 2026/27",
                                    "2026-10-06", "ACTIVE")
        teams = self.teams(second)
        self.assertEqual(model.pick_team(teams, "comp0001", "two00001").id, "two00001")
        self.assertEqual(model.pick_team(teams, "comp0001", sample.US).id, sample.US)

    def test_nothing_listed(self):
        self.assertIsNone(model.pick_team((), "comp0001", sample.US))
        self.assertIsNone(model.pick_team(self.teams(), "elsewhere", sample.US))


class PlayerStatistics(unittest.TestCase):
    def test_season_with_the_followed_team_and_career(self):
        stats = model.parse_player_stats(sample.PLAYER_STATS, sample.US)
        self.assertEqual(
            stats.season,
            model.Stats(games=10, points=15, fouls=28, free_throws=1, two_pointers=7),
        )
        self.assertEqual(stats.season.points_per_game, 1.5)
        self.assertEqual(stats.career.games, 40)
        self.assertEqual(stats.career.points, 69)
        self.assertEqual(stats.career.points_per_game, 1.7)

    def test_other_team_of_the_same_player(self):
        stats = model.parse_player_stats(sample.PLAYER_STATS, "old00001")
        self.assertEqual((stats.season.games, stats.season.points), (17, 58))
        # A statistic PlayHQ leaves out has simply never happened.
        self.assertEqual(stats.season.fouls, 0)

    def test_not_yet_played_for_the_new_team(self):
        stats = model.parse_player_stats(sample.PLAYER_STATS, "new00001")
        self.assertEqual(stats.season, model.Stats())
        self.assertIsNone(stats.season.points_per_game)
        self.assertEqual(stats.career.points, 69)

    def test_three_pointers_and_unknown_statistics(self):
        raw = {"careerStatistics": {"totalStatistics": sample.stat_rows(
            APPEARANCE=2, _3_POINT_SCORE=4, SOMETHING_NEW=9)}}
        career = model.parse_player_stats(raw, sample.US).career
        self.assertEqual(career.three_pointers, 4)
        self.assertEqual(career.games, 2)

    def test_hidden_player(self):
        self.assertIsNone(model.parse_player_stats({}, sample.US))


class GameScoresheet(unittest.TestCase):
    def test_finds_the_players_line(self):
        line = model.parse_game_stats(sample.SCORESHEET, sample.PROFILE)
        self.assertEqual(line, model.GameStats(game_id="g2", points=7, fouls=4, number="47"))

    def test_player_on_the_away_side_with_only_fouls(self):
        line = model.parse_game_stats(sample.SCORESHEET, "opponent")
        self.assertEqual((line.points, line.fouls, line.number), (0, 2, "9"))

    def test_did_not_play(self):
        self.assertIsNone(model.parse_game_stats(sample.SCORESHEET, "not-on-the-sheet"))

    def test_game_without_a_scoresheet(self):
        self.assertIsNone(model.parse_game_stats({}, sample.PROFILE))
        self.assertIsNone(model.parse_game_stats({"id": "g2", "statistics": None}, sample.PROFILE))


class StreakInWords(unittest.TestCase):
    def test_wording(self):
        self.assertEqual(model.Record(streak="W3").streak_text, "Won last 3")
        self.assertEqual(model.Record(streak="L1").streak_text, "Lost last game")
        self.assertEqual(model.Record(streak="D2").streak_text, "Drew last 2")
        self.assertEqual(model.Record(streak="L12").streak_text, "Lost last 12")
        self.assertEqual(model.Record().streak_text, "")


class NextGame(unittest.TestCase):
    def setUp(self):
        self.games, _ = fixture()

    def test_before_the_game(self):
        self.assertEqual(model.next_game(self.games, at("2026-12-10 09:00"), LENGTH).id, "g3")
        self.assertIsNone(model.current_game(self.games, at("2026-12-10 09:00"), LENGTH))

    def test_during_the_game_it_is_still_the_next_game(self):
        now = at("2026-12-12 15:45")
        self.assertEqual(model.next_game(self.games, now, LENGTH).id, "g3")
        self.assertEqual(model.current_game(self.games, now, LENGTH).id, "g3")

    def test_after_the_final_whistle_moves_on(self):
        # 16:20 is when a 50 minute game from 15:30 ends.
        now = at("2026-12-12 16:20")
        self.assertIsNone(model.current_game(self.games, now, LENGTH))
        # The next one has a date but no time: it counts for its whole day.
        self.assertEqual(model.next_game(self.games, now, LENGTH).id, "g5")
        self.assertEqual(model.next_game(self.games, at("2027-01-30 23:00"), LENGTH).id, "g5")
        self.assertIsNone(model.next_game(self.games, at("2027-01-31 00:01"), LENGTH))

    def test_skips_called_off_games(self):
        rounds = copy.deepcopy(sample.ROUNDS)
        rounds[2]["fixture"]["games"][0]["status"] = {"name": "Cancelled", "value": "CANCELLED"}
        games, _ = fixture(rounds)
        self.assertEqual(model.next_game(games, at("2026-12-10 09:00"), LENGTH).id, "g5")

    def test_now_in_another_time_zone(self):
        # 04:35 UTC is 15:35 in Melbourne: the game is on.
        now = datetime(2026, 12, 12, 4, 35, tzinfo=UTC)
        self.assertEqual(model.current_game(self.games, now, LENGTH).id, "g3")


class Results(unittest.TestCase):
    def setUp(self):
        self.games, _ = fixture()

    def test_last_result_is_the_latest_played_game(self):
        self.assertEqual(model.last_result(self.games).id, "g2")
        self.assertIsNone(model.last_result(self.games[2:]))

    def test_season_record(self):
        record = model.season_record(self.games)
        self.assertEqual((record.wins, record.losses, record.draws), (1, 1, 0))
        self.assertEqual((record.points_for, record.points_against), (67, 43))
        self.assertEqual(record.streak, "L1")
        self.assertEqual(record.text, "1-1")

    def test_streak_counts_the_run_at_the_end(self):
        rounds = [
            sample.round_(f"Round {n}", f"2026-11-{n:02d}", [
                sample.game(f"g{n}", f"2026-11-{n:02d}", "09:00:00",
                            sample.WOMBATS, sample.EMUS, "FINAL", scores)
            ])
            for n, scores in enumerate([(10, 20), (30, 20), (25, 20), (20, 20)], start=1)
        ]
        # Loss, win, win, then a draw.
        games, _ = fixture(rounds[:3])
        self.assertEqual(model.season_record(games).streak, "W2")
        rounds[3]["fixture"]["games"][0]["result"]["home"]["outcome"] = None
        rounds[3]["fixture"]["games"][0]["result"]["away"]["outcome"] = None
        games, _ = fixture(rounds)
        record = model.season_record(games)
        self.assertEqual(record.streak, "D1")
        self.assertEqual(record.text, "2-1-1")

    def test_no_games_played(self):
        record = model.season_record(())
        self.assertEqual(record.text, "0-0")
        self.assertEqual(record.streak, "")

    def test_games_on_a_day(self):
        self.assertEqual([g.id for g in model.games_on(self.games, date(2026, 12, 12))], ["g3"])
        self.assertEqual(model.games_on(self.games, date(2026, 12, 13)), ())
        # A bye day has no game.
        self.assertEqual(model.games_on(self.games, date(2026, 12, 19)), ())


class PollSeconds(unittest.TestCase):
    def setUp(self):
        self.games, _ = fixture()

    def poll(self, text):
        return model.poll_seconds(self.games, at(text), LENGTH)

    def test_normal_days(self):
        self.assertEqual(self.poll("2026-12-10 09:00"), model.POLL_NORMAL)
        self.assertEqual(self.poll("2026-12-12 14:00"), model.POLL_NORMAL)

    def test_faster_from_an_hour_before_until_the_score_is_in(self):
        self.assertEqual(self.poll("2026-12-12 14:35"), model.POLL_GAME)
        self.assertEqual(self.poll("2026-12-12 15:45"), model.POLL_GAME)
        self.assertEqual(self.poll("2026-12-12 18:00"), model.POLL_GAME)

    def test_gives_up_three_hours_after_the_game(self):
        self.assertEqual(self.poll("2026-12-12 19:30"), model.POLL_NORMAL)

    def test_back_to_normal_once_the_result_arrives(self):
        rounds = copy.deepcopy(sample.ROUNDS)
        rounds[2]["fixture"]["games"][0] = sample.game(
            "g3", "2026-12-12", "15:30:00", sample.WOMBATS, sample.EMUS, "FINAL", (40, 22)
        )
        games, _ = fixture(rounds)
        self.assertEqual(
            model.poll_seconds(games, at("2026-12-12 16:30"), LENGTH), model.POLL_NORMAL
        )


if __name__ == "__main__":
    unittest.main()
