"""Tests for the live-score parts of model.py: reading a live reply, and when to watch."""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# model.py has no Home Assistant imports, so load it straight from its folder.
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "myhoops"))
sys.path.insert(0, str(Path(__file__).parent))
import model
import sample

MELBOURNE = ZoneInfo("Australia/Melbourne")
LENGTH = timedelta(minutes=50)


def at(text):
    """'2026-12-15 17:30' as Melbourne time."""
    return datetime.fromisoformat(text).replace(tzinfo=MELBOURNE)


def game(start, status="UPCOMING", outcome=None, id_="g9"):
    """A fixture game starting at the given Melbourne time."""
    when = at(start)
    return model.Game(
        id=id_, round="Round 9", finals=False, day=when.date(), start=when,
        status=status, status_name=status.title(), home="Us", away="Them",
        is_home=True, opponent="Them", outcome=outcome,
    )


class ParseLive(unittest.TestCase):
    def test_finished_game_from_a_real_reply(self):
        live = model.parse_live(sample.LIVE_FINAL)
        self.assertEqual(live.state, model.LIVE_FINAL)
        self.assertEqual((live.home_score, live.away_score), (10, 22))
        self.assertEqual(
            live.periods, (model.LivePeriod("FIRST_HALF", "H1", 10, 22),)
        )
        # A finished game's clock is not running, whatever it last said.
        self.assertFalse(live.clock_running)
        self.assertEqual(live.break_name, "")
        self.assertEqual(live.last_event.isoformat(), "2026-12-08T06:14:51+00:00")

    def test_game_in_play(self):
        live = model.parse_live(sample.LIVE_SECOND_HALF)
        self.assertEqual(live.state, model.LIVE_ON)
        self.assertEqual((live.home_score, live.away_score), (18, 14))
        self.assertEqual(live.period, "2nd Half")
        self.assertEqual(live.clock, "07:42")
        self.assertTrue(live.clock_running)
        self.assertEqual([p.label for p in live.periods], ["H1", "H2"])
        self.assertEqual([(p.home, p.away) for p in live.periods], [(12, 8), (6, 6)])

    def test_half_time(self):
        raw = dict(sample.LIVE_SECOND_HALF, status="IN_PROGRESS", **{"break": "END_OF_PERIOD"})
        raw["clock"] = dict(raw["clock"], periodValue="FIRST_HALF", time="00:00")
        live = model.parse_live(raw)
        self.assertEqual(live.state, model.LIVE_BREAK)
        self.assertEqual(live.break_name, "Half time")
        self.assertFalse(live.clock_running)

    def test_quarter_time_names(self):
        raw = dict(sample.LIVE_SECOND_HALF, **{"break": "END_OF_PERIOD"})
        for period, name in (("FIRST_QUARTER", "Quarter time"),
                             ("SECOND_QUARTER", "Half time"),
                             ("THIRD_QUARTER", "Three-quarter time")):
            raw["clock"] = dict(raw["clock"], periodValue=period)
            self.assertEqual(model.parse_live(raw).break_name, name)

    def test_not_started(self):
        live = model.parse_live(sample.LIVE_NOT_STARTED)
        self.assertEqual(live.state, model.LIVE_NOT_STARTED)
        self.assertIsNone(live.home_score)
        self.assertEqual(live.periods, ())

    def test_upcoming_wins_over_a_clock_already_set(self):
        # A scorer may set up the clock ("1st Half 20:00") before tip-off.
        raw = dict(sample.LIVE_SECOND_HALF, status="UPCOMING")
        self.assertEqual(model.parse_live(raw).state, model.LIVE_NOT_STARTED)

    def test_keeps_playhqs_own_words(self):
        live = model.parse_live(sample.LIVE_FINAL)
        self.assertEqual((live.raw_break, live.raw_clock_status), ("END_OF_PERIOD", "RESUME"))

    def test_called_off(self):
        raw = dict(sample.LIVE_NOT_STARTED, status="POSTPONED")
        self.assertEqual(model.parse_live(raw).state, model.LIVE_CALLED_OFF)

    def test_nothing_sent(self):
        self.assertIsNone(model.parse_live({}))

    def test_unknown_period_gets_a_readable_label(self):
        raw = dict(sample.LIVE_SECOND_HALF)
        raw["result"] = {
            "home": sample._live_side(20, {"OVERTIME_1": 2}),
            "away": sample._live_side(18, {}),
        }
        live = model.parse_live(raw)
        self.assertEqual(live.periods, (model.LivePeriod("OVERTIME_1", "Overtime 1", 2, None),))

    def test_players_points_and_fouls(self):
        live = model.parse_live(sample.LIVE_SECOND_HALF)
        self.assertEqual(
            live.home_players[1],
            model.LivePlayer(number="8", name="Our Player", profile_id="p-ours",
                             points=6, fouls=3),
        )
        self.assertEqual([p.points for p in live.home_players], [10, 6, 0])
        self.assertEqual(live.away_players[0].fouls, 4)

    def test_no_player_lines_is_empty_not_an_error(self):
        # A paper-scored or just-started game, and the old reply without them.
        self.assertEqual(model.parse_live(sample.LIVE_FINAL).home_players, ())
        raw = dict(sample.LIVE_SECOND_HALF, statistics={"home": None, "away": {"players": None}})
        live = model.parse_live(raw)
        self.assertEqual((live.home_players, live.away_players), ((), ()))


class LiveWindow(unittest.TestCase):
    def test_watches_from_15_minutes_before_tip_off(self):
        games = (game("2026-12-15 17:30"),)
        self.assertIsNone(model.live_window_game(games, at("2026-12-15 17:14"), LENGTH))
        self.assertEqual(model.live_window_game(games, at("2026-12-15 17:15"), LENGTH).id, "g9")

    def test_keeps_watching_45_minutes_after_the_expected_end(self):
        games = (game("2026-12-15 17:30"),)
        # Ends 18:20; watched until 19:05.
        self.assertIsNotNone(model.live_window_game(games, at("2026-12-15 19:05"), LENGTH))
        self.assertIsNone(model.live_window_game(games, at("2026-12-15 19:06"), LENGTH))

    def test_finished_game_stays_on_show_inside_the_window(self):
        games = (game("2026-12-15 17:30", status="FINAL", outcome=model.WON),)
        self.assertIsNotNone(model.live_window_game(games, at("2026-12-15 18:30"), LENGTH))

    def test_called_off_game_is_not_watched(self):
        games = (game("2026-12-15 17:30", status="POSTPONED"),)
        self.assertIsNone(model.live_window_game(games, at("2026-12-15 17:45"), LENGTH))

    def test_picks_the_game_that_is_on(self):
        games = (game("2026-12-15 09:00", id_="early"), game("2026-12-15 17:30", id_="late"))
        self.assertEqual(model.live_window_game(games, at("2026-12-15 17:40"), LENGTH).id, "late")


if __name__ == "__main__":
    unittest.main()
