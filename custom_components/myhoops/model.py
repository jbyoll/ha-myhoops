"""Turns PlayHQ's raw fixture and ladder replies into tidy objects.

Everything here is plain Python with no Home Assistant imports, so it can be
unit-tested on its own (see tests/test_model.py). Every function that depends
on the time is given "now" by the caller, which keeps the tests repeatable.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

# How our side went in a finished game.
WON = "won"
LOST = "lost"
DRAWN = "drawn"

# How often to ask PlayHQ again, in seconds.
POLL_NORMAL = 30 * 60
# Around a game: so a late court change or the final score shows up soon.
POLL_GAME = 5 * 60
# The faster checks start this long before the game...
_BEFORE_GAME = timedelta(minutes=60)
# ...and stop this long after it should have ended, score or no score.
_AFTER_GAME = timedelta(hours=3)

# Words in a game's status that mean it is not going ahead as fixtured. Only
# UPCOMING and FINAL have been seen in real data; these are educated guesses,
# matched loosely so that a variant like "ABANDONED_WEATHER" is still caught.
_CALLED_OFF = ("CANCEL", "POSTPON", "ABANDON", "WASH")


@dataclass(frozen=True)
class Team:
    """The team this config entry follows."""

    id: str
    name: str
    grade_id: str
    grade: str            # e.g. "Saturday U12 Girls B"
    club: str             # e.g. "Redbacks Basketball Club"
    competition: str      # e.g. "Junior Domestic"
    association: str      # who runs the competition
    season: str           # e.g. "Summer 2026/27"
    season_status: str    # PlayHQ's value: ACTIVE, UPCOMING, COMPLETED...
    scores_hidden: bool   # some young grades publish no scores or ladder


@dataclass(frozen=True)
class PlayerTeam:
    """One team a followed player is, or was, in."""

    id: str
    name: str
    grade: str
    season: str
    season_start: str         # "2026-10-06": text that sorts correctly
    season_status: str        # ACTIVE, UPCOMING, COMPLETED...
    competition_id: str       # stays the same from season to season
    competition: str          # e.g. "Junior Domestic"
    association: str          # who runs the competition


@dataclass(frozen=True)
class Stats:
    """A player's numbers over some stretch: one season with a team, or a career.

    PlayHQ only lists a kind of statistic once it has happened at least once,
    so anything it leaves out is a true zero.
    """

    games: int = 0
    points: int = 0
    fouls: int = 0
    free_throws: int = 0      # 1-point scores
    two_pointers: int = 0
    three_pointers: int = 0

    @property
    def points_per_game(self) -> float | None:
        """Average points a game, to one decimal; None before the first game."""
        return round(self.points / self.games, 1) if self.games else None


@dataclass(frozen=True)
class GameStats:
    """What a followed player did in one game."""

    game_id: str
    points: int = 0
    fouls: int = 0
    number: str = ""          # shirt number on the scoresheet


@dataclass(frozen=True)
class PlayerStats:
    """A followed player's numbers for the team being shown, and for all time."""

    season: Stats
    career: Stats
    # The player's line from the latest game's scoresheet. None when they did
    # not play, or the scoresheet has no per-player numbers.
    last_game: GameStats | None = None


@dataclass(frozen=True)
class Game:
    """One fixtured game, seen from our team's side."""

    id: str
    round: str                    # e.g. "Round 9" or "Semi Final"
    finals: bool
    day: date | None              # None only if PlayHQ gives no date at all
    start: datetime | None        # with time zone; None until a time is set
    status: str                   # PlayHQ's value, e.g. UPCOMING or FINAL
    status_name: str              # PlayHQ's wording, e.g. "Upcoming"
    home: str                     # home team's name
    away: str                     # away team's name
    is_home: bool
    opponent: str
    opponent_id: str = ""         # PlayHQ's code for the other team ("" in finals placeholders)
    venue: str = ""               # e.g. "Northside Stadium"
    court: str = ""               # e.g. "Court 5"
    address: str = ""             # street, suburb, state and postcode
    latitude: float | None = None
    longitude: float | None = None
    our_score: int | None = None
    their_score: int | None = None
    outcome: str | None = None    # WON, LOST or DRAWN once finished

    @property
    def called_off(self) -> bool:
        """True when the game is cancelled, postponed or abandoned."""
        return any(word in self.status.upper() for word in _CALLED_OFF)

    @property
    def played(self) -> bool:
        """True once the game is over (a result exists or PlayHQ says final)."""
        return self.outcome is not None or self.status.upper() == "FINAL"

    @property
    def location(self) -> str:
        """Where to go, e.g. 'Northside Stadium (Court 5), 1 Hoop St, Suburb VIC 3000'."""
        place = self.venue
        if self.court:
            place = f"{place} ({self.court})" if place else self.court
        return ", ".join(part for part in (place, self.address) if part)

    @property
    def title(self) -> str:
        """'Home team v Away team', the way a fixture is written."""
        return f"{self.home} v {self.away}"

    @property
    def result_text(self) -> str | None:
        """'Won 41-26', 'Lost 26-41', 'Drew 30-30'; None until it is played."""
        if not self.played:
            return None
        word = {WON: "Won", LOST: "Lost", DRAWN: "Drew"}.get(self.outcome or "")
        if self.our_score is None or self.their_score is None:
            # Scores are hidden for this grade, or it was a forfeit.
            return word or self.status_name or "Played"
        score = f"{self.our_score}-{self.their_score}"
        return f"{word} {score}" if word else score


