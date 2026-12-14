"""Turns PlayHQ's raw fixture and ladder replies into tidy objects.

Everything here is plain Python with no Home Assistant imports, so it can be
unit-tested on its own (see tests/test_model.py). Every function that depends
on the time is given "now" by the caller, which keeps the tests repeatable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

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


def _zone(name: Any, fallback: tzinfo) -> tzinfo:
    """The venue's time zone, e.g. 'Australia/Melbourne', else the fallback."""
    try:
        return ZoneInfo(str(name)) if name else fallback
    except (KeyError, ValueError, OSError):
        return fallback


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
            # Same statistic names as the season totals, but each row is
            # {count, type: {value}} here rather than {count, details: {value}}.
            totals = _stats(
                [{"count": row.get("count"), "details": row.get("type")}
                 for row in line.get("statistics") or []]
            )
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


def _parse_game(raw: dict, round_: dict, team_id: str, fallback: tzinfo) -> Game:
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
        zone = _zone(allocation.get("timezone"), fallback)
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
    rounds: list[dict], team_id: str, fallback_zone: tzinfo
) -> tuple[tuple[Game, ...], tuple[Bye, ...]]:
    """Turn PlayHQ's rounds into (games in date order, byes).

    A round can hold several games (grading days) or none (a bye).
    fallback_zone is used when PlayHQ gives no time zone for a game.
    """
    games: list[Game] = []
    byes: list[Bye] = []
    for round_ in rounds:
        fixture = round_.get("fixture") or {}
        for raw in fixture.get("games") or []:
            # A team's fixture should only hold its own games; skip any other.
            sides = ((raw.get("home") or {}).get("id"), (raw.get("away") or {}).get("id"))
            if team_id in sides:
                games.append(_parse_game(raw, round_, team_id, fallback_zone))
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
