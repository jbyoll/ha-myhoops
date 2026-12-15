# MyHoops for Home Assistant

Brings a community basketball team from **MyHoops** (the PlayHQ basketball app
used by Basketball Victoria, WA, ACT and Tasmania) into Home Assistant: a
calendar of every game, the next game with its venue and court, the last
result, the ladder position and the season record.

Unofficial. Not affiliated with or endorsed by PlayHQ or any basketball body.
It only reads public data; there is no sign-in and nothing is ever written.

> **Status: early release.** The PlayHQ calls and the fixture/ladder handling
> have been checked against live data. The Home Assistant side is new and has
> had little real-world use yet. Please open an issue with what you see.

## What you get

Each player or team you add becomes a device with:

| Entity | What it shows |
|---|---|
| `calendar.<team>_fixture` | Every game with its venue, court and address as the location. Played games show the score in the title. Byes and games without a time yet appear as all-day entries. On while a game is being played. |
| `sensor.<team>_next_game` | Start time of the next game. Attributes: opponent, home or away, round, date, time, venue, court, address, latitude and longitude. |
| `sensor.<team>_next_opponent` | Who the next game is against. |
| `sensor.<team>_last_result` | For example "Won 41-26". Attributes give both scores, the opponent and the round. |
| `sensor.<team>_ladder_position` | Place on the ladder. Attributes: played, won, lost, points, percentage, and the whole ladder as a list. |
| `sensor.<team>_wins_and_losses` | Wins-losses so far, e.g. "5-2" means 5 wins and 2 losses (a third number is draws). Attributes: the current streak in words ("Won last 3"), team points for and against, games left, club, grade, competition and season. |
| `sensor.<team>_next_opponent_scouting` | A scouting report on the next opponent, from their own scoresheets this season (see below). The state is how many of their games had player numbers to go on. |
| `binary_sensor.<team>_game_today` | On for the whole of a game day. Attributes give the time, opponent, venue and court. |
| `sensor.<team>_last_update` | When PlayHQ last answered (diagnostic). |

When you follow a player you also get their own numbers:

| Entity | What it shows |
|---|---|
| `sensor.<name>_points_last_game` / `_fouls_last_game` | What the player scored and fouled in the team's latest game, from the scoresheet. Unknown if they did not play. Attributes: opponent, date, result and shirt number. |
| `sensor.<name>_points_this_season` | Points scored for the current team this season. Attributes: games, points per game, fouls, free throws, two-pointers and three-pointers. |
| `sensor.<name>_fouls_this_season` | Fouls for the current team this season. Attributes: games, fouls per game and career fouls. |
| `sensor.<name>_career_points` | Points scored in every season on PlayHQ. |

Not available, because PlayHQ does not hold it: training sessions.

## Live scores

While a game is on, the live score is read from the same live service the
MyHoops app uses, every 20 seconds. This only happens from 15 minutes before
tip-off until 45 minutes after the game should have ended; the rest of the
time no live calls are made. The score only moves if the scorer at the court
is entering it in PlayHQ as the game goes.

| Entity | What it shows |
|---|---|
| `sensor.<team>_live_game` | `no_game`, `not_started`, `live`, `break`, `final` or `called_off`. Attributes: both team names, home or away, both scores, our and their score, period (e.g. "2nd Half"), game clock as last reported, whether it was running, break name ("Half time"), a list of per-period scores for a scoreboard card, and each player's points and fouls so far (`our_players` with names, `their_players` by shirt number, top scorers first), both teams' foul totals, and the followed player's own line (`player`). |
| `sensor.<team>_live_score_us` / `_live_score_them` | Our and their score during the game (unknown when there is no game). |
| `sensor.<team>_live_points_player` / `_live_fouls_player` | Only when the entry follows a player: their points and fouls so far in the game (unknown when there is no game, or the scorer has not entered them). Handy for a "she scored!" notification. |

When the live service says the game is over, the fixture is read again at once
so "last result" and the ladder catch up straight away.

## Scouting the next opponent

PlayHQ's public scoresheets list every player on both sides by shirt number,
with their points (free throws, twos and threes) and fouls. The scouting
sensor reads the next opponent's sheets for the season so far and sums them
up per shirt number. Attributes:

- `insights`: short sentences to pass on before the game, for example
  "#32 is their main scorer: 9.8 points a game, 36% of their points (8 games)."
  or "#15 fouls a lot: 2.3 a game (4+ fouls in 3 of 7 games, fouled out once)."
  They also cover three-point shooters, free throws, recent form, and teams
  you have both played.
- `players`: one line per shirt number: games, points a game, share of the
  team's points, fouls a game, games with 4+ fouls, games fouled out, free
  throws, twos and threes. Most points a game first.
- `opponent`, `record`, `form`, `points_for`, `points_against`, `games_played`,
  `common_opponents`.

Players are only identified by shirt number; no names are requested. Junior
seasons are short, so read these as hints: every line says how many games it
is based on. Some grades hide scores or leave sheets empty; then there is
less to go on.

The report is refreshed every six hours. Each finished game's sheet is read
once and kept, so after the first check this costs one or two requests.
To see a report without Home Assistant:
`python tools/scout_check.py <team-id>` (the 8-character code at the end of a
team's PlayHQ page address).

## Requirements

- The team plays in a competition run on PlayHQ by **Basketball Victoria,
  Basketball WA, Basketball ACT or Basketball Tasmania** (the same four that
  MyHoops covers).
- Home Assistant 2026.12 or newer.

## Install

1. In HACS, search for **MyHoops** and download it. (If it is not listed yet,
   add `https://github.com/jbyoll/ha-myhoops` as a custom repository of type
   **Integration** first.)
2. Restart Home Assistant.
3. **Settings > Devices & services > Add integration > MyHoops.**
4. Choose **Follow a player** or **Follow a team** (below).

Add the integration again for each extra player or team.

### Follow a player (recommended)

Type the player's first and last name as registered with their club and pick
them from the results. The device is named "<First name> basketball" and
shows whichever team that player is in. PlayHQ gives a team a new identity
every season; a followed player's new team is picked up by itself (checked
every six hours), so entities, dashboards and automations carry on unchanged.

A player in more than one competition (say domestic and representative) is
asked which one to show; add the integration again for the other.

This uses PlayHQ's public player search, the same one on its website. The
name is sent to PlayHQ during setup. If a player's profile is hidden, follow
the team instead.

### Follow a team

Choose the state body, type part of the club's name, then pick the club, the
season and the team. When the season ends (`season_status` on the season
record sensor becomes `COMPLETED`), open the integration, choose
**Reconfigure** and pick the new season's team.

## Options

**Settings > Devices & services > MyHoops > Configure**

| Option | Default | Notes |
|---|---|---|
| Length of a game | 50 minutes | PlayHQ gives a start time but no end time. This sets how long games last in the calendar. |
| Calendar link for Apple, Outlook or Google | off | A private link to subscribe to. See below. |
| Write the games into an iCloud calendar | off | For a player with no iPad or Mac. Asks for their Apple Account. See below. |

### Games in Apple, Outlook or Google Calendar

Turn on **Calendar link for Apple, Outlook or Google** under Configure. The
next page shows a private link (it is shown again each time you open
Configure). Subscribe to it:

- **iPhone or iPad:** Settings > Apps > Calendar > Calendar Accounts > Add
  Account > Other > Add Subscribed Calendar, with **iCloud** as the account.
  On a Mac: File > New Calendar Subscription.
- **A child's Apple Watch:** subscribe on a device signed in to the child's
  own Apple Account (their iPad), with iCloud as the account. iCloud fetches
  the feed and sends it to the watch. No such device? Use the iCloud option
  below instead.
- **Outlook:** Add calendar > Subscribe from web.
- **Google Calendar (web):** Other calendars > + > From URL.

The feed holds the same games and byes as the Home Assistant calendar. Each
game starts with a 🏀, has the venue, court and address with a map pin, the
competition, grade and season, a directions link, and the score once played.
Games carry a reminder 30 minutes before; on Apple devices it only sounds if
**Remove Alerts** is turned off for the subscription (Settings > Apps >
Calendar > Calendar Accounts > Subscribed Calendars).