@dataclass(frozen=True)
class Bye:
    """A round in which our team does not play."""

    round: str
    day: date | None


@dataclass(frozen=True)
class LadderRow:
    """One team's line on the ladder."""

    position: int
    team_id: str
    team: str
    played: int | None
    won: int | None
    lost: int | None
    drawn: int | None
    byes: int | None
    forfeits: int | None
    points: float | None          # competition points
    points_for: int | None
    points_against: int | None
    percentage: float | None


@dataclass(frozen=True)
class Record:
    """Wins and losses so far, counted from the fixture's results."""

    wins: int = 0
    losses: int = 0
    draws: int = 0
    points_for: int = 0
    points_against: int = 0
    streak: str = ""              # e.g. "W3" = won the last three

    @property
    def streak_text(self) -> str:
        """The streak in words: 'Won last 3', 'Lost last game', 'Drew last 2'."""
        if not self.streak:
            return ""
        word = {"W": "Won", "L": "Lost", "D": "Drew"}[self.streak[0]]
        count = int(self.streak[1:])
        return f"{word} last game" if count == 1 else f"{word} last {count}"

    @property
    def text(self) -> str:
        """'5-2' (wins-losses), or '5-2-1' when there have been draws."""
        base = f"{self.wins}-{self.losses}"
        return f"{base}-{self.draws}" if self.draws else base


@dataclass(frozen=True)
class TeamData:
    """Everything the entities show for one team."""

    team: Team
    games: tuple[Game, ...] = ()
    byes: tuple[Bye, ...] = ()
    ladder: tuple[LadderRow, ...] = field(default=())
    # Only for an entry that follows a player, and only once PlayHQ has
    # answered with their statistics.
    player: PlayerStats | None = None
    # The next opponent's season, scouted from their scoresheets.
    scouting: Scouting | None = None

    @property
    def ladder_row(self) -> LadderRow | None:
        """Our own line on the ladder, if the ladder lists us."""
        return next((row for row in self.ladder if row.team_id == self.team.id), None)


# ---- Reading PlayHQ's replies -------------------------------------------------


def _name(thing: Any) -> str:
    """The "name" of a PlayHQ object, or '' when the object is missing."""
    return str(thing.get("name") or "").strip() if isinstance(thing, dict) else ""


def _number(value: Any) -> float | None:
    """PlayHQ sends some numbers as text (e.g. latitude "-37.76312")."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _whole(value: Any) -> int | None:
    """A whole number, or None when PlayHQ sent nothing usable."""
    number = _number(value)
    return None if number is None else int(number)


def _date(text: Any) -> date | None:
    """'2026-12-12' -> date; anything unreadable -> None."""
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _time(text: Any) -> time | None:
    """'15:30:00' -> time; missing or unreadable -> None."""
    try:
        return time.fromisoformat(str(text))
    except ValueError:
        return None


def _zone(name: Any, fallback: tzinfo, zones: Mapping[str, tzinfo]) -> tzinfo:
    """The venue's time zone, e.g. 'Australia/Melbourne', else the fallback.

    Zones are looked up in `zones`, which the caller has already loaded:
    building one here would read the zone file from disk, and this runs on
    Home Assistant's event loop.
    """
    return zones.get(str(name), fallback) if name else fallback


def zone_names(rounds: list[dict]) -> set[str]:
    """Every time zone name PlayHQ gives for the games in these rounds.

    The caller loads each one (off the event loop) and passes them to
    parse_fixture.
    """
    names: set[str] = set()
    for round_ in rounds:
        for raw in (round_.get("fixture") or {}).get("games") or []:
            name = (raw.get("allocation") or {}).get("timezone")
            if name:
                names.add(str(name))
    return names


def _outcome(ours: dict, theirs: dict) -> str | None:
    """Did we win? Uses PlayHQ's own verdict, else compares the scores."""
    verdict = str((ours.get("outcome") or {}).get("value") or "").upper()
    # Seen in real data: WON and LOST. DRAW/TIE spellings are a guess.
    if verdict.startswith(("WON", "WIN")):
        return WON
    if verdict.startswith(("LOST", "LOSS")):
        return LOST
    if verdict.startswith(("DRAW", "TIE")):
        return DRAWN
    our_score, their_score = _whole(ours.get("score")), _whole(theirs.get("score"))
    if our_score is None or their_score is None:
        return None
    if our_score == their_score:
        return DRAWN
    return WON if our_score > their_score else LOST


def parse_team(raw: dict[str, Any]) -> Team:
    """Tidy the "discoverTeam" part of PlayHQ's fixture reply."""
    grade = raw.get("grade") or {}
    season = raw.get("season") or {}
    competition = season.get("competition") or {}
    return Team(
        id=str(raw["id"]),
        name=_name(raw),
        grade_id=str(grade.get("id") or ""),
        grade=_name(grade),
        club=_name(raw.get("organisation")),
        competition=_name(competition),
        association=_name(competition.get("organisation")),
        season=_name(season),
        season_status=str((season.get("status") or {}).get("value") or ""),
        scores_hidden=bool(grade.get("hideScores")),
    )


