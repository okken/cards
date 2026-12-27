# Changelog

All notable changes to this project will be documented in this file.

<!--

TEMPLATE EXAMPLE ONLY.
DO NOT EDIT ANYTHING BETWEEN TEMPLATE_START AND TEMPLATE_END.

TEMPLATE_START

## [UNRELEASED_TEMPLATE_EXAMPLE] - yyyy-month-dd

### Highlights

- nothing so far

### Migration Notes

- nothing so far

### Added

- nothing so far

### Changed

- nothing so far

### Deprecated

- nothing so far

### Removed

- nothing so far

### Fixed

- nothing so far

### Developer Experience

- nothing so far

TEMPLATE_END

-->

## [3.5.0] - 27-Dec-2026

### Highlights

- cards for a developer working with coding agents: hand a card to someone with a note and
  see what's waiting on you, cards that depend on other cards, `cards next --claim` to pick
  up work, `cards agent-guide` to teach an agent all this, and `cards mcp` for agents that
  use tools. See "Setting up a project for agents" in the README for the steps, and the
  sections after it for each part. With the web app, each needs a web app version that has it; the
  entries below say which.

### Added

- `cards handoff N --to OWNER -m TEXT` (or `--message-file PATH`, `-` for stdin) hands a card
  to someone with a note: they own it, it's parked (or todo, with `--todo`), and it's marked
  as waiting on them. With the web app, this needs a web app version from 26-Dec-2026 or
  later, and the note is added as a comment; on a local file it's added to the details.
- `cards waiting [-o OWNER] [-p PROJECT]`: cards handed over and waiting on their owner
  (you, by default, with the web app), in every project, on both lists.
- `cards list --waiting` (`-w`), and `cards --waiting`.
- `cards details N` shows the latest handoff above the comments.
- Dependencies, as in the web app: `cards add --depends-on 3,4` and `cards update N --depends-on 3,4`
  (`none` clears them). `cards list` shows a "waiting on" column when a listed card waits on
  cards that aren't done, and `cards details` lists what a card depends on. Local cards get
  them too; deleting a local card removes it from the cards that depended on it. With the web
  app, this needs a web app version from 21-Dec-2026 or later; older ones save the card and
  the CLI says the dependencies were left out.
- `cards finish N --remove-links` finishes a card that's still waiting on cards that aren't done,
  taking off the links to them. The web app refuses to finish such a card without it, and the
  CLI's error says so.
- `cards next` shows the card to pick up next: the top to-do card that's yours or no one's and
  isn't waiting on other cards, from the Sooner list (`--later` or `--all` for the others).
  `cards next --claim` starts it and makes it yours in one step. With the web app, several
  agents can claim at once and each gets a different card; this needs a web app version from
  26-Dec-2026 or later. On the local database, `-o NAME` says who is picking up, and `--claim`
  needs it. `--json` prints `{"card": ...}`, with `null` when there's nothing to pick up.
- `cards agent-guide` prints an AGENTS.md section that teaches coding agents to use cards.
  `--write PATH` puts it in a file, replacing an earlier guide there or adding it at the end.
  `--agent NAME` makes the guide check what's waiting on that owner name, and `--developer NAME`
  sets who the agent hands cards to (`me` by default).
- `cards mcp` runs an MCP server, so agents can use cards as tools: list, search, details,
  add, update, start, park, finish, next, waiting, handoff, comment and projects, with the
  same options as the CLI's commands. No new dependencies.
- Card JSON gains `depends_on`, `waiting_on`, `waiting_on_owner` and `handoff`.

### Changed

- Starting or finishing a card, or giving it another owner, clears its handoff marker.
  On a local file, `cards update N --state "in prog"` (or done) clears it too.

## [3.4.0] - 24-Dec-2026

### Highlights

- cards is now safe for scripts and coding agents to drive: JSON output, real exit codes,
  and no prompts unless someone is at a terminal. See "Using cards from scripts and agents"
  in the README.

### Added

- `--json` on every command, or `CARDS_JSON=1`. Commands that change a card print the card
  as it is afterward; errors go to stderr as `{"error": {"code": ..., "message": ...}}`.
- `cards add --details-text TEXT` and `--details-file PATH` (`-` for stdin).
- `cards details N --set TEXT`, `--set-file PATH` (`-` for stdin) and `--append TEXT`.

### Changed

- Errors now exit non-zero, in plain mode too. A bad card number used to print an error
  and exit 0; it now exits 3. The other codes: 1 for other errors, 2 for bad options,
  4 for a rejected API key or unknown team, 5 when the web app can't be reached, and 6 when
  an owner doesn't match one team member. "Put options after the command" now exits 2.
- `cards add` prints the new card's number: `Added card 12.`
- cards only prompts (owner "did you mean", `delete` without `-y`) or opens `$EDITOR`
  (`add -d`, `details --edit`) when stdin and stdout are both terminals and `--json` isn't
  set. Otherwise it fails with a message saying what to use instead.

## [3.3.0] - 12-Dec-2026

### Added

- `cards update N --state STATE` sets a card's state: todo, in prog, parked or done.

### Changed

- The "paused" state is now "parked". `cards pause N` is now `cards park N`.
  `cards pause`, `cards block`, `-s paused` and `-s blocked` still work, and existing "paused"
  and "blocked" cards in a local database read as "parked".
  With the web app, this needs a web app version from 12-Dec-2026 or later, which has the
  `park` action and returns "parked" for those cards.