### Games straight into a player's iCloud (no iPad needed)

Subscribing needs a device signed in to the player's Apple Account. If there
is none (only an Apple Watch, or the iPad is broken), Home Assistant can write
the games into their iCloud itself. iCloud then sends them to their iPhone and
Apple Watch within minutes, and the 30-minute reminder always works.

1. Sign in to the player's account at
   [account.apple.com](https://account.apple.com), open **Sign-In and
   Security > App-Specific Passwords** and make one called Home Assistant.
   Child accounts can make them; it needs the account's two-factor sign-in.
2. Under **Configure**, tick **Write the games into an iCloud calendar**, then
   enter the Apple Account email, that password and a calendar name (default
   **Basketball**). The login is checked before it is saved.

An app-specific password opens the whole iCloud account, not just Calendar. It
is kept in Home Assistant only, never logged, and can be revoked at
account.apple.com at any time. Changing the Apple Account password revokes it
too; Home Assistant then shows a Repairs warning until a new one is entered.
Only events Home Assistant wrote are ever changed or removed, and only games
that changed are sent again.

PlayHQ can send its own calendar too (through ECAL). This one also shows byes,
results in the title, games whose time is not out yet, and keeps following a
player into their next season's team.

Things to know:

- **Home Assistant must be reachable from the internet.** Apple, Outlook and
  Google fetch the link from their own servers, so it needs Home Assistant
  Cloud remote access or an external URL (Settings > System > Network).
  Without one, the link only works on your home network, and Configure says so.
- **The link is the password.** Calendar apps cannot sign in, so anyone with
  the link can see where and when the games are. If it leaks, tick **Replace
  the link** in Configure; the old link stops working. Turning the option off
  stops it too.
- **Updates are not instant.** Apple re-reads the feed about every hour;
  Outlook and Google take several hours, sometimes a day. For a time change
  on game day, Home Assistant's own calendar and sensors are quicker.

## Example: game-day reminder

```yaml
automation:
  - alias: "Basketball: game today"
    trigger:
      - platform: time
        at: "08:00:00"
    condition:
      - condition: state
        entity_id: binary_sensor.sam_basketball_game_today
        state: "on"
    action:
      - service: notify.mobile_app_phone
        data:
          title: "Basketball today"
          message: >-
            {{ state_attr('binary_sensor.sam_basketball_game_today', 'time') }}
            v {{ states('sensor.sam_basketball_next_opponent') }} at
            {{ state_attr('sensor.sam_basketball_next_game', 'venue') }},
            {{ state_attr('sensor.sam_basketball_next_game', 'court') }}.
```

## Good to know

- **Privacy.** No account is used. Home Assistant asks PlayHQ for one team's
  public fixture and ladder, and for a followed player's list of teams; no
  other service is contacted, except Apple's iCloud when the iCloud option is
  on. The calendar link, when turned on, lets anyone who has it see the
  fixture.
- **PlayHQ has no documented public API for this.** The integration makes the
  same calls as the public PlayHQ website, so a PlayHQ update can break it.
- **Scouting** asks PlayHQ for the next opponent's fixture and each of their
  game scoresheets: about ten requests the first time, then one or two every
  six hours.
- **How often it checks.** Every 30 minutes; every 5 minutes from an hour
  before a game until the score is in. During a game the live score is read
  every 20 seconds (see [Live scores](#live-scores)).
- **Outages.** If PlayHQ is down, the entities keep showing the last fixture;
  check "Last update" to see how old it is. A problem reading the ladder never
  affects the fixture.
- **Young grades.** Some grades publish no scores or ladder. The fixture still
  works; the result shows as "Final" and the ladder position stays unknown.
- **Not yet seen in real data:** postponed, cancelled and forfeited games,
  finals, grades with hidden scores, and a followed player changing team at
  the start of a season. They are handled on a best guess.

## Development

`api.py`, `model.py` and `ics.py` do not import Home Assistant, so the tests need only
Python and aiohttp:

```
python -m unittest discover -s tests -v
```

`python tools/live_check.py "club name" "team name"` runs the same code
against the real PlayHQ site and prints the fixture and ladder.

## License

MIT. See [LICENSE](LICENSE).