def parse_player_teams(raw: list[dict[str, Any]]) -> tuple[PlayerTeam, ...]:
    """Tidy PlayHQ's list of a player's teams, newest season first."""
    teams = []
    for row in raw:
        season = row.get("season") or {}
        competition = season.get("competition") or {}
        teams.append(
            PlayerTeam(
                id=str(row.get("id") or ""),
                name=_name(row),
                grade=_name(row.get("grade")),
                season=_name(season),
                season_start=str(season.get("startDate") or ""),
                season_status=str((season.get("status") or {}).get("value") or ""),
                competition_id=str(competition.get("id") or ""),
                competition=_name(competition),
                association=_name(competition.get("organisation")),
            )
        )
    teams.sort(key=lambda team: team.season_start, reverse=True)
    return tuple(team for team in teams if team.id)


# PlayHQ's names for the statistics we show. The 3-point name has not been
# seen in real data yet (junior scoresheets seen so far have none); it follows
# the pattern of the other two.
_STAT_FIELDS = {
    "APPEARANCE": "games",
    "TOTAL_SCORE": "points",
    "TOTAL_FOULS": "fouls",
    "1_POINT_SCORE": "free_throws",
    "2_POINT_SCORE": "two_pointers",
    "3_POINT_SCORE": "three_pointers",
}


def _stats(rows: Any) -> Stats:
    """Turn PlayHQ's list of {count, details: {value}} into Stats."""
    found: dict[str, int] = {}
    for row in rows or []:
        name = _STAT_FIELDS.get(str((row.get("details") or {}).get("value") or ""))
        count = _whole(row.get("count"))
        if name and count is not None:
            found[name] = count
    return Stats(**found)


def parse_player_stats(raw: dict[str, Any], team_id: str) -> PlayerStats | None:
    """Pick out a player's numbers with one team, plus their career totals.

    Returns None when PlayHQ sent nothing (hidden or unknown player). A
    player who has not yet played for the team gets a season of zeros.
    """
    if not raw:
        return None
    season = Stats()
    for block in raw.get("seasonStatistics") or []:
        for entry in block.get("statistics") or []:
            for team in entry.get("teamStatistics") or []:
                if (team.get("team") or {}).get("id") == team_id:
                    season = _stats(team.get("totalStatistics"))
    career = _stats((raw.get("careerStatistics") or {}).get("totalStatistics"))
    return PlayerStats(season=season, career=career)


def _line_stats(line: dict[str, Any]) -> Stats:
    """One scoresheet line's numbers.

    Same statistic names as the season totals, but each row is
    {count, type: {value}} here rather than {count, details: {value}}.
    """
    return _stats(
        [{"count": row.get("count"), "details": row.get("type")}
         for row in line.get("statistics") or []]
    )


def parse_game_stats(raw: dict[str, Any], profile_id: str) -> GameStats | None:
    """Find one player's line on a game's scoresheet.

    Returns None when the player is not on the sheet (did not play), or the
    game has no per-player numbers.
    """
    sheet = raw.get("statistics") or {}
    for side in ("home", "away"):
        for line in (sheet.get(side) or {}).get("players") or []:
            profile = (line.get("player") or {}).get("profile") or {}
            if profile.get("id") != profile_id:
                continue
            totals = _line_stats(line)
            return GameStats(
                game_id=str(raw.get("id") or ""),
                points=totals.points,
                fouls=totals.fouls,
                number=str(line.get("playerNumber") or ""),
            )
    return None


def current_teams(teams: tuple[PlayerTeam, ...]) -> tuple[PlayerTeam, ...]:
    """The teams to offer at setup: one per competition, the newest in each.

    Seasons under way come first, then ones about to start. If the player has
    neither (between seasons), every competition they have played in is
    offered with its latest team.
    """
    for wanted in (("ACTIVE", "UPCOMING"), None):
        newest: dict[str, PlayerTeam] = {}
        for team in teams:  # newest season first
            if wanted is None or team.season_status in wanted:
                newest.setdefault(team.competition_id, team)
        if newest:
            # ACTIVE before UPCOMING before the rest.
            rank = {"ACTIVE": 0, "UPCOMING": 1}
            return tuple(
                sorted(newest.values(), key=lambda t: rank.get(t.season_status, 2))
            )
    return ()


def pick_team(
    teams: tuple[PlayerTeam, ...], competition_id: str, current_id: str
) -> PlayerTeam | None:
    """Which team a followed player's entry should show now.

    Looks only at the chosen competition. A team whose season is under way
    wins; otherwise the team already being followed is kept while it still
    exists (so last season's results stay visible in the break), and a team
    in a season about to start takes over only when there is nothing else.
    Returns None when PlayHQ lists no team at all for that competition.
    """
    mine = [team for team in teams if team.competition_id == competition_id]
    active = [team for team in mine if team.season_status == "ACTIVE"]
    if active:
        # Two teams in one season is rare: stay with the one already shown.
        return next((team for team in active if team.id == current_id), active[0])
    current = next((team for team in mine if team.id == current_id), None)
    if current is not None:
        # Move on once the old season is over and the new one is published.
        upcoming = next((t for t in mine if t.season_status == "UPCOMING"), None)
        if upcoming is not None and current.season_status == "COMPLETED":
            return upcoming
        return current
    return mine[0] if mine else None