## [3.2.1] - 28-Nov-2026

### Changed

- When CARDS_TEAM doesn't match a team (for example after the team is renamed, which changes
  its short name), the error lists the teams your API key can use, with their short names.

## [3.2.0] - 28-Nov-2026

### Breaking Change

- The "later" list is now just a "later" priority, replacing "low".
  This change makes version 3.1.0 incompatible with the web version now.
  Therefore, please upgrade to 3.2.0 when using the web version with the CLI.

### Added

- `cards search TEXT` finds cards with every word of TEXT in their summary or details (or by
  id), in any state and on either list. With the web app it searches the current project, or
  every project with `-p all`; it needs a web app version from 25-Nov-2026 or later.

### Changed

- `cards` on its own takes the same options as `cards list`, so `cards -p billing` or
  `cards --later` work. Options put before another command (`cards -p billing add ...`) are an error instead of being ignored.
- `cards list` leaves out the owner column when none of the listed cards has an owner.
- The Later list is now a priority: cards are `high`, `normal` or `later`, and `later` cards are
  the Later list. `--later` is short for `-P later` everywhere: on `add`, on `update` (new), and on `list`, which also takes `-P` to show just the cards with one priority. `cards later ID` and `cards sooner ID` set the priority to later and normal. The `low` priority is gone; local cards that were low are now normal, and local cards on the Later list keep their place.
  With the web app, this needs a web app version from 28-Nov-2026 or later, which no longer accepts the `later` field or `low` from older versions of `cards`.

## [3.1.0] - 25-Nov-2026

### Highlights

- Card priority, comments, and "paused" instead of "blocked". Everything from 3.0 keeps working.

### Added

- Priority: cards can be high, normal (the default) or low. Set it with `-P` / `--priority` on
  `add` and `update`. Lists show high cards first and low ones last, with a "priority" column
  when any listed card isn't normal. Works with the local database and the web app.
- Comments (web app mode only): `cards comment N text` adds one, and `cards details N` lists a
  card's comments under its details.
- In web app mode, requests send a `cards/<version>` User-Agent, so the web app can tell which
  CLI versions are in use (and, one day, ask very old ones to upgrade).

### Changed

- The "blocked" state is now "paused", a less negative word. `cards block N` is now `cards pause N`.
  `cards block` and `-s blocked` still work, and existing "blocked" cards in a local database read
  as "paused".

## [3.0.1] - 22-Nov-2026

### Developer Experience

- README and package summary describe cards as a task tracker first, with the web app; the pytest course and
  book versions move to a "Learning pytest with cards" section.
- Link to the web app's command line setup guide.

## [3.0.0] - 22-Nov-2026

### Highlights

- Cards can now use the [Cards web app](https://cards.pythontest.com) as its database, so a team
  shares one list from the command line and the browser.
- New for everyone: a Later list, a "blocked" state, card details, and done cards hidden by default.
- The pytest course and book use earlier versions. Install those with `pip install cards==2.0.0`
  (course) or `pip install cards==1.0.1` (book).

### Migration Notes

- `cards` and `cards list` no longer show done cards. Use `cards list -s all` to see them.
- `cards delete N` now asks before deleting. Use `-y` / `--yes` in scripts.
- Existing local databases (`~/cards_db`) work as they are.

### Added

- Optional web app mode: when `CARDS_URL` is set (with `CARDS_TEAM` and
  `CARDS_API_KEY`), the CLI stores cards in the Cards web app through its API
  instead of the local database. Local mode is unchanged.
- In web app mode, an owner that doesn't match a team member gets a
  "Did you mean ...?" prompt, using the web app's suggestions.
- Projects (web app mode only): `CARDS_PROJECT`, `-p` on `add`, `list` and `update`,
  `cards list -p all`, and `cards projects` / `cards projects add`.
- A Later list: `cards later N`, `cards sooner N`, `cards add --later`, and
  `cards list --later` / `--all`. `cards list` says how many cards are on the Later list.
- A "blocked" state: `cards block N`.
- Card details: `cards details N` shows them, `cards details N --edit` edits them in
  `$EDITOR`, and `cards add -d` writes them when adding. Cards with details are marked `*`
  in lists.

### Changed

- `cards list` hides done cards; `-s all` shows every state.
- `cards delete N` shows the card and asks before deleting it. Use `-y` / `--yes`
  to skip the question.

## [2.0.2] - 24-Oct-2026

### Developer Experience

- Add a changelog.
- Update Readme
    - Include "start" example.
    - Fix link to course

## [2.0.0] - 9-Sept-2023

### Highlights

- Version of cards used in [The Complete pytest Course](https://courses.pythontest.com/).

### Migration Notes

- Requires Python 3.8 or newer (previously Python 3.7 or newer).

### Changed

- Update the TinyDB, Typer, and Rich dependencies.
- Modernize API type annotations; the existing task-tracking commands remain available.

### Developer Experience

- Reorganize API and CLI tests into command-focused test modules.
- Add support for running the CLI as `python -m cards.cli`.

## [1.0.1] - 12-June-2022


- Approximate version of cards used in [Python Testing with pytest, 2nd edition](https://pythontest.com/pytest-book/)