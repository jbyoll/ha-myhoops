"""Tests for scouting the next opponent (model.build_scouting and friends)."""

import sys
import unittest
from datetime import UTC
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "myhoops"))
sys.path.insert(0, str(Path(__file__).parent))
import model
import sample

THEM = "them0001"
US = "us000001"


def game(gid, opp_id, opp, ours, theirs, status="FINAL"):
    """A played game seen from one side, with a score."""
    outcome = None
    if ours is not None:
        outcome = model.WON if ours > theirs else (model.LOST if ours < theirs else model.DRAWN)
    return model.Game(
        id=gid, round="R", finals=False, day=None, start=None,
        status=status, status_name=status.title(), home="", away="",
        is_home=True, opponent=opp, opponent_id=opp_id,
        our_score=ours, their_score=theirs, outcome=outcome,
    )


def line(number, points=0, fouls=0, ft=0, twos=0, threes=0):
    return model.SheetLine(number, points, fouls, ft, twos, threes)


THEIR_GAMES = (
    game("t1", "kings001", "Kings", 30, 20),
    game("t2", "hawks001", "Hawks", 18, 25),
    game("t3", "bulls001", "Bulls", 28, 12),
    game("t4", "emus0001", "Emus", 22, 20),        # no sheet: not scouted
    game("t5", US, "Us", None, None, "UPCOMING"),   # not played yet
)
SHEETS = {
    "t1": (line("9", 14, 1, 2, 6), line("14", 6, 4, 0, 3), line("3", 10, 0, 0, 5)),
    "t2": (line("9", 10, 2, 0, 5), line("14", 2, 5, 0, 1), line("3", 6, 1, 0, 3)),
    "t3": (line("9", 16, 0, 2, 7), line("14", 4, 2, 0, 2), line("3", 8, 1, 0, 4)),
    "t4": (),
}
OUR_GAMES = (
    game("u1", "kings001", "Kings", 22, 26),
    game("u2", THEM, "Them", None, None, "UPCOMING"),
)


def scout(**kw):
    args = dict(opponent="Them", opponent_id=THEM, their_games=THEIR_GAMES,
                sheets=SHEETS, our_games=OUR_GAMES, our_id=US)
    args.update(kw)
    return model.build_scouting(**args)


class SheetSide(unittest.TestCase):
    def test_reads_every_line_on_one_side(self):
        home = model.parse_sheet_side(sample.SCORESHEET, "home")
        self.assertEqual([l.number for l in home], ["2", "47"])
        self.assertEqual((home[1].points, home[1].fouls, home[1].free_throws), (7, 4, 1))
        away = model.parse_sheet_side(sample.SCORESHEET, "away")
        self.assertEqual(away, (model.SheetLine("9", fouls=2),))

    def test_missing_side_is_empty(self):
        self.assertEqual(model.parse_sheet_side({"statistics": None}, "home"), ())

    def test_fixture_keeps_the_opponent_id(self):
        games, _ = model.parse_fixture(sample.ROUNDS, sample.US, UTC)
        self.assertTrue(all(g.opponent_id for g in games))


class BuildScouting(unittest.TestCase):
    def test_team_numbers(self):
        s = scout()
        self.assertEqual((s.games_played, s.games_scouted), (4, 3))
        self.assertEqual(s.record, "3-1")
        self.assertEqual(s.form, "WLWW")
        self.assertEqual((s.points_for, s.points_against), (24.5, 19.2))

    def test_players_by_points_a_game(self):
        s = scout()
        self.assertEqual([p.number for p in s.players], ["9", "3", "14"])
        top = s.players[0]
        self.assertEqual((top.games, top.points, top.points_per_game), (3, 40, 13.3))
        self.assertAlmostEqual(top.share, 40 / 76)
        fouler = s.players[2]
        self.assertEqual((fouler.foul_trouble, fouler.fouled_out), (2, 1))

    def test_insights(self):
        text = "\n".join(scout().insights)
        self.assertIn("#9 is their main scorer: 13.3 points a game, 53% of their points (3 games)", text)
        self.assertIn("#14 fouls a lot: 3.7 a game (4+ fouls in 2 of 3 games, fouled out once)", text)
        self.assertIn("haven't made a three-pointer", text)
        self.assertIn("#9 has made 4 free throws", text)
        self.assertIn("Both played Kings: they won by 10; we lost by 4.", text)

    def test_top_two_carry_the_team(self):
        text = "\n".join(scout().insights)
        self.assertIn("#9 and #3 score 84% of their points", text)

    def test_three_point_shooter(self):
        sheets = dict(SHEETS, t1=SHEETS["t1"] + (line("21", 9, 0, 0, 0, 3),))
        text = "\n".join(scout(sheets=sheets).insights)
        self.assertIn("#21 has made 3 three-pointers", text)
        self.assertNotIn("haven't made a three-pointer", text)

    def test_low_scoring_grade_gets_no_scorer_or_threes_insight(self):
        # Like a real under-7 opponent: one basket in nine games.
        games = tuple(game(f"l{i}", f"x{i}", f"Team {i}", 0 if i else 2, 8) for i in range(9))
        sheets = {g.id: (line("56", 2 if g.id == "l0" else 0), line("4")) for g in games}
        text = "\n".join(scout(their_games=games, sheets=sheets).insights)
        self.assertNotIn("main scorer", text)
        self.assertNotIn("three-pointer", text)
        self.assertIn("Record 0-9", text)

    def test_no_sheets(self):
        s = scout(sheets={})
        self.assertEqual(s.players, ())
        self.assertIn("No scoresheets with player numbers yet", s.insights[-1])

    def test_no_games_yet(self):
        s = scout(their_games=(THEIR_GAMES[-1],))
        self.assertEqual(s.insights, ("They haven't played a game yet this season.",))

    def test_hidden_scores_still_scout_players(self):
        hidden = tuple(
            model.Game(**{**g.__dict__, "our_score": None, "their_score": None})
            for g in THEIR_GAMES
        )
        s = scout(their_games=hidden)
        self.assertIsNone(s.points_for)
        self.assertEqual(s.games_scouted, 3)
        self.assertEqual(s.common, ())


if __name__ == "__main__":
    unittest.main()