def _parse_game(
    raw: dict,
    round_: dict,
    team_id: str,
    fallback: tzinfo,
    zones: Mapping[str, tzinfo],
) -> Game:
    """One game from PlayHQ's reply, seen from team_id's side."""
    home, away = raw.get("home") or {}, raw.get("away") or {}
    # Finals placeholders have a name but no id, so they never match ours.
    is_home = home.get("id") == team_id
    status = raw.get("status") or {}
    allocation = raw.get("allocation") or {}
    court = allocation.get("court") or {}
    venue = court.get("venue") or {}

    # The date comes from the game; before a game is scheduled PlayHQ only
    # has the round's provisional date.
    dates = raw.get("dates") or []
    day = _date(dates[0]) if dates else _date(round_.get("provisionalDate"))
    clock = _time(allocation.get("time"))
    start = None
    if day and clock:
        zone = _zone(allocation.get("timezone"), fallback, zones)
        start = datetime.combine(day, clock, tzinfo=zone)

    result = raw.get("result") or {}
    ours = result.get("home" if is_home else "away") or {}
    theirs = result.get("away" if is_home else "home") or {}

    # "20 Example Road, Suburb VIC 3000"
    town = " ".join(
        str(venue[key]) for key in ("suburb", "state", "postcode") if venue.get(key)
    )
    address = ", ".join(part for part in (str(venue.get("address") or ""), town) if part)

    return Game(
        id=str(raw.get("id") or ""),
        round=_name(round_),
        finals=bool(round_.get("isFinalsRound")),
        day=day,
        start=start,
        status=str(status.get("value") or ""),
        status_name=str(status.get("name") or ""),
        home=_name(home),
        away=_name(away),
        is_home=is_home,
        opponent=_name(away if is_home else home),
        opponent_id=str((away if is_home else home).get("id") or ""),
        venue=_name(venue),
        court=_name(court),
        address=address,
        latitude=_number(venue.get("latitude")),
        longitude=_number(venue.get("longitude")),
        our_score=_whole(ours.get("score")),
        their_score=_whole(theirs.get("score")),
        outcome=_outcome(ours, theirs) if result else None,
    )


def _order(game: Game) -> tuple[date, time]:
    """Sort key: by date, then time; games with neither go last."""
    clock = game.start.timetz().replace(tzinfo=None) if game.start else time.max
    return (game.day or date.max, clock)


def parse_fixture(
    rounds: list[dict],
    team_id: str,
    fallback_zone: tzinfo,
    zones: Mapping[str, tzinfo] | None = None,
) -> tuple[tuple[Game, ...], tuple[Bye, ...]]:
    """Turn PlayHQ's rounds into (games in date order, byes).

    A round can hold several games (grading days) or none (a bye).
    zones maps each time zone name in the rounds (see zone_names) to its
    loaded zone. fallback_zone is used when PlayHQ gives no time zone for a
    game, or one that is not in zones.
    """
    zones = zones or {}
    games: list[Game] = []
    byes: list[Bye] = []
    for round_ in rounds:
        fixture = round_.get("fixture") or {}
        for raw in fixture.get("games") or []:
            # A team's fixture should only hold its own games; skip any other.
            sides = ((raw.get("home") or {}).get("id"), (raw.get("away") or {}).get("id"))
            if team_id in sides:
                games.append(_parse_game(raw, round_, team_id, fallback_zone, zones))
        if any(team.get("id") == team_id for team in fixture.get("byes") or []):
            byes.append(Bye(_name(round_), _date(round_.get("provisionalDate"))))
    games.sort(key=_order)
    return tuple(games), tuple(byes)


def parse_ladder(grade: dict[str, Any], team_id: str) -> tuple[LadderRow, ...]:
    """The ladder our team is on, top team first.

    A grade split into pools has one ladder per pool: we pick the one that
    lists our team. PlayHQ sends each ladder already in ranking order, so a
    row's position is simply its place in the list.
    """
    ladders = [x for x in grade.get("ladder") or [] if x.get("standings")]
    if not ladders:
        return ()
    chosen = next(
        (
            ladder
            for ladder in ladders
            if any((row.get("team") or {}).get("id") == team_id for row in ladder["standings"])
        ),
        ladders[0],
    )
    return tuple(
        LadderRow(
            position=place,
            team_id=str((row.get("team") or {}).get("id") or ""),
            team=_name(row.get("team")),
            played=_whole(row.get("played")),
            won=_whole(row.get("won")),
            lost=_whole(row.get("lost")),
            drawn=_whole(row.get("drawn")),
            byes=_whole(row.get("byes")),
            forfeits=_whole(row.get("forfeits")),
            points=_number(row.get("competitionPoints")),
            points_for=_whole(row.get("pointsFor")),
            points_against=_whole(row.get("pointsAgainst")),
            percentage=_number(row.get("percentage")),
        )
        for place, row in enumerate(chosen["standings"], start=1)
    )


# ---- Questions the entities ask ------------------------------------------------


def _ends(game: Game, length: timedelta) -> datetime | None:
    """When a game should be over (PlayHQ gives no end time)."""
    return game.start + length if game.start else None


def current_game(
    games: tuple[Game, ...], now: datetime, length: timedelta
) -> Game | None:
    """The game being played right now, judged by the clock."""
    for game in games:
        if game.start is None or game.called_off or game.played:
            continue
        if game.start <= now < game.start + length:
            return game
    return None


