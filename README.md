cards
=====

A small task tracker for the command line: what's next, who's on it, and what's done.

Use it on its own, with your cards in a file on your computer, or with the
[Cards web app](https://cards.pythontest.com), so your team shares one list from the
terminal and the browser.

Installing
----------

    pip install cards

or, to keep it in its own environment:

    uv tool install cards

It needs Python 3.10 or newer.

Usage
-----

Here's a quick tour:

    $ cards add a todo
    $ cards add -o Brian another task
    $ cards list

      ID   state   owner   summary
     ───────────────────────────────────
      1    todo            a todo
      2    todo    Brian   another task

    $ cards update 1 -o Brian
    $ cards start 1
    $ cards

      ID   state     owner   summary
     ─────────────────────────────────────
      1    in prog   Brian   a todo
      2    todo      Brian   another task

    $ cards finish 1
    $ cards

      ID   state   owner   summary
     ───────────────────────────────────
      2    todo    Brian   another task

Done cards are hidden unless you ask for them:

    $ cards list -s all

      ID   state   owner   summary
     ───────────────────────────────────
      1    done    Brian   a todo
      2    todo    Brian   another task

    $ cards park 2
    $ cards details 2 --edit    # or add a card with details: cards add -d ...
    $ cards

      ID   state     owner   summary
     ─────────────────────────────────────────
      2    parked    Brian   another task *

    * has details: cards details ID

    $ cards details 2
    2: another task

    Waiting on a reply from Anna.

    $ cards delete 1
    Delete card 1: a todo? [y/N]: y
    $ cards list -s all

      ID   state     owner   summary
     ─────────────────────────────────────────
      2    parked    Brian   another task *

    * has details: cards details ID

Cards you're not getting to soon can go on the Later list, by giving them the `later`
priority (`-P later`, or `--later` for short).
`cards` and `cards list` show the Sooner list, and mention how many cards are waiting:

    $ cards add rewrite the docs --later
    $ cards

      ID   state     owner   summary
     ─────────────────────────────────────────
      2    parked    Brian   another task *

    * has details: cards details ID

    1 more on the Later list: cards list --later

    $ cards list --later

      ID   state   summary
     ───────────────────────────────
      3    todo    rewrite the docs

    $ cards sooner 3      # move it back (-P normal); `cards later ID` moves one there (-P later)
    $ cards list --all    # both lists, with a "list" column

`cards` on its own takes the same options as `cards list`, so `cards --later` and `cards -s all`
work too. The owner column is left out when none of the listed cards has an owner.

To find a card, search for words in its summary or details. A search looks through every
state and both lists:

    $ cards search login page

Cards can be high, normal (the default) or later priority. High cards are listed first, with a
"priority" column when any listed card is high, and later cards are the Later list. `-P` on
`cards list` shows just the cards with that priority:

    $ cards add fix the login page -P high
    $ cards update 3 --priority later   # same as: cards later 3
    $ cards list -P high

A card can depend on other cards that must be done first. `cards list` then shows a
"waiting on" column with the ones that aren't done yet, and `cards details` lists them all
with their state:

    $ cards add deploy --depends-on 4,5
    $ cards update 6 --depends-on 4       # replaces what card 6 depends on
    $ cards update 6 --depends-on none    # clears it

A card can't depend on itself, or on a card that already depends on it. Dependencies can be
in any project. With the web app they need a web app version from 21-Dec-2026 or later.

The web app won't finish a card that's still waiting on cards that aren't done. To finish it
anyway, taking off the links to those cards:

    $ cards finish 6 --remove-links

    $ cards --help

    usage: cards [OPTIONS] COMMAND [ARGS]...

    Cards is a small command line task tracking application.

    On its own, `cards` lists cards, and takes the same options as `cards list`.
    With --json (or CARDS_JSON=1), every command prints JSON, and errors go to stderr as JSON.

    options:
      -h, --help            show this help message and exit
      -o, --owner TEXT
      -s, --state TEXT      open (everything but done), all, todo, in prog,
                            parked or done. [default: open]
      -l, --later           Show the Later list (same as -P later).
      -a, --all             Show both the Sooner and Later lists.
      -p, --project TEXT    A project's name, or all (web app only).
                            Defaults to CARDS_PROJECT.
      -P, --priority [high|normal|later]
                            Only cards with this priority: high, normal or
                            later (the Later list).
      -w, --waiting         Only cards handed to their owner and waiting on
                            them (see cards handoff).
      --json                Print JSON, for scripts and agents. CARDS_JSON=1
                            turns it on. [env var: CARDS_JSON]

    commands:
      add          Add a card to db.
      agent-guide  Print a section for AGENTS.md that teaches coding agents
                   to use cards.
      comment      Add a comment to a card (web app only).
      config       List the path to the Cards db.
      count        Return number of cards in db.
      delete       Remove card in db with given id (asks first).
      details      Show a card's details (or change them with --set,
                   --set-file, --append or --edit).
      finish       Set a card state to 'done'.
      handoff      Hand a card to someone with a note: they own it, it's
                   parked, and it shows under cards waiting for them.
      later        Move a card to the Later list (same as: cards update ID
                   -P later).
      list         List open cards (use -s all to include done ones) on the
                   Sooner list (or --later, or --all).
      mcp          Run an MCP server on stdin and stdout, for agents that
                   use tools instead of the CLI.
      next         Show the card to pick up next: the top to-do card that's
                   yours or no one's and isn't waiting on other cards.
      park         Set a card state to 'parked'.
      projects     List the team's projects, or add one (web app only).
      search       Find cards with every word of TEXT in their summary or
                   details, in any state, on either list.
      sooner       Move a card back to the Sooner list (same as: cards
                   update ID -P normal).
      start        Set a card state to 'in prog'.
      update       Modify a card in db with given id with new info.
      version      Return version of cards application
      waiting      Cards handed to you (or -o OWNER) that are waiting on
                   you, in every project, on both lists.


