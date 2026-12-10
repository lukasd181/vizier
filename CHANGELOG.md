# Changelog

All notable changes to Vizier. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- **`plan_districts`:** ranks tiles for the Industrial Zone (paired with the
  Aqueduct next to it), the Aqueduct and the Government Plaza in every city.
  Legal tiles and adjacency come from the game's placement screen calls
  (`GetOperationTargets`, `GetAdjacencyYield`) once a district is unlocked;
  before that they follow the loaded ruleset's adjacency tables, marked as
  estimates. Shows Factory/Power Plant reach, the tile given up, and can pin
  the picks with district icons.
- **`plan_districts` for any district** ("campus", "theater", "commercial
  hub", "harbor", "encampment"...): best tiles per city plus the best partner
  district to place beside it (Theater + Entertainment Complex, Commercial Hub
  + Harbor, Industrial Zone + Aqueduct/Dam, anything + Government Plaza).
- Estimates now follow every placement rule in the ruleset (Harbor and Water
  Park on coast next to land, Encampment away from the city centre, Dam on
  floodplains, Aerodrome and Spaceport on flat land, no district on a luxury or
  strategic resource) and count rivers, wonders, natural wonders and sea
  resources for adjacency. Rivers are shown on candidate tiles.
- **Leader playbooks** (`src/vizier/playbooks/`): curated strategy for
  America's Bull Moose Teddy, Rough Rider Teddy and Abraham Lincoln,
  paraphrased from Zigzagzigal's America guide, with ability numbers checked
  against the game's rules. Each has per-era goals, picks (governments,
  policies, wonders, pantheon, city-states, Great People), counters, and
  milestones checked live against your game.
- **`get_leader_guide`:** your leader's playbook with a live checklist (done,
  overdue, next), or any leader's on request; `against=true` adds how to play
  against them. Prompt `leader-coach`.
- **`civ_wiki`:** any leader's or civ's abilities, unique units, buildings,
  districts, improvements, start bias and AI agenda, read from the running
  game's rules and text and cached in SQLite for use with the game closed.
- **`find_appeal_tiles`:** Bull Moose Teddy's +2 science / +2 culture tiles,
  the ones 1-2 appeal short, and what would close the gap.
- **`plan_city_states`:** where the next Trader and envoys do the most; as
  Rough Rider Teddy, trade routes first so envoys count double.
- Rule `leader_plan`: flags the most important overdue milestone for the
  leader you're playing (info level).
- Explored tiles out of sight now show woods and other features, rivers and
  appeal, as the game's own tooltip does (PlotToolTip.lua checks only
  IsRevealed). Before, Vizier hid them and could suggest settling on woods.
- `rank_settle_spots` for Bull Moose Teddy never offers woods or Breathtaking
  tiles as the city tile and scores nearby Breathtaking tiles next to
  mountains or woods; for every leader it flags sites whose woods settling
  would clear.
- The snapshot now carries your leader type (the two Teddys share a name),
  civ type and era.
- The turn review lists what each city already has (buildings and districts).

- **Windows installer:** double-click `Install-Vizier.bat`. It finds or
  installs Python, installs Vizier into `%LOCALAPPDATA%\Vizier` without admin
  rights, offers a `vizier` command, then runs `vizier setup` and `vizier
  doctor`. CI runs it end to end on Windows.
- **[SETUP.md](SETUP.md):** a step-by-step setup guide, Windows first, with
  troubleshooting, updating and uninstalling.
- `vizier setup` and `vizier doctor` on Windows: check for the Civ VI SDK
  (searching every Steam library), warn when FireTuner is open, point to the
  in-game Tuner option, refuse to run from WSL, find Documents moved to
  OneDrive, and find Claude Desktop's config when it's a packaged app.

### Removed
- The single-player guard. Vizier no longer checks the game mode before
  querying. Civ 6 itself disables the FireTuner port in multiplayer, LAN and
  hotseat games (per civ6-mcp's research), so in practice it still only
  connects to single-player games.

## [0.1.0] — 2026-11-22

The first release: the MVP and v2 quick wins from *Civ 6 Mentor MCP:
High-Value Asks & Features*.

### Added
- **Turn watcher:** `get_turn_review` runs 28 deterministic rules every turn,
  ranks them by severity (and by root cause early in the game), and shows at
  most 3. Each review also lists cities, units, research, civics and era score.
  `explain_alert` shows the data behind an alert; `dismiss_alert` snoozes it,
  and rules you keep dismissing retire.
- **Rules:** rival victory with turns-to-win; loyalty, amenities, housing and
  idle production; idle gold and faith; unused trade routes; exploration and
  expansion benchmarks (CivBench minimum or a pro pace); late districts;
  civilians at risk; barbarian camps; military balance; passive diplomacy;
  overdue plans; victory-path viability; era score; amenity thresholds; spare
  luxuries; settling without amenities; eureka guard; district cost lock-in;
  Serfdom and God King swaps; unused governor titles; data-sanity checks.
- **Fix-it options:** `get_amenity_options`, `get_loyalty_options` and
  `get_housing_options` list every fix with gain, turns and cost, plus the
  fastest combination.
- **Map:** `get_tile`, `get_tiles` (fog-filtered), `highlight_tiles` with
  map tacks showing the game's own district, improvement, building and unit
  icons, `clear_highlights`, `find_park_sites` (the engine's own park rule)
  and `rank_settle_spots` (legal sites scored by yields, water, luxuries and
  Campus adjacency, with the game's settler-advisor picks flagged).
- **Planning:** goals with help levels and pace, auto-checked commitments,
  `get_rivals`, and `get_game_review` for post-game analysis.
- **Prompts and skills:** `turn-check`, `plan-victory`, `war-check`,
  `post-game-review`, as MCP prompts and Claude Code skills.
- **Fog of war, enforced twice:** filtered in the Lua at the source and again
  in Python, with leak tests on planted hidden data.
- **Standalone FireTuner client** (`tuner.py`, adapted from civ6-mcp, MIT).
- **Live rule tables:** amenity, housing and luxury values are read from the
  running game's rule set. `gamedata.py` holds REA-verified fallbacks
  (evidence in `docs/game-data-evidence.md`).
- **`vizier setup`:** turns on the tuner, installs the in-game panel mod and
  registers Claude Desktop. Asks before each change and backs up edited files.
- **`vizier doctor`:** read-only checks of Python, the tuner setting, the mod,
  the game connection, the tuner port's exposure, the Claude Desktop entry and
  the database.
- **Paths for macOS, Windows and Linux**, overridable with `VIZIER_APPOPTIONS`
  and `VIZIER_MODS_DIR`.
- **VizierAlerts mod:** an optional in-game panel showing the top 3 alerts.
- **Memory** in SQLite at `~/.vizier/vizier.sqlite3`. Data from the
  pre-rename `~/.chancellor/` location is carried over automatically.
- **CI:** tests on macOS, Windows and Linux with Python 3.12 and 3.13.

### Known limitations
- Verified live on macOS only; Windows and Linux are untested on real
  machines.
- Needs the FireTuner debug port, which disables achievements.
- Tile output doesn't report rivers yet.

[0.1.0]: https://github.com/lukasd181/the-chancellor/releases/tag/v0.1.0