def next_game(
    games: tuple[Game, ...], now: datetime, length: timedelta
) -> Game | None:
    """The game to get ready for: the one on now, else the next one coming.

    Called-off games are skipped. A game with a date but no time yet counts
    until the end of its day.
    """
    for game in games:  # already in date order
        if game.called_off or game.played:
            continue
        ends = _ends(game, length)
        if ends is not None:
            if ends > now:
                return game
        elif game.day is not None and game.day >= now.date():
            return game
    return None


def last_result(games: tuple[Game, ...]) -> Game | None:
    """The most recent game that has been played."""
    return next((game for game in reversed(games) if game.played), None)


def games_on(games: tuple[Game, ...], day: date) -> tuple[Game, ...]:
    """Games on one date that are still going ahead."""
    return tuple(g for g in games if g.day == day and not g.called_off)


def season_record(games: tuple[Game, ...]) -> Record:
    """Count wins, losses, draws and points from the played games."""
    wins = losses = draws = points_for = points_against = 0
    run_of, run = "", 0
    for game in games:  # oldest first, so the streak ends at the latest game
        if game.outcome is None:
            continue
        wins += game.outcome == WON
        losses += game.outcome == LOST
        draws += game.outcome == DRAWN
        points_for += game.our_score or 0
        points_against += game.their_score or 0
        letter = {WON: "W", LOST: "L", DRAWN: "D"}[game.outcome]
        run = run + 1 if letter == run_of else 1
        run_of = letter
    return Record(
        wins=wins,
        losses=losses,
        draws=draws,
        points_for=points_for,
        points_against=points_against,
        streak=f"{run_of}{run}" if run_of else "",
    )


def poll_seconds(games: tuple[Game, ...], now: datetime, length: timedelta) -> int:
    """How long to wait before asking PlayHQ again.

    Usually half an hour. From an hour before a game until its score is in
    (or three hours after it should have ended) every five minutes.
    """
    for game in games:
        if game.start is None or game.called_off or game.played:
            continue
        if game.start - _BEFORE_GAME <= now <= game.start + length + _AFTER_GAME:
            return POLL_GAME
    return POLL_NORMAL


# ---- Scouting the next opponent ------------------------------------------------
#
# Built from the opponent's own scoresheets: every player line has a shirt
# number and that game's points (by 1, 2 and 3) and fouls. Players are only
# ever identified by shirt number here.

# A player needs this many games before they are called out in an insight.
_SCOUT_MIN_GAMES = 2
# "Fouls a lot": this many fouls a game, or 4+ fouls in this share of games.
_FOUL_PRONE_PER_GAME = 2.0
_FOUL_TROUBLE_SHARE = 1 / 3
# Below these, a grade scores too little for scorer or three-point insights
# to mean anything (seen in real under-7 data: "0.2 points a game, 100%").
_SCOUT_MIN_SCORER_PPG = 2.0
_SCOUT_MIN_TEAM_PPG_FOR_THREES = 15


@dataclass(frozen=True)
class SheetLine:
    """One player's line on one game's scoresheet."""

    number: str
    points: int = 0
    fouls: int = 0
    free_throws: int = 0
    two_pointers: int = 0
    three_pointers: int = 0


def parse_sheet_side(raw: dict[str, Any], side: str) -> tuple[SheetLine, ...]:
    """Every player line for one side ("home" or "away") of a scoresheet."""
    sheet = raw.get("statistics") or {}
    lines = []
    for line in (sheet.get(side) or {}).get("players") or []:
        totals = _line_stats(line)
        lines.append(
            SheetLine(
                number=str(line.get("playerNumber") or "?"),
                points=totals.points,
                fouls=totals.fouls,
                free_throws=totals.free_throws,
                two_pointers=totals.two_pointers,
                three_pointers=totals.three_pointers,
            )
        )
    return tuple(lines)


@dataclass(frozen=True)
class ScoutPlayer:
    """One opposing shirt number's numbers over the games scouted."""

    number: str
    games: int = 0
    points: int = 0
    fouls: int = 0
    free_throws: int = 0
    two_pointers: int = 0
    three_pointers: int = 0
    foul_trouble: int = 0     # games with 4 or more fouls
    fouled_out: int = 0       # games with 5 or more fouls
    share: float = 0.0        # share of the team's sheet points, 0 to 1

    @property
    def points_per_game(self) -> float:
        return round(self.points / self.games, 1) if self.games else 0.0

    @property
    def fouls_per_game(self) -> float:
        return round(self.fouls / self.games, 1) if self.games else 0.0


@dataclass(frozen=True)
class CommonOpponent:
    """A team both sides have played, with each side's winning margins."""

    team: str
    ours: tuple[int, ...]     # our score minus theirs, per game
    theirs: tuple[int, ...]   # the opponent's score minus theirs, per game


