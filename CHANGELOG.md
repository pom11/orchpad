# Changelog

All notable changes to orchpad. The shipped version lives in
`pyproject.toml` (`orchpad --version`).

## 0.3.4 — 2027-01-02

### Changed — CLI output

- The toggle verbs name their direction instead of printing
  `Updated N item(s).` for every one of them.
  `--check` answers `Checked N item(s).` or `Reopened N item(s).`
  (a mixed batch: `Checked 1, reopened 1.`), `--begin` answers
  `Started` / `Stopped`, `--star` answers `Starred` / `Unstarred`.
  A `--check` of a repeating task ends with `Next occurrence: ID.`
  and no longer counts the fresh copy among the checked items.
  `--json` output is unchanged.
- The human item lines now show the reminders-style fields that were
  invisible without `--json`: `remind:…`, `repeat:…`, `link:…` and a
  bare `notes` marker when notes are set.

### Changed — behaviour

- Un-checking a repeating task removes the still-pending occurrence the
  previous check created, so a mis-clicked repeat no longer leaves a
  phantom duplicate on the pad. An occurrence that was completed or
  edited is kept.
- The `orchpad_update` tool refuses a field given twice — as the action
  (`action: "due"`, `action: "remind"`, …) and again as a top-level
  field of the same name — with `… given twice` instead of applying two
  writes where the last silently won.
- `orchpad_list` items carrying a kanban link now include the linked
  card's state as `kanban_status` (`null` when it could not be read),
  the read the auto-check had already paid for.

### Fixed — docs

- The plugin package docstring installs with the real `orchpad-hermes`
  console script; it advertised a verb the main CLI never had.
- The README status line no longer restates a version, so it cannot
  disagree with the released one.