Using the Cards web app
-----------------------

By default, cards are stored in a local file (`~/cards_db`, or `CARDS_DB_DIR`).

To use a team's cards on the Cards web app instead, set these. There's a step by step
[setup guide](https://cards.pythontest.com/guide/cli/) on the web app.

    export CARDS_URL=https://cards.pythontest.com
    export CARDS_TEAM=<team slug, as in /a/<team slug>/ in web app URLs>
    export CARDS_API_KEY=<an API key from your profile page in the web app>

`CARDS_URL` has to start with `https://` (or `http://localhost`), so the API key isn't
sent in clear text. cards doesn't follow redirects, so the key only goes where `CARDS_URL`
points: if the web app redirects, cards says where to point it instead.

The commands work the same way. `cards config` shows which web app and team
you're using. Owners are team members: use `-o me`, or a member's email or
name. If an owner doesn't match anyone on the team, cards asks who you meant:

    $ cards add fix the docs -o brain
    'brain' isn't a team member. Did you mean Brian Okken? [y/N]: y

It only asks at a terminal. From a script, it lists the team members it thinks you
meant and exits with code 6 (see below).

### Comments

With the web app, cards can have comments, shown on the card's page and by `cards details`:

    $ cards comment 42 waiting on the new logo
    $ cards details 42

### Projects

On the web app, a team can have several projects, each with its own Sooner and
Later lists. Card numbers are unique across the team, so commands that act on one
card, like `cards start 42`, work whatever project the card is in.

Listing and adding use the team's default project, unless you pick one with
`CARDS_PROJECT` or `-p` (which wins):

    $ export CARDS_PROJECT=website     # e.g. per code repo, with direnv
    $ cards                            # the website project's open cards
    $ cards -p docs                    # the docs project's open cards
    $ cards add -p docs fix the typos  # add to another project
    $ cards list -p all                # every project, with a project column
    $ cards update 42 -p docs          # move a card to another project
    $ cards projects                   # the team's projects and open card counts
    $ cards projects add docs          # add a project

Projects are managed on the web app's Projects page too. They don't exist for
local-file cards.

Setting up a project for agents
-------------------------------

To have a coding agent like Claude Code track its work in cards, do this once per code
project. The sections after this one explain each part.

**1. Install cards** where the agent runs (see Installing): `uv tool install cards`.

**2. Give the agent its own member** (web app). A team admin adds the agent on the web
app as a member with *This is an AI agent* ticked, then makes it an API key from its member
page. The cards it adds and changes, and its comments, then show its name instead of yours.
The web app's [setting up an agent](https://cards.pythontest.com/guide/cli/#agents) guide
has the details. You can skip this and let the agent use your own API key, but then
everything it does looks like you did it.

**3. Point cards at the team and project** in the project's environment, for example in an
`.envrc` for [direnv](https://direnv.net/). Keep the API key out of git:

    export CARDS_URL=https://cards.pythontest.com
    export CARDS_TEAM=<team slug>
    export CARDS_API_KEY=<the agent's API key>
    export CARDS_PROJECT=<this project's name on the web app>

Check it with `cards config`, then `cards list`. To skip the web app, see "Without the web
app" below.

**4. Teach the agent** by putting the cards guide in the project's `AGENTS.md` (or
`CLAUDE.md`):

    $ cards agent-guide --write AGENTS.md --developer you@example.com

With the agent's own API key, `me` is the agent, so `--developer` says who it hands cards to:
your email or name on the team. With your own API key, leave `--developer` out and give
`--agent NAME` instead, the owner name you hand cards back to the agent as. Commit
AGENTS.md, and run the command again after upgrading cards to update the section.

**5. Or connect cards as an MCP server**, for agents that work better with tools than a
command line. Give it the same settings, since some clients don't pass their environment on:

    $ claude mcp add --env CARDS_URL=https://cards.pythontest.com --env CARDS_TEAM=<team slug> \
        --env CARDS_API_KEY="$CARDS_API_KEY" --env CARDS_PROJECT=<project> cards -- cards mcp

`"$CARDS_API_KEY"` takes the key from step 3's environment, so it isn't typed into your shell
history. The client still saves it in plain text in its own config file, so keep that file
private.

The MCP server tells the agent how to use its tools, so it doesn't need the AGENTS.md
guide, but having both does no harm.

**6. Work with it.** Add cards for the agent, or let it pick up work with `cards next --claim`.
When it needs you, it hands the card to you with a note. `cards waiting` (or Waiting on me
in the web app) lists those cards. To answer, hand it back:
`cards handoff N --to <agent> --todo -m "..."`.

**Without the web app.** An agent can use cards with just the local file, with no account or
API key: leave out step 2 and the settings in step 3, or set `CARDS_DB_DIR` to keep the
project's cards in their own folder. You and the agent share the file on one machine. There
are no team members, so owners are plain names, and `me` means no one. Give both names to
the guide, and use names when you claim and hand off:

    $ cards agent-guide --write AGENTS.md --agent claude --developer brian
    $ cards next --claim -o claude
    $ cards handoff 3 --to brian -m "Which one, A or B?"
    $ cards waiting -o brian

Handoff notes go into the card's details, since local cards have no comments, and
`cards waiting` without `-o` lists everyone's. Comments, projects, the phone and web views,
and handoff emails need the web app. Several agents can share the local file at once: each
change is a transaction, and two claims at the same moment get different cards.

Using cards from scripts and agents
-----------------------------------

Coding agents and scripts can use cards too. Three things make that safe:

**JSON output.** Every command takes `--json`, or set `CARDS_JSON=1` to turn it on for
every command. Commands that change a card print the card as it is afterward, so an agent
can learn the number of the card it just added:

    $ cards add fix the login page --json
    {"card": {"id": 12, "summary": "fix the login page", "state": "todo", "owner": null,
     "priority": "normal", "list": "sooner", "project": null, "details": null}}

    $ cards add fix the login page --json | jq .card.id
    12

Listing and searching print `{"project": ..., "cards": [...], "later_count": ...}`, where
`later_count` counts the matching cards on the Later list that aren't shown. Every card has
`depends_on` (card numbers) and `waiting_on` (the ones not done yet, empty once the card is
done itself). `details`
adds the card's `comments`. `count`, `config`, `projects` and `version` print what you'd
expect. The card's fields stay the same from 3.4.0 on: new ones may be added, but none
renamed or removed.

**Exit codes.** Every failure exits non-zero. With `--json`, the error goes to stderr as
JSON and stdout stays empty:

    $ cards start 99 --json
    {"error": {"code": "card_not_found", "message": "Invalid card id 99", "card_id": 99}}
    $ echo $?
    3

| Exit | code              | When                                                  |
|------|-------------------|-------------------------------------------------------|
| 0    |                   | It worked                                             |
| 1    | `error`           | Anything else, like a field the web app refused       |
| 2    | `usage`           | Bad options or arguments                              |
| 3    | `card_not_found`  | No card with that number                              |
| 4    | `not_allowed`     | API key rejected, or team not found                   |
| 5    | `unreachable`     | The web app couldn't be reached                       |
| 6    | `owner_not_found` | Owner didn't match exactly one team member; the error lists `suggestions` |

**No prompts unless someone is there.** cards only asks a question, or opens your
`$EDITOR`, when stdin and stdout are both terminals and `--json` isn't set. Otherwise
`delete` needs `-y`, and an owner that doesn't match fails with exit code 6. To write
details without an editor:

    $ cards add fix the login page --details-text "The button does nothing on Safari."
    $ cards add fix the login page --details-file notes.md   # or - for stdin
    $ cards details 12 --set "new details"                   # or --set-file PATH, or -
    $ cards details 12 --append "Tried clearing the cache; no luck."

`--append` adds a blank line and the text, which is handy for local cards, which have no
comments.

**Teaching an agent to use cards.** `cards agent-guide` prints a section for your
project's `AGENTS.md` (or `CLAUDE.md`) that tells a coding agent how to use cards: always
use `--json`, never wait for a prompt, check `cards waiting --json` at the start of a
session, and hand a card to you with a note instead of stopping silently. To put it in the
file directly:

    $ cards agent-guide --write AGENTS.md
    Added the cards section to AGENTS.md.

Run it again after upgrading cards to update the section; the rest of the file stays as it
is. `--agent NAME` makes the guide check what's waiting on that owner name, for an agent
that cards are handed back to by name, and `--developer NAME` sets who the agent hands
cards to (`me`, the API key's owner, by default).

**Picking up work.** `cards next` shows the card to pick up next: the top to-do card that's
yours or no one's and isn't waiting on other cards (Sooner list first by priority, then in
order). `cards next --claim` starts that card and makes you its owner in one step:

    $ cards next --claim --json
    {"card": {"id": 7, "summary": "fix the login page", "state": "in prog", "owner": "Brian Okken", ...}}

With the web app, several agents can claim at the same time and each gets a different card.
It needs a web app version from 26-Dec-2026 or later. When there's nothing to pick up,
`--json` prints `{"card": null}` and the exit code is still 0. `--later` or `--all` picks from
the Later list or both, and `-p` from another project. On the local database, `-o NAME` says
who is picking up (their own cards count too), and `--claim` needs it.

Using cards as an MCP server
----------------------------

Agents that prefer tools to a command line can use cards through MCP. `cards mcp` runs an
MCP server on stdin and stdout; it needs nothing beyond cards itself. Add it to your
agent with the same settings the CLI uses. For Claude Code:

    $ claude mcp add --env CARDS_PROJECT=myproject cards -- cards mcp

Or in an MCP client's JSON config:

    {"mcpServers": {"cards": {"command": "cards", "args": ["mcp"],
                              "env": {"CARDS_PROJECT": "myproject"}}}}

It uses the web app when `CARDS_URL`, `CARDS_TEAM` and `CARDS_API_KEY` are set, and the
local database (`CARDS_DB_DIR`) otherwise. Some MCP clients don't pass their own
environment on to the servers they start, so put the settings in the server's `env`.

The tools match the CLI's commands: `list`, `search`, `details`, `add`, `update`, `start`,
`park`, `finish`, `next`, `waiting`, `handoff`, `comment` and `projects`. They return the same
JSON as `--json`, and errors come back with the same codes. `add` and `update` take
`depends_on` (a list of card numbers), `finish` takes `remove_links`, `next` takes `claim`,
`list` takes `waiting`, and `handoff` takes `to`, `note` and `todo`, as the CLI's options do.
There's no `delete` tool, on purpose: deleting stays with people.

Handing cards between agents and people
---------------------------------------

When an agent needs a decision, an answer or a review, it can hand the card to you with
a note, and carry on with something else. The card is parked, owned by you, and marked as
waiting on you:

    $ cards handoff 12 --to me -m "Which auth provider, A or B? Details in the PR."
    Handed card 12 to Brian Okken.

`--message-file PATH` (or `-` for stdin) reads a longer note, and `--todo` hands the card
over as todo instead of parked, which suits work handed back. `--to` takes a team member
like `-o` does.

`cards waiting` lists what's waiting on you, in every project and on both lists, with who
handed each card over and the start of their note. `-o OWNER` shows someone else's, and
`-p` one project. `cards list --waiting` filters a normal list the same way, and
`cards details N` shows the latest handoff above the comments.

    $ cards waiting
      ID   state    project   from     note                     summary
      12   parked   website   Claude   Which auth provider...   pick an auth provider

To answer, hand it back: `cards handoff 12 --to Claude --todo -m "Use B."` (on the web app,
**Reply and hand back** on the card's page does the same). Starting or finishing the card,
or giving it another owner, takes it off the waiting list; comments and edits don't, so a
half-answered question stays visible. Your own parked cards never show up there unless
someone handed them to you.

An agent's habits, then: run `cards waiting --json` at the start of a session, and hand a
card off instead of stopping silently. With `--json`, every card has `waiting_on_owner`
(true or false) and `handoff`: `{"by": {"name": ..., "email": ...}, "at": ..., "note": ...}`,
or null if it was never handed over.

With the web app, the note is added as a comment and the card's Activity says who handed
it to whom; handoff needs a web app version from 26-Dec-2026 or later, and cards says
so if yours doesn't have it yet. On a local file, the note is added to the card's details
instead, and `cards waiting` lists every waiting card unless you give `-o`.

Learning pytest with cards
--------------------------

cards started as a teaching project, and it's still the example application in:

- [The Complete pytest Course](https://courses.pythontest.com/), which uses cards 2.0.0:
  `pip install cards==2.0.0`
- [Python Testing with pytest, 2nd edition](https://pythontest.com/pytest-book/), which uses
  cards 1.0.1 (approximately): `pip install cards==1.0.1`

If you're following the course or the book, install the version it uses, so the code and
output match. Version 3 added the web app, projects, the Later list and more.