@dataclass(frozen=True)
class Scouting:
    """What the next opponent's season says about them."""

    opponent: str
    opponent_id: str
    games_played: int = 0
    games_scouted: int = 0    # played games with player lines on the sheet
    wins: int = 0
    losses: int = 0
    draws: int = 0
    points_for: float | None = None       # a game, where scores are known
    points_against: float | None = None
    form: str = ""            # latest results, oldest first, e.g. "WWLW"
    players: tuple[ScoutPlayer, ...] = ()  # most points a game first
    common: tuple[CommonOpponent, ...] = ()
    insights: tuple[str, ...] = ()

    @property
    def record(self) -> str:
        base = f"{self.wins}-{self.losses}"
        return f"{base}-{self.draws}" if self.draws else base


def _margins(margins: tuple[int, ...]) -> str:
    """(4, -2) -> 'won by 4, lost by 2'."""
    words = []
    for m in margins:
        words.append(f"won by {m}" if m > 0 else (f"lost by {-m}" if m < 0 else "drew"))
    return ", ".join(words)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _insights(s: Scouting, sheet_points: int) -> tuple[str, ...]:
    """Short, plain sentences for a player before the game."""
    if s.games_played == 0:
        return ("They haven't played a game yet this season.",)
    out: list[str] = []
    if s.points_for is not None:
        out.append(
            f"Record {s.record}"
            + (f", last {len(s.form)}: {' '.join(s.form)} (latest on the right)" if s.form else "")
            + f". They score {s.points_for:g} and concede {s.points_against:g} a game."
        )
    if s.games_scouted == 0:
        out.append("No scoresheets with player numbers yet, so no player insights.")
        return tuple(out)

    regulars = [p for p in s.players if p.games >= _SCOUT_MIN_GAMES]
    scorers = [p for p in regulars if p.points_per_game >= _SCOUT_MIN_SCORER_PPG]
    if scorers and sheet_points:
        top = scorers[0]
        out.append(
            f"#{top.number} is their main scorer: {top.points_per_game:g} points a game, "
            f"{round(top.share * 100)}% of their points ({_plural(top.games, 'game')})."
        )
        if len(scorers) > 1:
            second = scorers[1]
            pair = top.share + second.share
            if pair >= 0.6:
                out.append(
                    f"#{top.number} and #{second.number} score {round(pair * 100)}% of "
                    "their points between them. Slow those two down and they struggle."
                )
            elif second.points_per_game >= 4:
                out.append(
                    f"#{second.number} is next with {second.points_per_game:g} points a game."
                )
        if top.share < 0.25 and len(scorers) >= 4:
            out.append("Scoring is spread around: no one scores more than a quarter of their points.")

    prone = sorted(
        (
            p for p in regulars
            if p.fouls_per_game >= _FOUL_PRONE_PER_GAME
            or p.foul_trouble >= max(1, round(p.games * _FOUL_TROUBLE_SHARE))
        ),
        # Most foul trouble first (4+ fouls, then fouling out), then fouls a game.
        key=lambda p: (-(p.foul_trouble + p.fouled_out), -p.fouls_per_game),
    )
    for p in prone[:2]:
        extra = []
        if p.foul_trouble:
            extra.append(f"4+ fouls in {p.foul_trouble} of {p.games} games")
        if p.fouled_out:
            extra.append("fouled out " + ("once" if p.fouled_out == 1 else f"{p.fouled_out} times"))
        out.append(
            f"#{p.number} fouls a lot: {p.fouls_per_game:g} a game"
            + (f" ({', '.join(extra)})" if extra else "")
            + ". Driving at them could draw fouls."
        )

    shooters = sorted((p for p in s.players if p.three_pointers >= 2), key=lambda p: -p.three_pointers)
    for p in shooters[:2]:
        out.append(f"#{p.number} has made {p.three_pointers} three-pointers. Don't leave them open outside.")
    team_ppg = s.points_for if s.points_for is not None else (
        sheet_points / s.games_scouted if s.games_scouted else 0
    )
    if (
        not shooters
        and s.games_scouted >= 3
        and team_ppg >= _SCOUT_MIN_TEAM_PPG_FOR_THREES
        and not any(p.three_pointers for p in s.players)
    ):
        out.append("They haven't made a three-pointer all season, so pack the key.")

    line = max(s.players, key=lambda p: p.free_throws, default=None)
    if line is not None and line.free_throws >= 4:
        out.append(f"#{line.number} has made {line.free_throws} free throws, the most on their team.")

    for c in s.common[:3]:
        out.append(f"Both played {c.team}: they {_margins(c.theirs)}; we {_margins(c.ours)}.")
    return tuple(out)


