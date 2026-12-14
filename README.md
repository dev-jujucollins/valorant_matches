# Valorant Matches

Follow the Valorant Champions Tour from a Textual dashboard, one-shot terminal
commands or a native macOS menu bar app. The three views share VLR data, local
times, favorite teams, cache files and reminder history.

## Start here

Launch the dashboard from this checkout with Python 3.13 or later and
[uv](https://docs.astral.sh/uv/).

```bash
uv sync --locked
uv run vct
```

The first refresh loads event listings and match times. Later refreshes reuse
cached timestamps. A redirected dashboard prints one snapshot and exits.
The original `uv run valorant-matches` browser and its flags remain available.

```bash
uv run vct follow "Paper Rex"
uv run vct today --timezone America/Los_Angeles
uv run vct live --watch
uv run vct tomorrow --favorites
uv run vct team "Paper Rex"
uv run vct h2h "Paper Rex" Fnatic --season 2026
uv run vct results --limit 8 --hide-scores
uv run vct calendar --favorites -o matches.ics
```

## Dashboard

Home shows live matches, followed teams, today's remaining schedule,
upcoming fixtures, the five most recent results and upcoming tournaments.
Each match appears once on Home. The Live, My teams, Today, Next, Results
and Events tabs let you browse the same schedule by category. Wider terminals
show a preview alongside the schedule.

| Control | Action |
|---|---|
| Left / Right or Tab / Shift+Tab | Switch views |
| Up / Down | Select a match or tournament |
| Enter / Esc | Open details or go back |
| 1 / 2 | Follow or unfollow the first or second team in the saved profile |
| W | Open the first broadcast or replay, falling back to the VLR match page |
| O | Open the match or event on VLR |
| S | Toggle score hiding for this session |
| N | Toggle desktop reminders for this session |
| R | Reload discovery and listings |
| Q | Quit |

Use `--interval 90` to change automatic refresh from 60 seconds. The minimum
is 10 seconds. A refresh never starts while another is running. A failed update
leaves the previous dashboard visible and shows a warning.

## Short commands

The examples below use the installed command. In a checkout, prepend `uv run`.
The short commands cover all discovered VCT regions unless you pass `-r` or
`--event`. Use `--season YEAR` to narrow the event index to one season.

| Command | What it shows |
|---|---|
| `vct` or `vct dashboard` | Refreshing home screen |
| `vct live` | Live scores and direct Twitch or YouTube links when VLR posts them |
| `vct today`, `vct tomorrow` | Matches with confirmed starts on that local date |
| `vct upcoming` | Scheduled matches including known teams with undecided opponents |
| `vct results --limit 20` | Most recent finished matches, newest first. Defaults to 10 without `--limit` |
| `vct follow Fnatic`, `vct unfollow Fnatic` | Add or remove an exact team name, ignoring case |
| `vct favorites` | Followed teams across indexed events |
| `vct team LOUD` | Schedule and history by partial name |
| `vct h2h LOUD Sentinels` | Completed series between two teams and their win/loss records |
| `vct --list-regions` | Event names, numeric IDs and region aliases |
| `vct standings --season 2026 --event 2860` | Published group standings when available, otherwise event totals |
| `vct bracket --season 2026 --event 2766` | Matches grouped by VLR round, including open slots, plus a source bracket link |
| `vct match 753455` or `vct stats 753455` | Broadcasts or replays, map scores and combined player ACS, kills, deaths and assists |
| `vct today --export json -o -` | Match data on stdout for scripts. CSV is supported too |
| `vct calendar --favorites -o matches.ics` | Calendar file for upcoming matches with confirmed starts |
| `vct feed` | Versioned JSON used by the menu app |

Add `--watch` to a schedule query to repeat it until Ctrl+C. For example,
`vct live -r emea --watch --interval 30` checks EMEA every 30 seconds after
the previous query finishes. Export JSON or CSV from a single query without
`--watch`. The dashboard refreshes automatically.

History covers matches in the selected VCT event index. Use full names for
head-to-head searches to avoid accidental partial matches. An unfiltered
`standings --event ID` uses VLR's published group tables when available.
When tables are unavailable or when comparing multiple events, records total
all stages within each event and sort by wins, losses, map differential and
team name. The event link opens VLR's full bracket and tiebreak information.

The dashboard limits ordinary future fixtures to roughly two weeks and
keeps more distant followed matches. Use `vct upcoming` for the entire indexed
schedule. Calendar export is a one-time snapshot. It uses stable match IDs,
UTC starts and an estimated two-hour duration. Re-export after reschedules.

## Spoilers and reminders

```bash
vct config set hide-scores true
vct config set notifications true
vct follow Sentinels
vct favorites --watch
```

Both preferences default to off. Override them with `--hide-scores`,
`--no-hide-scores`, `--notify` or `--no-notify`. Hidden scores are also omitted
from match exports, the native feed, detailed stats and standings. Team names,
status, bracket advancement and external sites may still reveal outcomes.

Keep the dashboard, the menu app or a relevant watch command running to
receive alerts. When a refresh sees a followed match within 15 minutes of its
start, it sends one desktop notification. An updated start time can trigger
a new alert. A reminder arriving after a cold start may have less lead time.
macOS uses AppleScript notifications, Windows uses a notification area balloon,
and Linux needs `notify-send`. Allow notifications in system settings if needed.
No login item or background service is installed.

## macOS menu bar

Build and open the menu app from a checkout on a Mac with the Swift compiler
and macOS SDK installed.

```bash
bash macos/build.sh
open dist/VCT.app
```

The local build uses AppKit and ad-hoc signing. **Keep the checkout and its
virtual environment in place.** The app launches `.venv/bin/vct` by its
absolute path. Rebuild after moving the repository.

The trophy menu refreshes once a minute. Choose **Refresh now** for an
immediate update. Open a match submenu for broadcasts, replays, VLR links
and follow controls. The score and reminder switches update the saved
profile. Quit VCT to stop refreshes.

## Installation

### Using uv

1. Install uv if you haven't already.

```bash
# macOS and Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

2. Clone the repository.

```bash
git clone https://github.com/dev-jujucollins/valorant_matches.git
cd valorant_matches
```

3. Install dependencies and create a virtual environment.

```bash
uv sync --locked
```

Both commands are available in the checkout through `uv run`.

```bash
uv run vct                     # Textual dashboard
uv run valorant-matches        # Classic CLI
```

Use `uv tool install .` from the checkout to make both terminal commands
available outside the project directory.

```bash
uv tool install .
vct
valorant-matches -r americas
```

To install the version on GitHub directly, use
`uv tool install git+https://github.com/dev-jujucollins/valorant_matches`.
This installs the default branch, which may differ from your local checkout.
The classic CLI also supports `uv run python -m valorant_matches.cli.app`
from the checkout.

## Classic CLI

### Interactive Mode

With no saved default region, running the original command without arguments
opens the event menu.

```bash
uv run valorant-matches
```

The application will display a menu of available VCT events. Use keyboard shortcuts for quick navigation:

| Key | Action |
|-----|--------|
| `q` | Quit |
| `r` | Refresh events |
| `f` | Filter by team |
| `s` | Sort matches |
| `g` | Group matches |
| `v` | Toggle favorite-team filter |
| `h` | Show help |

Interactive team filter supports partial names and fuzzy suggestions from loaded matches.
Once an event is on screen, `f`, `s`, `g`, and `v` redraw it immediately from
the matches already loaded; nothing is fetched again.
Use `--sort` and `--group-by` to set the initial display. To start the menu
with a team filter, run `uv run valorant-matches --interactive --team Fnatic`.
Without a region, event or favorites selection, `--team` and `--today` run
direct queries across regions by default.

### CLI Mode

Fetch matches directly with command-line arguments:

```bash
# Basic usage - fetch matches for a region
uv run valorant-matches --region americas
uv run valorant-matches -r emea

# Filter by match status
uv run valorant-matches -r americas --upcoming    # Only upcoming matches
uv run valorant-matches -r americas --results     # Only completed matches

# Display options
uv run valorant-matches -r americas --compact              # Single-line format
uv run valorant-matches -r americas --sort date            # Sort by date
uv run valorant-matches -r americas --sort team            # Sort by team name
uv run valorant-matches -r americas --group-by status      # Group by live/upcoming/completed
uv run valorant-matches -r americas --group-by date        # Group by date

# Filter by team
uv run valorant-matches -r americas --team sentinels
uv run valorant-matches --team Fnatic --results
uv run valorant-matches --today --timezone America/Los_Angeles
uv run valorant-matches --favorites                  # Favorites across regions
uv run valorant-matches --season 2025 -r emea --results
uv run valorant-matches --event 2766                # ID shown by --list-regions

# Export matches
uv run valorant-matches -r americas --export json                    # Export to matches.json
uv run valorant-matches -r americas --export csv --output results.csv  # Custom filename
uv run valorant-matches -r americas --export json -o - | jq '.matches[].team1'  # To stdout

# Other options
uv run valorant-matches --clear-cache           # Clear cached data
uv run valorant-matches --no-cache              # Disable caching for this run
uv run valorant-matches --list-regions          # Show discovered regions/events
uv run valorant-matches --refresh               # Force refresh event discovery
uv run valorant-matches --doctor                # Run diagnostics, including a live parse
uv run valorant-matches --quickstart            # Show quickstart
uv run valorant-matches --interactive -r emea   # Show CLI results, then enter interactive mode
```

CLI mode exits after printing or exporting results. Use `--interactive` when you want to continue browsing after a direct region query.

### Saved Defaults

The classic CLI reads the saved region, view, sort and grouping defaults.
Both commands share favorite teams, compact mode, caching, score hiding and
notification preferences. Use either `vct config` or `valorant-matches config`
to manage the profile.

```bash
uv run valorant-matches config set default-region americas
uv run valorant-matches config set default-view results
uv run valorant-matches config set compact true
uv run valorant-matches config set sort date
uv run valorant-matches config set group-by status
uv run valorant-matches config favorite add Sentinels
uv run valorant-matches config get
uv run valorant-matches config set sort none   # Clear a saved choice
```

After setting `default-region`, running `uv run valorant-matches` uses that region instead of opening interactive mode. Explicit CLI flags always override saved defaults. Use `--all`, `--no-compact`, `--cache`, `--sort none`, or `--group-by none` to temporarily clear saved choices.

`--favorites` without a region collects favorite-team matches across available
VCT regions; a region narrows it. Saved teams show a `★` in match output.
Interactive mode uses saved display defaults and supports `v` to toggle the
favorite-team filter.

### Shell Completion

```bash
uv run valorant-matches completion print zsh
uv run valorant-matches completion install zsh
```

### Region Aliases

| Alias | Region |
|-------|--------|
| `americas`, `am` | Americas |
| `emea`, `eu` | EMEA |
| `apac`, `pacific` | Pacific |
| `china`, `cn` | China |
| `champions` | Valorant Champions |
| `masters` | Valorant Masters |

## Configuration

Runtime settings come from environment variables:

```bash
export RATE_LIMIT_DELAY=1
export LOG_LEVEL=WARNING
```

Available options:

| Variable | Default | Description |
|----------|---------|-------------|
| `REQUEST_TIMEOUT` | 10 | HTTP request timeout in seconds |
| `HTTPS_PROXY` | unset | Proxy URL for HTTPS requests, including VLR |
| `HTTP_PROXY` | unset | Proxy URL for plain HTTP requests |
| `NO_PROXY` | unset | Comma-separated hosts or domain suffixes to reach directly |
| `MAX_RETRIES` | 3 | Maximum attempts per request, including the first attempt |
| `RETRY_DELAY` | 1 | Base delay for exponential retry backoff, in seconds |
| `CACHE_ENABLED` | true | Enable/disable match data caching |
| `CACHE_TTL_SECONDS` | 604800 | Match cache TTL in seconds (7 days) |
| `RATE_LIMIT_DELAY` | 0.5 | Minimum seconds between request starts in a shared session |
| `LOG_LEVEL` | WARNING | Terminal log level (DEBUG, INFO, WARNING, ERROR) |
| `VALORANT_MATCHES_HOME` | `~/.valorant-matches` | Runtime data directory |
| `CACHE_DIR` | `<app home>/cache` | Optional cache-only override |

An explicit `--cache` or `--no-cache` overrides the saved cache preference.
When no preference was saved, `CACHE_ENABLED` supplies the default.

Both CLIs use the proxy settings inherited from their environment. Lowercase
names work too. Use a full proxy URL such as `http://proxy.example.com:8080`.
With no matching proxy, requests go directly to the site. A failed proxy
request stays on the same proxy for retries. Run `uv run vct --doctor` to
check connectivity, event discovery and match parsing.

## Project Structure

```
valorant_matches/
├── src/valorant_matches/
│   ├── cli/
│   │   ├── companion.py      # Short vct commands
│   │   ├── dashboard.py      # Interactive Textual screen
│   │   ├── app.py            # Entry point, argument parsing, subcommands
│   │   ├── display.py        # CLI workflow and shared match-list helpers
│   │   ├── interactive.py    # Interactive menu workflows
│   │   └── options.py        # Typed run options (flags + saved defaults)
│   ├── output/
│   │   ├── calendar.py       # iCalendar output
│   │   ├── companion.py      # Tournament views and menu feed
│   │   ├── exporters.py      # JSON/CSV export
│   │   └── formatter.py      # Rich terminal formatting
│   ├── scraping/
│   │   ├── client.py         # Event listings, cached match pages
│   │   ├── details.py        # Streams, map scores and leaderboard
│   │   ├── discovery.py      # VCT event discovery
│   │   ├── event_selection.py # Which events a run fetches
│   │   ├── http.py           # Shared retries, rate limit, circuit breaker
│   │   ├── matches.py        # Match model and HTML parsing
│   │   └── runner.py         # Sync wrappers: event fetch, live parser check
│   ├── history.py             # SQLite listing cache
│   ├── notifications.py       # Desktop reminders
│   ├── schedule.py            # Shared multi-event queries
│   ├── cache.py               # File cache
│   ├── config.py              # Environment and constants
│   └── profile.py             # Saved user defaults
├── macos/                        # Native menu app and build script
├── tests/                      # Mirrors package areas above
│   ├── cli/
│   ├── output/
│   ├── scraping/
│   ├── test_cache.py
│   ├── test_config.py
│   ├── test_profile.py
│   └── test_schedule.py
├── pyproject.toml              # Project metadata and dependencies
└── uv.lock                     # Locked dependency versions
```

The repeated name is intentional: outer `valorant_matches/` is the repository,
while `src/valorant_matches/` is the importable Python package. The `src/`
boundary prevents accidental imports from the repository root. Inside the
package, modules are grouped by responsibility:

- `cli/`: command parsing and user workflows
- `scraping/`: event discovery, selection, requests, and HTML parsing
- `output/`: Rich terminal formatting and JSON/CSV export
- root modules: shared cache, configuration, and saved profile state

By default, `~/.valorant-matches/` holds the profile, logs, event snapshots,
reminder history and cache. Set `VALORANT_MATCHES_HOME` to move the whole
directory or `CACHE_DIR` to move only the match and listing caches.

## Testing

Run the full test suite or focus on one area.

```bash
# Full suite
uv run --locked pytest

# With coverage
uv run pytest --cov

# Focused areas
uv run pytest tests/cli/test_app.py
uv run pytest tests/scraping/test_matches.py -k "extract_teams"
```

Parser fixtures live in `tests/fixtures/vlr/`. On pushes and pull requests,
GitHub Actions runs Ruff, Pyright and pytest
on Linux (Python 3.13 and 3.14) and Windows (Python 3.14). Each job also
installs the wheel in a clean environment and checks both commands outside
the checkout. A separate macOS job builds the menu app, verifies its signature
and CLI path, and tests the feed with scores shown and hidden. See
`.github/workflows/ci.yml`.

Those tests never touch the network, so they cannot notice vlr.gg changing its
markup. `.github/workflows/live-check.yml` covers that: once a day (and on
demand from the Actions tab) it runs `valorant-matches --doctor` against the
real site, which parses one live event listing and one match page and fails
when either cannot be read.

## Logging

The application logs warnings and errors to stderr (through Rich; set
`LOG_LEVEL` for more) and everything at DEBUG level to `~/.valorant-matches/valorant_matches.log`. Log levels:

- DEBUG: Detailed information for debugging
- INFO: General operational information
- WARNING: Warning messages for potential issues
- ERROR: Error messages for failed operations

## Contributing

1. Fork the repository
2. Create a feature branch
3. Commit your changes
4. Push to the branch
5. Create a Pull Request

## Acknowledgments

- Data sourced from [vlr.gg](https://vlr.gg)
- Built with [Rich](https://github.com/Textualize/rich) and [Textual](https://github.com/Textualize/textual)

Classic CLI screenshots

<img width="929" height="625" alt="Screenshot 2025-11-09 at 10 20 51 AM" src="https://github.com/user-attachments/assets/cb21b275-c0de-4117-8591-e3298d4a91cd" />
<img width="929" height="625" alt="Screenshot 2025-11-09 at 10 21 02 AM" src="https://github.com/user-attachments/assets/ddbf326b-9348-48dd-a856-619cf2787a78" />
<img width="929" height="625" alt="Screenshot 2025-11-09 at 10 21 43 AM" src="https://github.com/user-attachments/assets/9dd2385c-9ab8-43b4-ad53-a23fc038b239" />
<img width="929" height="693" alt="Screenshot 2025-11-09 at 10 24 50 AM" src="https://github.com/user-attachments/assets/951e69dd-f5c7-4345-be0b-adb92b180b42" />

## Classic watch mode

```bash
uv run valorant-matches -r americas --watch --interval 60
uv run valorant-matches -r emea --today --timezone America/Los_Angeles
uv run valorant-matches -r champions --sort date --timezone UTC
```

Use `--watch` with a region, event ID, saved default region, `--favorites`,
`--team` or `--today`. It cannot be combined with `--export` or `--interactive`.
The interval starts after each fetch finishes (default 60 seconds, minimum 10).
Press Ctrl+C to stop (exit 130).

For region, event and favorites queries, the terminal shows the ten most
recent score or status changes above the matches. A warm classic refresh
normally makes one request per event.

## How fetching works

The short commands share one rate-limited session per schedule. The dashboard
and menu check nearby events first and keep more distant fixtures for teams
you follow. Recent results start with the newest tournaments and include
older ones as needed. If dates are missing or discovery is stale, the app
checks the listings directly.

The app stores event listings in `history.sqlite3`. Finished results last a day,
empty future listings last 15 minutes, and schedules where every countdown
is at least a day away last five minutes. Press **R** or use `--refresh` to
reload discovery and listings immediately. The app keeps broadcast and replay
links with cached match times and checks live broadcasts again on each refresh.
It tracks sent reminders separately in `alerts.sqlite3`.

An event's matches page lists every match with its teams, score, and status, so
that page alone answers most questions. It has no usable start time (its clock
text is rendered in the viewer's timezone), so each match page is fetched once
for the start time and cached. The listing supplies status, score and countdown.
Changes to a listed date or time trigger a new request for that match.
Requests are spaced by `RATE_LIMIT_DELAY`. Team and status filters skip
irrelevant match pages. Use `--no-cache` to reload all matching pages.
If VLR changes the listing markup, unreadable rows fall back to their match
pages. Run `--doctor` to check connectivity, discovery and a sample listing.

For a region query, the classic CLI selects one preferred event by default
or with `--results`. Use `--upcoming` to combine scheduled matches from all
ongoing and upcoming events in that region. Use `vct results -r americas`
to see the latest completed matches across indexed Americas tournaments.

Default discovery includes the current and next VCT seasons so December
Kickoff qualifiers appear. January also includes the previous season.
Use `vct --list-regions --season 2026` to find event IDs for that season.
Explicit seasons use separate snapshots. Discovery reuses a saved event
list for up to an hour across runs. If VLR is unavailable, an older snapshot
can supply the event list and the app displays a warning.

Match start times use the match page's timestamp, which vlr.gg stores as US
Eastern time and the app converts to UTC. Display defaults to the local
timezone; `--timezone` accepts an IANA name. `--today` uses that timezone's date
and excludes matches without a known timestamp. Older markup without timestamps
keeps its original display text; sorting falls back to its date/time text.
JSON and CSV exports include `start_time` (ISO 8601 UTC, null/empty if unknown),
`date_time` in the display timezone, `score` (null/empty before a match has one),
and `countdown` for upcoming matches when vlr.gg shows one. `--output -` writes
the export to stdout and moves all other output to stderr. When the cache schema
changes, older cached entries are refetched automatically.

Exit 0 means a successful query, including a genuinely empty schedule or filter.
Exit 1 indicates a discovery, selection, fetch, parse or export failure.
One-shot queries can still display or export partial results when they return 1.
Invalid CLI arguments return 2. Event discovery and match pages share a request
policy with retry backoff, `Retry-After`, rate limiting and a circuit breaker.
Requests identify themselves with a `valorant-matches/<version>` User-Agent.
