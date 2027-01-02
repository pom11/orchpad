# orchpad

A task and notes pad for the command line. Pure Python 3.10+, no runtime
dependencies, one JSON store per pad. orchpad is a port of
[taskbook](https://github.com/klaudiosinani/taskbook) (MIT) with the same flat
flag syntax, plus reminders-style fields (due, remind, repeat, notes, URL,
tags, subtasks), a concurrency-safe atomic store, `--json` everywhere,
multi-pad views, an Apple Reminders sync, and a Hermes agent plugin.

Status: early development. The CLI surface and storage format may
still change between minor releases. The shipped version is the one in
``pyproject.toml`` — print it with ``orchpad --version``; this page never
restates it, so it cannot disagree.

## Install

Requires Python 3.10 or newer.

```sh
pip install git+https://github.com/pom11/orchpad
```

This puts three console scripts on `PATH`: `orchpad`, its alias `op`, and
`orchpad-hermes` (the Hermes plugin installer). `python -m orchpad` works
without installing the scripts.

Development install:

```sh
git clone https://github.com/pom11/orchpad
cd orchpad
python -m pip install -e ".[dev]"
python -m pytest
```

## Quick start

CLI — a first session, with its real output (the `due:` date below reflects
the day of the run):

```console
$ op -t 'fix README flags @work due:tomorrow'
Added task 1: fix README flags
$ op -n 'remember to tag the release @work'
Added note 2: remember to tag the release
$ op -t 'demo @work'
Added task 3: demo
$ op -c 1
Checked 1 item.
$ op
work
    3. ☐ demo
    1. ✔ fix README flags due:2026-12-30
    2. # remember to tag the release

50% of all tasks complete · 1 done · 0 in progress · 1 pending · 1 notes
```

Other verbs you will reach for: `-b` (in progress), `-s` (star), `-p ID N`
(priority), `-f TEXT` (find), `-l today` (filters), `-i` (timeline),
`--stats`, `-a` (archive), `show`, `watch`. All are listed under
[actions](#actions).

Python:

```python
from orchpad import Pad

pad = Pad()  # $ORCHPAD_HOME or ~/.orchpad
task = pad.add_task("write the release notes", boards=["work"], priority=3)
pad.begin(task.id)
pad.check(task.id)
pad.link(task.id, "kanban", "board/t_123")
print(pad.stats())
```

The pad directory defaults to `$ORCHPAD_HOME`, else `~/.orchpad`. Pick another
pad per command with `--pad-dir DIR`; `op --where` prints the directory in
use.

## Command line reference

`orchpad` takes exactly one action per call. Combining two actions is a user
error (exit 1). With no action, the board view is printed.

### Actions

| Flag | Meaning |
| --- | --- |
| *(none)* | Board view of active items, plus footer line |
| `-t`, `--task DESC...` | Add a task (inline tokens below are parsed out) |
| `-n`, `--note DESC...` | Add a note (`p:` does not apply) |
| `--sub PARENT_ID DESC...` | Add a subtask; inherits the parent's boards unless it names its own `@board` |
| `-c`, `--check ID...` | Toggle `done`; refuses a parent with open subtasks unless `--force` |
| `-b`, `--begin ID...` | Toggle `in_progress` |
| `-s`, `--star ID...` | Toggle the star |
| `-p`, `--priority ID N` | Set priority 1 (normal), 2 (medium) or 3 (high) |
| `-e`, `--edit ID TEXT...` | Replace an item's description |
| `-m`, `--move ID BOARD...` | Replace an item's boards |
| `--due ID WHEN` | Set due date (empty string or `none` clears) |
| `--remind ID WHEN` | Set reminder datetime (empty string or `none` clears) |
| `--repeat ID REPEAT` | Set a repeat rule (`none` clears) |
| `--notes ID TEXT...` | Replace an item's multi-line notes |
| `--url ID URL` | Set or clear an item's URL |
| `--tags ID TAG...` | Replace an item's tags |
| `-l`, `--list [FILTER...]` | List items by status, kind, star, archive or board |
| `-f`, `--find TEXT...` | Case-insensitive substring search of descriptions |
| `-i`, `--timeline` | Group active items by creation date, newest first |
| `--stats` | Task counts and percent done |
| `-a`, `--archive` | List archived items |
| `-d`, `--delete ID...` | Move items to the archive; refuses a parent with open subtasks unless `--force` |
| `-r`, `--restore ID...` | Restore archived items, same ids |
| `--clear` | Archive every done task |
| `--where` | Print the pad directory |
| `--pad-dir DIR` | Use this pad directory (combines with any action) |
| `--force` | Allow `-c` or `-d` on a parent with open subtasks |
| `--json` | Emit JSON instead of text (any action) |
| `-v`, `--version` | Print the version |

Ids accept spaces or commas (`op -c 1 2`, `op -c 1,2`) and an optional
leading `@` (`op -c @1`). Ids are unique per pad and never reused, including
after delete and restore. Commands that also take a value (`-e`, `-m`,
`--notes`, `--tags`, `--sub`) read the id from the first argument only;
everything after it is the value, never a second id.

### Inline tokens

`-t`, `-n` and `--sub` parse these tokens out of the description text; what
remains is the stored description.

| Token | Meaning |
| --- | --- |
| `@board` | Put the item on a board (repeatable) |
| `#tag` | Add a tag (repeatable) |
| `p:1` / `p:2` / `p:3` | Priority (tasks only) |
| `due:WHEN` | Due date |
| `remind:WHEN` | Reminder datetime |
| `every:REPEAT` | Repeat rule |
| `url:URL` | Reference URL |

```sh
op -t 'pay rent due:2026-12-01 #home'
op -t 'standup every:weekdays due:today 09:00'
```

### WHEN values (`due`, `remind`)

- ISO date: `2026-12-01`
- ISO datetime with offset: `2026-12-01T17:00:00+01:00`
- Relative day: `today`, `tomorrow`, `yesterday`
- Weekday: `mon`..`sun` or full names (`friday`, `tues`, `thur`/`thurs`
  accepted). A bare weekday resolves to the next matching day, today
  included; with a time attached, a time that has already passed today rolls
  the date to next week.
- Offsets: `+3d`, `+2w` give dates, `+1h` gives a datetime
- A time may follow a relative day or weekday: `due:today 18:00`
- An empty string or `none` clears the field

A date without a time stays date-only. A reminder always stores a datetime:
a date-only reminder value lands at 09:00 local time.

### REPEAT values

`none`, `daily`, `weekdays`, `weekly`, `monthly`, `yearly`, `every N days`,
`every N weeks` (singular `day`/`week` accepted), plus the shorthands `2d`
and `3w`. Checking a repeating task keeps the done item and appends a fresh
pending occurrence with `due` and `remind` advanced past now. Un-checking
takes that fresh copy back, provided nothing touched it: an occurrence you
completed or renamed is real work and stays.

### List filters (`-l`)

All given filters must match (`op -l work #urgent`). Recognised filters:

- Status: `pending`, `in_progress`, `done`
- Kind: `task`, `note`
- `starred`, `archived`
- Due views: `today`, `overdue`, `upcoming` (due within the next 7 days),
  `scheduled` (has a due date). These show open tasks only unless `done` is
  also given.
- `#tag` — has that tag
- Anything else is treated as a board name

Continuing the session from the quick start:

```console
$ op -t 'urgent fix due:today 18:00 #urgent'
Added task 4: urgent fix
$ op -l today
  4. ☐ urgent fix due:2026-12-29 18:00 #urgent  [My Board]

33% of all tasks complete · 1 done · 0 in progress · 2 pending · 1 notes
```

### Output, colour, exit codes

Item lines read `id. symbol description [p2|p3] [★] [due:…|overdue:…]
[remind:…] [repeat:…] [link:…] [notes] [#tag…]` and, in the flat views
(`-l`, `-f`, `-a`, `-i`), a trailing
`[board·board]` tag. Notes render as `#`; statuses as `☐` (pending), `…`
(in progress), `✔` (done). Unicode symbols are used when stdout's encoding
can represent them, otherwise ASCII (`[ ]`, `[~]`, `[x]`, boards joined
with `|`).

Toggle verbs print which direction happened: `-c` answers `Checked N
item(s).` or `Reopened N item(s).` (a mixed batch: `Checked 1, reopened
1.`), `--begin` says `Started`/`Stopped`, `--star` says
`Starred`/`Unstarred`; a repeating check adds its fresh copy as
`Next occurrence: ID.`

ANSI colour is enabled only when all of: stdout is a TTY, `NO_COLOR` is not
set, and `TERM` is not `dumb`. Overdue items are red, done green, in
progress yellow, high priority red, medium blue, notes dim.
`orchpad show`/`watch` add `--color auto|always|never` to override.

Exit codes: `0` success, `1` user error (bad flags, unknown ids, bad
values — including argparse usage errors), `2` store error (corrupt JSON,
unsupported schema version, unreadable file).

```console
$ op -c 999
error: no item with id 999
$ echo $?
1
```

### `--json`

Every read action and every write accepts `--json`; reads emit full item
objects, writes emit the items they created or changed. Continuing the
session, one write with `--json` (several fields elided; the real output
lists every field, one per line, indent 2):

```console
$ op -c 3 --json
{
  "items": [
    {
      "id": 3,
      "kind": "task",
      "description": "demo",
      "boards": ["work"],
      "status": "done",
      "completed_at": "2026-12-29T09:28:18+00:00"
    }
  ]
}
```

## `orchpad show` and `orchpad watch`

`show` renders whole pads, one pad per command or many at once.

```sh
orchpad show                      # the default pad
orchpad show PAD_DIR ...          # several pads, named headers
orchpad show --all-under DIR      # every */orchpad/ directory below DIR
```

| Option | Meaning |
| --- | --- |
| `PAD_DIR ...` | Pad directories (default: `$ORCHPAD_HOME` or `~/.orchpad`) |
| `--all-under DIR` | Discover every `*/orchpad/` pad below DIR (repeatable) |
| `-a`, `--archived` | Include archived items in the display, marked `[archived]` |
| `--json` | Emit the whole view as JSON |
| `--color {auto,always,never}` | Colour override (default `auto`) |
| `--width N` | Line width, minimum 20 (default: terminal width, else 100) |

A header names a pad by its parent directory, so two pad directories that
share a parent print identical headers.

Items are grouped by board (default board first), sorted by status
(`in_progress`, `pending`, `done`, notes), then due date, then priority
descending, then id; subtasks are indented under their parent. Each line
carries an age suffix (`now`, `3m`, `5h`, `2d`) and, when set,
`kanban:BOARD/CARD`. Descriptions are truncated with an ellipsis to fit the
width. The footer counts active items only.

`watch` takes the same options plus `-n SECONDS` (poll interval, default 2,
must be positive). It clears the screen and redraws only when
`storage.json`/`archive.json` change or every 30 seconds. Ctrl+C exits 0.
On systems with a `watch` command you can also use it directly:
`watch -c orchpad show --color always`.

`show` never creates a pad directory. A nonexistent or misspelled path
named on the command line prints `error: no pad directory at DIR` to
stderr and exits 1; a pad directory that exists but holds no files
prints `Empty pad.` followed by the zeroed footer, and exits 0. A pad
never named stays a legitimately empty default: `show` with no path
prints `Empty pad.` and exits 0.

## Python API

`from orchpad import Pad` — every method mirrors a CLI action.

| Method | Returns | Notes |
| --- | --- | --- |
| `Pad(path=None, *, clock=None)` | `Pad` | Default path `$ORCHPAD_HOME` / `~/.orchpad` |
| `add_task(desc, boards=None, priority=1, *, due=None, remind_at=None, repeat=None, notes=None, url=None, tags=None, parent=None)` | `Item` | Status starts `pending` |
| `add_note(desc, boards=None, *, due=None, remind_at=None, repeat=None, notes=None, url=None, tags=None, parent=None)` | `Item` | Notes have no status or priority |
| `check(*ids, force=False)` | `list[Item]` | Toggle done; `force` allows a parent with open subtasks; repeating tasks append the next occurrence |
| `begin(*ids)` | `list[Item]` | Toggle in progress |
| `star(*ids)` | `list[Item]` | Toggle the star |
| `set_priority(id, priority)` | `Item` | 1, 2 or 3 (tasks only) |
| `edit(id, desc)` | `Item` | Replace description (max 4000 chars) |
| `move(id, boards)` | `Item` | Replace board list |
| `link(id, key, value)` | `Item` | Attach a free-form link, e.g. `("kanban", "board/t_1")` |
| `edit_fields(id, **fields)` | `Item` | Set any of `description`, `due`, `remind_at`, `repeat`, `notes`, `url`, `tags`, `parent`; `None` clears |
| `set_due(id, due)`, `set_remind_at(id, remind_at)`, `set_repeat(id, repeat)`, `set_notes(id, notes)`, `set_url(id, url)`, `set_tags(id, tags)`, `set_parent(id, parent)` | `Item` | Wrappers over `edit_fields` |
| `delete(*ids, force=False)` | `list[Item]` | Archive; refuses a parent with open subtasks unless `force` |
| `restore(*ids)` | `list[Item]` | Archived back to active, same ids |
| `clear()` | `list[Item]` | Archive every done task |
| `list(*attrs)` | `list[Item]` | Filters as under [list filters](#list-filters-l) |
| `find(text)` | `list[Item]` | Case-insensitive substring search |
| `boards()` | `dict[str, list[Item]]` | Active items grouped by board, default board first |
| `timeline()` | `dict[str, list[Item]]` | Active items grouped by creation date, newest first |
| `stats()` | `dict[str, int]` | `done`, `in_progress`, `pending`, `notes`, `percent_done` |

An `Item` carries `id`, `kind`, `description`, `boards`, `priority`,
`starred`, `status`, `created_at`, `updated_at`, `links`, `archived_at`,
`due`, `remind_at`, `repeat`, `notes` (max 20000 chars), `url`, `tags`,
`parent` and `completed_at`. Unknown ids raise `KeyError`; bad values raise
`ValueError`; corrupt or unsupported store files raise `StoreError`. The API
takes stored forms only (`2026-12-01`, `2026-12-01T17:00:00+01:00`,
`weekly`); the CLI is what translates `due:today` style input.

## Apple Reminders sync

`orchpad sync reminders` maps orchpad boards to Apple Reminders lists and
reconciles them through `osascript -l JavaScript` (JXA, no extra Python
dependencies). macOS only — the command refuses elsewhere with exit 1.

```sh
orchpad sync reminders --map work=Reminders             # dry run, prints the plan
orchpad sync reminders --map work=Reminders --apply     # write
orchpad sync reminders --save --map work=Reminders      # remember the mapping
orchpad sync reminders                                  # use saved mappings
orchpad sync reminders --map work=Reminders --direction to-reminders --apply
```

| Flag | Meaning |
| --- | --- |
| `--map BOARD=LIST` | Map one board to one Reminders list (repeatable) |
| `--save` | Save the given `--map` entries in `<pad>/sync.json` (needs at least one `--map`) |
| `--apply` | Write the planned changes (default is a dry run) |
| `--direction {both,to-reminders,from-reminders}` | Sync direction (default `both`) |
| `--exclude-list NAME` | Refuse to sync this Reminders list (repeatable) |
| `--pad-dir DIR` | Use this pad directory |
| `--json` | Emit the plan as JSON |

Safety model:

- Only lists named by `--map` or saved in `<pad>/sync.json` are ever read or
  written; every other list is invisible to the sync.
- Nothing is written to Reminders without `--apply`; the pairing state file
  `<pad>/sync-reminders.json` is written only after an apply.
- One sync at a time per pad: a second sync waits up to 10 s for the first
  to finish, then answers `error: pad busy: …` (exit 2) rather than
  interleaving and losing a run's pairs.
- Every `osascript` call has a 2-minute deadline: a hung Reminders.app or
  an unanswered automation-permission prompt ends the run with
  `error: osascript timed out after 120s …` instead of blocking forever.
- `--save` writes `<pad>/sync.json` only after the backend has accepted the
  mappings, so a refused mapping never becomes the default for later runs.
- Reminders lists are never created or deleted — only reminders inside a
  mapped list change.
- A deletion on either side propagates only for a pair recorded by an
  earlier sync. The first sync can never delete anything.
- `--exclude-list NAME` and the `ORCHPAD_SYNC_DENY` environment variable
  (comma-separated list names) refuse the whole run if a mapped list is on
  the deny list.

Field mapping:

| orchpad | Apple Reminders |
| --- | --- |
| `description` | name (title) |
| `notes` + `url` | `body` (URL appended as a `URL: ` line, parsed back out) |
| `due` | `dueDate` |
| `remind_at` | `remindMeDate` |
| `priority` 1 / 2 / 3 | `priority` 0 (none) / 5 (medium) / 1 (high); Reminders "low" (9) folds back to 1 |
| `starred` | `flagged` |
| `done` | `completed` (`completionDate` is read-only; Reminders stamps it) |

Repeat rules and subtasks stay orchpad-only because JXA does not expose
them; those items are reported as skipped. One item failing does not stop
the others, but it makes the run exit 1; re-running `--apply` retries the
failures.

## Hermes plugin

`orchpad-hermes` installs a bundled Hermes plugin that gives every agent
profile its own private pad — for the orchestrator's follow-ups, ideas,
observations and waiting-on items — plus four agent tools.

```sh
orchpad-hermes install --hermes-home ~/.hermes
orchpad-hermes install --hermes-home ~/.hermes --profile worker
```

| Argument | Meaning |
| --- | --- |
| `install` / `audit-shared` | Verb (default `install`) |
| `--hermes-home DIR` | Required. Hermes root (default profile lives at the root; named profiles at `<root>/profiles/NAME`) |
| `--profile NAME` | Install for (or audit on behalf of) a named profile |
| `--json` | Machine-readable result |

`install` copies `plugin.yaml`, `__init__.py` and `tools.py` into
`<profile home>/plugins/orchpad`, rewriting only files whose contents
changed; re-running it is idempotent.

The plugin serves the active profile's pad at
`<profile home>/orchpad`. Resolution follows Hermes' own precedence:

1. a context-local Hermes profile override (inside a Hermes process),
2. the `HERMES_HOME` environment variable,
3. the default root `$HOME/.hermes`, with the `active_profile` sticky file
   (set by `hermes profile use`) applied when it names a profile,
4. the default root itself.

A named profile whose home cannot be resolved raises a clear error instead
of falling back to the default profile's pad. That is by design: a pad under
the Hermes root belongs to the default profile, and silently serving it to a
named profile is how two orchestrators end up sharing one list.

### Agent tools

All four return a JSON string carrying an `ok` flag.

- `orchpad_add` — `description` (required); optional `kind`
  (`task`|`note`), `boards`, `priority` (1/2/3), and any of the fields
  `due`, `remind_at`, `repeat`, `notes`, `url`, `tags`, `parent`.
- `orchpad_update` — `id` + `action` (required); `action` is one of
  `check`, `begin`, `star`, `priority`, `edit`, `move`, `delete`,
  `restore`, `due`, `remind`, `repeat`, `notes`, `url`, `tags`, `parent`.
  `value` carries the action's argument (a priority number, new text, a
  board-name list, or the field's new value). `force: true` lets `check`
  pass a parent with open subtasks. Any of the field names may accompany
  the action to set extra fields in the same call — except the one the
  action itself writes: `action: "due"` plus a top-level `due` is refused
  as `due given twice` instead of letting the last write win silently.
- `orchpad_list` — `filters` (same grammar as
  [list filters](#list-filters-l)), `board` (shorthand),
  `include_archived`. Side effect, by design: before returning, it checks
  off every open task whose linked kanban card is `done` or `archived`
  (best effort; a card's status is re-read at most every 5 minutes).
  Items carrying a kanban link also report that read as
  `kanban_status` (`null` when it could not be read).
- `orchpad_promote` — `id` + `board` (kanban board slug) required;
  optional `assignee`, `title` (default: the item's first line). Runs
  `hermes kanban --board BOARD create TITLE --body-file - --json
  --idempotency-key KEY [--assignee NAME]` with the item text plus a
  back-reference to the pad item, records the result as
  `links["kanban"] = "BOARD/CARD"` and marks
  the item `in_progress`. Only tasks can be promoted. An item that
  already has a `kanban` link returns that card (`already_linked: true`)
  — a second promote never makes a second one. The card is created with
  `--idempotency-key` scoped to the pad and item, so retrying a
  half-finished promote (card created, link-back failed) re-links the
  same card instead of creating a duplicate.

To find items a named profile left in the shared root pad before
per-profile pads were enforced:

```sh
orchpad-hermes audit-shared --hermes-home ~/.hermes --profile worker
```

It lists the shared-pad items, flags the ones absent from that profile's
own pad, and prints a dry-run move plan. It never writes, moves or deletes
store data, and it requires `--profile` (exit 2 without it).

## Limitations

Facts about current behaviour, stated plainly:

- Pad lock waits are bounded: a write whose lock is held by another
  process gives up after 10 seconds with `error: pad busy: …; retry
  shortly` (exit 2) instead of hanging until you press Ctrl+C.
- Reminders sync skips repeat rules and subtasks, never creates or deletes
  Reminders lists, and propagates deletions only for pairs from an earlier
  sync.
- An `osascript` call that exceeds 120 seconds raises a `SyncError`
  naming Reminders.app as the suspect; a hung app no longer hangs a sync
  forever.
- `orchpad_promote` needs the `hermes` executable on `PATH`, and a kanban
  call that exceeds 120 seconds is killed as an error.
- `orchpad-hermes audit-shared` opens the pads it reads, and opening a pad
  creates its directory and `.lock` file if they do not exist. The audit
  writes no store data, but it does create empty pad directories.
- A storage document with an unknown future `version` is refused rather
  than truncated (exit 2).

## Storage format and layout

One directory is one pad. Default location: `$ORCHPAD_HOME`, else
`~/.orchpad`; anything else via `--pad-dir`.

| Path | Contents |
| --- | --- |
| `storage.json` | Active items |
| `archive.json` | Archived items |
| `.lock` | Cross-process `fcntl.flock` lock file |
| `sync.json` | Saved Reminders mappings (`--save`) |
| `sync.lock` | Sync-scoped lock: one sync per pad at a time |
| `sync-reminders.json` | Reminders pairing state (written on `--apply`) |

Each document is `{"version": 2, "next_id": N, "items": {"1": {...}}}`,
keyed by item id. Every read-modify-write runs under the lock; every write
goes to a temporary file in the same directory, is fsynced, and is moved
into place with `os.replace`, then the directory is fsynced. A transaction
that moves an item between the two documents writes the document that
gained the item first, so a crash mid-move leaves the item in both
documents, not in neither. Version 1 documents (without the reminders-style
fields) are read losslessly and rewritten as version 2 on the first write.
Unknown future versions are refused.

## Credits

- [taskbook](https://github.com/klaudiosinani/taskbook) by Klaudio Sinani
  (MIT) — the original CLI, flag grammar and board/note model that orchpad
  ports.
- The Hermes plugin integrates with the
  [Hermes](https://hermes-agent.nousresearch.com) agent (per-profile pads,
  kanban promotion).

MIT licensed.