def build_scouting(
    opponent: str,
    opponent_id: str,
    their_games: tuple[Game, ...],
    sheets: dict[str, tuple[SheetLine, ...]],
    our_games: tuple[Game, ...] = (),
    our_id: str = "",
) -> Scouting:
    """Scout an opponent from their fixture (seen from their side) and sheets.

    sheets maps a game id to the opponent's own lines on that game's sheet.
    our_games (seen from our side) finds teams both have played.
    """
    played = [g for g in their_games if g.played]
    scored = [g for g in played if g.our_score is not None and g.their_score is not None]
    record = season_record(tuple(played))
    letters = {WON: "W", LOST: "L", DRAWN: "D"}
    form = "".join(letters[g.outcome] for g in played if g.outcome)[-5:]

    totals: dict[str, dict[str, int]] = {}
    scouted = 0
    sheet_points = 0
    for game in played:
        lines = sheets.get(game.id) or ()
        if not lines:
            continue
        scouted += 1
        for line in lines:
            row = totals.setdefault(line.number, dict.fromkeys(
                ("games", "points", "fouls", "free_throws", "two_pointers",
                 "three_pointers", "foul_trouble", "fouled_out"), 0))
            row["games"] += 1
            row["points"] += line.points
            row["fouls"] += line.fouls
            row["free_throws"] += line.free_throws
            row["two_pointers"] += line.two_pointers
            row["three_pointers"] += line.three_pointers
            row["foul_trouble"] += line.fouls >= 4
            row["fouled_out"] += line.fouls >= 5
            sheet_points += line.points
    players = tuple(
        sorted(
            (
                ScoutPlayer(
                    number=number,
                    share=(row["points"] / sheet_points) if sheet_points else 0.0,
                    **row,
                )
                for number, row in totals.items()
            ),
            key=lambda p: (-p.points_per_game, -p.points, p.number),
        )
    )

    def margins(games: tuple[Game, ...] | list[Game], skip: set[str]) -> dict[str, tuple[str, list[int]]]:
        found: dict[str, tuple[str, list[int]]] = {}
        for g in games:
            if not g.played or g.our_score is None or g.their_score is None:
                continue
            if not g.opponent_id or g.opponent_id in skip:
                continue
            found.setdefault(g.opponent_id, (g.opponent, []))[1].append(g.our_score - g.their_score)
        return found

    skip = {opponent_id, our_id}
    ours, theirs = margins(our_games, skip), margins(played, skip)
    common = tuple(
        CommonOpponent(team=theirs[k][0], ours=tuple(ours[k][1]), theirs=tuple(theirs[k][1]))
        for k in theirs
        if k in ours
    )

    scouting = Scouting(
        opponent=opponent,
        opponent_id=opponent_id,
        games_played=len(played),
        games_scouted=scouted,
        wins=record.wins,
        losses=record.losses,
        draws=record.draws,
        points_for=round(sum(g.our_score for g in scored) / len(scored), 1) if scored else None,
        points_against=round(sum(g.their_score for g in scored) / len(scored), 1) if scored else None,
        form=form,
        players=players,
        common=common,
    )
    return replace(scouting, insights=_insights(scouting, sheet_points))


# ---- Live scores while a game is on --------------------------------------------
#
# Read from PlayHQ's live "game centre" service (the one the MyHoops app uses).
# Only a finished game has been seen in real data so far (December 2026): its
# status was FINAL, with break END_OF_PERIOD and a stopped clock at 00:00. The
# in-game values (status, clock status) are read loosely for that reason.

# How often to ask for the live score while a game is being watched.
POLL_LIVE = 20
# Start watching this long before tip-off (teams warm up; scorers start early)...
_LIVE_BEFORE = timedelta(minutes=15)
# ...and keep watching this long after the game should have ended, so a game
# that runs late is followed to the end and the final score stays up a while.
_LIVE_AFTER = timedelta(minutes=45)

# What the live sensor says.
LIVE_NO_GAME = "no_game"          # no game around now
LIVE_NOT_STARTED = "not_started"  # game soon, nothing scored yet
LIVE_ON = "live"                  # being played
LIVE_BREAK = "break"              # quarter time, half time...
LIVE_FINAL = "final"              # over
LIVE_CALLED_OFF = "called_off"    # cancelled, postponed, abandoned
LIVE_STATES = (
    LIVE_NO_GAME, LIVE_NOT_STARTED, LIVE_ON, LIVE_BREAK, LIVE_FINAL, LIVE_CALLED_OFF
)

# Short names for periods, e.g. for a "Q1 Q2 Q3 Q4" row on a scoreboard.
_PERIOD_SHORT = {
    "FIRST_HALF": "H1",
    "SECOND_HALF": "H2",
    "FIRST_QUARTER": "Q1",
    "SECOND_QUARTER": "Q2",
    "THIRD_QUARTER": "Q3",
    "FOURTH_QUARTER": "Q4",
}
# The usual name for a break after a given period.
_BREAK_NAME = {
    "FIRST_HALF": "Half time",
    "FIRST_QUARTER": "Quarter time",
    "SECOND_QUARTER": "Half time",
    "THIRD_QUARTER": "Three-quarter time",
}


@dataclass(frozen=True)
class LivePeriod:
    """One period's points for each side."""

    period: str                   # PlayHQ's value, e.g. FIRST_HALF
    label: str                    # short name, e.g. H1 or Q3
    home: int | None
    away: int | None


@dataclass(frozen=True)
class LivePlayer:
    """One player's numbers so far in a game being played."""

    number: str                   # shirt number, e.g. "8"
    name: str                     # as PlayHQ shows it in the app
    profile_id: str               # PlayHQ profile id, to find the followed player
    points: int
    fouls: int


@dataclass(frozen=True)
class LiveGame:
    """One game as it stands right now."""

    game_id: str
    state: str                    # one of LIVE_STATES
    status: str                   # PlayHQ's raw status, e.g. FINAL
    period: str                   # e.g. "1st Half" ("" before tip-off)
    period_value: str             # e.g. FIRST_HALF
    clock: str                    # game clock as last reported, e.g. "07:42"
    clock_running: bool           # the clock was running when last reported
    clock_updated: datetime | None
    break_name: str               # e.g. "Half time" during a break, else ""
    home_score: int | None
    away_score: int | None
    periods: tuple[LivePeriod, ...] = ()
    last_event: datetime | None = None
    updated: datetime | None = None
    # PlayHQ's own words, kept so real in-game values can be checked later.
    raw_break: str = ""
    raw_clock_status: str = ""
    # Each player's points and fouls so far, in PlayHQ's order (empty for a
    # game scored on paper, or before the scorer has entered the players).
    home_players: tuple[LivePlayer, ...] = ()
    away_players: tuple[LivePlayer, ...] = ()


