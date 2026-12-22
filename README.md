# gfunk

[![ci](https://github.com/dannybrown37/gfunk/actions/workflows/ci.yml/badge.svg)](https://github.com/dannybrown37/gfunk/actions/workflows/ci.yml)
[![coverage](https://dannybrown37.github.io/gfunk/badges/coverage.svg)](https://github.com/dannybrown37/gfunk/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/gfunk?logo=pypi&logoColor=white)](https://pypi.org/project/gfunk/)
[![python](https://img.shields.io/badge/python-3.13+-3776AB?logo=python&logoColor=white)](https://python.org)
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![code style: ruff](https://img.shields.io/badge/code%20style-ruff-D7FF64?logo=ruff&logoColor=D7FF64)](https://docs.astral.sh/ruff/)
[![types: ty](https://img.shields.io/badge/types-ty-blue)](https://docs.astral.sh/ty/)

A CLI/TUI and MCP server with a G-Funk vibe. Google-only by design.

It's not intended to be a full implementation of Google Workspace in the terminal.
It exists to provide immediate access to information, and to help organize and audit:
capture duplicates, reorganize files on demand, archive old emails to PDF, see who
can access what files in one view, and provide these integrations for other applications.

## What it does

<!-- help:start -->

```text
usage: gfunk [-h] [--version] <command> ...

Nuthin' but a G-Suite thang

the plug (auth):
  mount-up (setup, login)     Create/install your own OAuth client if needed +
                              sign in

the stash (files):
  snoop (browse)              Walk your Google Drive folders, act on docs and
                              sheets
  vibe (sheet)                Open a spreadsheet in the interactive viewer (TUI)
  drop (upload)               Upload local files to Drive
  bounce (export)             Export a Google Workspace file (Sheets→CSV/JSON,
                              Docs→txt/html)

the game (management):
  regulate (audit)            Audit and revoke who can reach your Drive files
                              (TUI)
  dubs (duplicates)           Manage duplicate files on your Google Drive (TUI)
  holla (emails)              Email storage management and Drive backup (TUI)

the hustle (calendar):
  grind (agenda)              Next week's Calendar events (needs `mount-up
                              --with-calendar`)

the studio (apps):
  dj (scripts)                Open your Apps Script dashboard/info; push/pull
                              scripts
  mothership (mcp)            MCP server: install into clients or serve over
                              stdio

options:
  --help                      show this help message and exit
  --version                   show program's version number and exit
```

<!-- help:end -->

## Install

```bash
uv tool install gfunk
```

## Usage

First run, once per machine:

```bash
gfunk mount-up                              # guided: create your OAuth client, then sign in
```

`mount-up` prints the five Google Cloud console screens (with direct links — pass
`--project <id>` to point them at your project), finds the downloaded
`client_secret*.json` in your Downloads folders, checks it is a **Desktop app** client,
installs it to `~/.config/gfunk/credentials.json` mode 0600, and offers to sign you in.
`gfunk setup` is an alias, since that is what people type blind. Off a TTY it prints the
walkthrough and the scriptable form, `gfunk mount-up --client-secrets <file>`.

Calendar access is opt-in and separate: add `--with-calendar` to request it —
`gfunk mount-up --with-calendar`. Without the flag, gfunk never asks Google for
Calendar scope, and `gfunk grind` tells you to re-run with it.

Already have a token? Everything else just works:

```bash
gfunk snoop                                 # walk your Drive folders (TUI, preview pane)
gfunk snoop <file-id>                       # read a Doc or Sheet in the terminal
gfunk snoop <file-id> --open                # open a Drive file in your browser
gfunk snoop <sheet-id> 'Sheet1!A1:D50'      # interactive spreadsheet viewer (TUI)
gfunk snoop <file-id> --peek                # quick non-interactive preview (used by browse too)
gfunk vibe                                  # pick a recent spreadsheet (fzf), then open the TUI
gfunk vibe <sheet-id> 'Sheet1!A1:D50'       # same as snoop, but sheets-only shortcut
gfunk bounce <file-id> --format csv         # export to CSV, JSON, txt, etc.
gfunk regulate                              # audit who can see your files
gfunk dubs                                  # find duplicate files you own
gfunk dj                                    # open Apps Script dashboard
gfunk mothership                            # start the MCP server on stdio
```

Every command prints JSON on stdout and the replayable invocation on stderr, so
`gfunk snoop x | jq` works and the echoed line is safe to paste into a script.

Run any of them with arguments missing and you'll be prompted — except off a TTY, where
gfunk names the missing flag and exits rather than hanging a CI job.

## Security and privacy

**gfunk ships zero credentials.** You register your own Google Cloud project, create your own
OAuth client, and supply your own `credentials.json`. Nothing in this repo grants access to
anything.

- Config lives at `~/.config/gfunk/` — never in the repo. The cached token is written `0600`.
- Scopes start at **read-only** (`spreadsheets.readonly`, `drive.readonly`) and widen only
  deliberately; a test asserts the exact list, so a widening cannot land unnoticed.
- `credentials.json`, `token.json` and `.env` are gitignored, and `gitleaks` +
  `detect-private-key` run on every commit as the backstop.
- **Test fixtures are the real leak risk here**, not secrets — a real customer name, address
  or spreadsheet ID in a fixture is a PII commit that no secret scanner will catch. Fixtures
  must be synthetic. The `block-private-terms` hook is the machine-side half of that rule.

Found a security issue? Open a GitHub security advisory rather than a public issue.

### As an MCP server

```json
{
  "mcpServers": {1
    "gfunk": { "command": "uv", "args": ["run", "--project", "/path/to/gfunk", "gfunk", "mothership"] }
  }
}
```

Tools are namespaced `gfunk__snoop`, `gfunk__sample`, `gfunk__regulate`, `gfunk__dubs`, `gfunk__peep`. **stdio only** — an HTTP
listener holding live Workspace credentials is attack surface this project doesn't need yet.

To expose only specific tools, pass `--tools`:

```json
{
  "mcpServers": {
    "gfunk-drive": {
      "command": "gfunk",
      "args": ["mothership", "serve", "--tools", "snoop,sample,peep"]
    }
  }
}
```

Or via the installer: `gfunk mothership install --tools snoop,sample,peep`

### The local cache

Bulk reads land in a SQLite database at `~/.local/share/gfunk/cache.db`, created `0600`.
SQLite rather than Parquet: stdlib, queryable without a second engine, and one file that can
be chmod-ed. It holds real Workspace content, so it lives outside the repo and is never
committed.

```bash
# What's cached?
sqlite3 ~/.local/share/gfunk/cache.db \
  "SELECT service, kind, count(*) FROM records GROUP BY 1, 2"

# When was it fetched?
sqlite3 ~/.local/share/gfunk/cache.db \
  "SELECT service, kind, min(fetched_at), max(fetched_at) FROM records GROUP BY 1, 2"

# Clear everything for a service (force a fresh fetch next run)
sqlite3 ~/.local/share/gfunk/cache.db "DELETE FROM records WHERE service = 'drive'"

# Nuclear option — delete the whole cache
rm ~/.local/share/gfunk/cache.db
```

There is no automatic expiration — cached data stays until you delete it. Each command
re-fetches from Google and overwrites its cached records, so running a command again is
itself a refresh. To force a clean slate, delete the rows or the file.

## The vocabulary

| Command | Alias | What it does |
| --- | --- | --- |
| `mount-up` | `setup`, `login` | Guided first-run: create OAuth client, sign in |
| `snoop` | `browse` | Walk folders, read files, view sheets — your Drive window (TUI with a live preview pane) |
| `vibe` | `sheet` | Open a spreadsheet in the interactive viewer (TUI) — bare call fzf-picks from recent spreadsheets |
| `bounce` | `export` | Export (Sheets→CSV/JSON, Docs→txt/html) |
| `regulate` | `audit` | Audit who can reach the Drive files you own |
| `dubs` | `duplicates` | Find duplicate files you own — exact hash matches, plus same-name Docs/Sheets to check by hand. TUI picker lets you keep one copy and trash the rest |
| `holla` | `email` | Browse Gmail labels/messages (TUI): counts, drill in, archive a message to Drive as a long-term PDF (filed by year) — or, from the label view, archive a whole label at once, filed together in one folder by label name — filter by sender/subject, sort by size, open in browser, preview body (`tab` to scroll it with j/k), delete (trash), delete an empty label; `--label`/`--term`/`--json` for scripting |
| `dj` | `scripts` | List your Apps Script projects, recent runs, pull/push source, or open one (triggers still browser-based) |
| `mothership` | `mcp` | Start the MCP server on stdio |
| `grind` | `agenda` | Next week's Calendar events — `--since DAYS` also reaches backwards, for reviewing a week that already happened. Opt-in: run `gfunk mount-up --with-calendar` first — without it, no Calendar scope is ever requested |

### snoop — Drive browser

**Folder browser** — folders, docs, sheets with dates:

![snoop browse](docs/screenshots/snoop_browse.svg)

**Preview pane** — select a file to see its content:

![snoop preview](docs/screenshots/snoop_preview.svg)

### vibe — spreadsheet viewer

**Spreadsheet view** — navigate with h/j/k/l, zebra stripes:

![vibe table](docs/screenshots/vibe_table.svg)

**Search** — filter rows by any column:

![vibe search](docs/screenshots/vibe_search.svg)

### regulate — permission audit

**Audit view** — files grouped by folder, exposure level, who can see them:

![regulate audit](docs/screenshots/regulate_audit.svg)

### dubs — duplicate finder

**Duplicates view** — grouped by match type, keep/delete/open:

![dubs groups](docs/screenshots/dubs_groups.svg)

### holla — Gmail browser

**Labels view** — drill into any label to see messages:

![holla labels](docs/screenshots/holla_labels.svg)

**Messages view** — filter, sort, archive, delete:

![holla messages](docs/screenshots/holla_messages.svg)

**Preview pane** — tab to open, j/k to scroll:

![holla preview](docs/screenshots/holla_preview.svg)

**Filter** — narrow by sender or subject:

![holla filter](docs/screenshots/holla_filter.svg)

**Sort by size** — find the big ones:

![holla sorted](docs/screenshots/holla_sorted.svg)

### grind — calendar agenda

**Week view** — time bars, load indicators, conflict warnings:

![grind week](docs/screenshots/grind_week.svg)

**Expanded event** — attendees, location, duration:

![grind expanded](docs/screenshots/grind_expanded.svg)

## Development

```bash
uv sync
uv run pytest
pre-commit install
```

<!-- tree:start -->

```
gfunk/
|-- .claude/
|   |-- CLAUDE.md
|   `-- settings.json
|-- .github/
|   |-- workflows/
|   |   |-- ci.yml
|   |   `-- publish.yml
|   `-- dependabot.yml
|-- docs/
|   `-- screenshots/
|       |-- dubs_groups.svg
|       |-- grind_expanded.svg
|       |-- grind_week.svg
|       |-- holla_filter.svg
|       |-- holla_labels.svg
|       |-- holla_messages.svg
|       |-- holla_preview.svg
|       |-- holla_sorted.svg
|       |-- regulate_audit.svg
|       |-- snoop_browse.svg
|       |-- snoop_preview.svg
|       |-- vibe_search.svg
|       `-- vibe_table.svg
|-- scripts/
|   |-- capture_screenshots.py
|   `-- release.py
|-- src/
|   `-- gfunk/
|       |-- __init__.py
|       |-- __main__.py
|       |-- auth.py
|       |-- bootstrap.py
|       |-- browser.py
|       |-- cache.py
|       |-- cli.py
|       |-- demo_data.py
|       |-- dubs.py
|       |-- dubs_tui.py
|       |-- errors.py
|       |-- gmail.py
|       |-- grind_tui.py
|       |-- holla_tui.py
|       |-- mcp_config.py
|       |-- mothership.py
|       |-- mothership_config.py
|       |-- regulate.py
|       |-- regulate_tui.py
|       |-- snoop_tui.py
|       |-- vibe.py
|       `-- workspace.py
|-- tests/
|   |-- conftest.py
|   |-- test_auth.py
|   |-- test_bootstrap.py
|   |-- test_browser.py
|   |-- test_cache.py
|   |-- test_capture_screenshots.py
|   |-- test_cli.py
|   |-- test_cli_bounce.py
|   |-- test_cli_bounce_json.py
|   |-- test_cli_dj.py
|   |-- test_cli_dj_list.py
|   |-- test_cli_drop.py
|   |-- test_cli_dubs.py
|   |-- test_cli_grind.py
|   |-- test_cli_holla.py
|   |-- test_cli_mothership.py
|   |-- test_cli_mount_up.py
|   |-- test_cli_peep.py
|   |-- test_cli_peep_open.py
|   |-- test_cli_pickers.py
|   |-- test_cli_regulate.py
|   |-- test_cli_sample.py
|   |-- test_cli_snoop_delete.py
|   |-- test_cli_snoop_move.py
|   |-- test_cli_snoop_peek.py
|   |-- test_cli_snoop_sheet.py
|   |-- test_cli_snoop_walk.py
|   |-- test_cli_utils.py
|   |-- test_cli_vibe.py
|   |-- test_cli_vibe_command.py
|   |-- test_demo_data.py
|   |-- test_dubs.py
|   |-- test_dubs_tui.py
|   |-- test_errors.py
|   |-- test_gmail.py
|   |-- test_grind_render.py
|   |-- test_grind_tui.py
|   |-- test_holla_tui.py
|   |-- test_mcp_config.py
|   |-- test_mothership.py
|   |-- test_mothership_config.py
|   |-- test_regulate.py
|   |-- test_regulate_tui.py
|   |-- test_release.py
|   |-- test_snoop_tui.py
|   |-- test_snoop_tui_actions.py
|   |-- test_tui_keys.py
|   |-- test_vibe_tui.py
|   |-- test_workspace.py
|   |-- test_workspace_gmail.py
|   |-- test_workspace_script_files.py
|   `-- test_workspace_scripts.py
|-- .gitignore
|-- .pre-commit-config.yaml
|-- .ruff.toml
|-- CHANGELOG.md
|-- Justfile
|-- LICENSE
|-- pyproject.toml
|-- README.md
`-- uv.lock
```

<!-- tree:end -->