def _total(rows: Any) -> int | None:
    """The TOTAL_SCORE count from a list of statistics, if there is one."""
    for row in rows or ():
        if ((row or {}).get("type") or {}).get("value") == "TOTAL_SCORE":
            return _whole(row.get("count"))
    return None


def _instant(value: Any) -> datetime | None:
    """A PlayHQ time: ISO text ("2026-12-08T06:14:51Z") or milliseconds as text."""
    if value in (None, ""):
        return None
    text = str(value)
    try:
        if text.isdigit():
            return datetime.fromtimestamp(int(text) / 1000, tz=UTC)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None


def _short_period(value: str) -> str:
    """FIRST_HALF -> H1; anything unknown -> 'Overtime 1' style title case."""
    return _PERIOD_SHORT.get(value) or value.replace("_", " ").title()


def _live_players(side: Any) -> tuple[LivePlayer, ...]:
    """One side's player lines from the live reply's statistics block.

    Each line is {playerNumber, name, profileID, statistics: [{count, type:
    {value}}]}, the same statistic names as a finished scoresheet.
    """
    players = []
    for line in (side or {}).get("players") or ():
        if not isinstance(line, dict):
            continue
        totals = _line_stats(line)
        players.append(
            LivePlayer(
                number=str(line.get("playerNumber") or ""),
                name=str(line.get("name") or "").strip(),
                profile_id=str(line.get("profileID") or ""),
                points=totals.points,
                fouls=totals.fouls,
            )
        )
    return tuple(players)


def parse_live(raw: dict[str, Any]) -> LiveGame | None:
    """Tidy the live service's reply for one game. None if it sent nothing."""
    if not raw or not raw.get("id"):
        return None
    status = str(raw.get("status") or "").upper()
    clock = raw.get("clock") or {}
    result = raw.get("result") or {}
    home = result.get("home") or {}
    away = result.get("away") or {}

    # Per-period scores, in the order PlayHQ lists them, both sides side by side.
    by_period: dict[str, list[int | None]] = {}
    for index, side in enumerate((home, away)):
        for row in side.get("periods") or ():
            value = ((row or {}).get("period") or {}).get("value")
            if value:
                by_period.setdefault(value, [None, None])[index] = _total(
                    row.get("statistics")
                )
    periods = tuple(
        LivePeriod(value, _short_period(value), scores[0], scores[1])
        for value, scores in by_period.items()
    )

    home_score = _total(home.get("statistics"))
    away_score = _total(away.get("statistics"))
    period_value = str(clock.get("periodValue") or "")
    on_break = str(raw.get("break") or "")
    last_event = _instant(raw.get("lastEventRecordedAt"))

    if any(word in status for word in _CALLED_OFF):
        state = LIVE_CALLED_OFF
    elif status in ("FINAL", "COMPLETED", "COMPLETE"):
        state = LIVE_FINAL
    elif status in ("UPCOMING", "SCHEDULED", "NOT_STARTED"):
        # Said outright: trust it over whatever the clock has been set to.
        state = LIVE_NOT_STARTED
    elif last_event is None and not home_score and not away_score and not period_value:
        state = LIVE_NOT_STARTED
    elif on_break:
        state = LIVE_BREAK
    else:
        state = LIVE_ON

    break_name = ""
    if state == LIVE_BREAK:
        break_name = _BREAK_NAME.get(period_value) or on_break.replace("_", " ").capitalize()

    return LiveGame(
        game_id=str(raw["id"]),
        state=state,
        status=status,
        period=str(clock.get("period") or ""),
        period_value=period_value,
        clock=str(clock.get("time") or ""),
        # "RESUME" is the last thing done to the clock; a stopped clock is
        # expected to say something like PAUSE or STOP. Only while play is on.
        clock_running=state == LIVE_ON and str(clock.get("status") or "").upper() == "RESUME",
        clock_updated=_instant(clock.get("lastUpdatedAt")),
        break_name=break_name,
        home_score=home_score,
        away_score=away_score,
        periods=periods,
        last_event=last_event,
        updated=_instant(raw.get("updatedAt")),
        raw_break=on_break,
        raw_clock_status=str(clock.get("status") or ""),
        home_players=_live_players((raw.get("statistics") or {}).get("home")),
        away_players=_live_players((raw.get("statistics") or {}).get("away")),
    )


def live_window_game(
    games: tuple[Game, ...], now: datetime, length: timedelta
) -> Game | None:
    """The game to follow live right now, if any.

    From 15 minutes before tip-off until 45 minutes after it should have
    ended. A game already marked played still counts inside that window, so
    the final score stays on show for a while.
    """
    for game in games:
        if game.start is None or game.called_off:
            continue
        if game.start - _LIVE_BEFORE <= now <= game.start + length + _LIVE_AFTER:
            return game
    return None
