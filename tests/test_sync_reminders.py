"""Tests for the opt-in Apple Reminders sync.

Everything here uses the in-memory fake backend.  The real JXA backend is
never invoked: no test runs ``osascript`` or reads the operator's lists.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from orchpad import cli, sync_reminders
from orchpad.pad import Pad
from orchpad.sync_reminders import (
    MAPS_FILENAME,
    STATE_FILENAME,
    SYNC_LOCK_FILENAME,
    Reminder,
    SyncError,
    decode_body,
    encode_body,
    parse_mapping,
    run_sync,
)


class FakeBackend:
    """In-memory Reminders backend used by every test."""

    def __init__(self, lists=None):
        self.lists = {
            name: [replace(reminder, list_name=name) for reminder in reminders]
            for name, reminders in (lists or {}).items()
        }
        self.fetches = []
        self.creates = 0
        self.updates = 0
        self.deletes = 0
        self._next = 1
        self._clock = 0

    def _stamp(self):
        self._clock += 1
        return f"2026-01-01T00:00:{self._clock:02d}+00:00"

    def fetch(self, list_name):
        if list_name not in self.lists:
            raise SyncError(f"no such Reminders list {list_name!r}")
        self.fetches.append(list_name)
        return [replace(reminder) for reminder in self.lists[list_name]]

    def create(self, list_name, reminder):
        if list_name not in self.lists:
            raise SyncError(f"no such Reminders list {list_name!r}")
        created = replace(
            reminder,
            id=f"fake-{self._next}",
            list_name=list_name,
            modified_at=self._stamp(),
        )
        self._next += 1
        self.creates += 1
        self.lists[list_name].append(created)
        return replace(created)

    def update(self, reminder):
        for index, current in enumerate(self.lists.get(reminder.list_name, [])):
            if current.id == reminder.id:
                updated = replace(reminder, modified_at=self._stamp())
                self.lists[reminder.list_name][index] = updated
                self.updates += 1
                return replace(updated)
        raise SyncError(f"no reminder {reminder.id!r}")

    def delete(self, reminder):
        reminders = self.lists.get(reminder.list_name, [])
        for index, current in enumerate(reminders):
            if current.id == reminder.id:
                del reminders[index]
                self.deletes += 1
                return
        raise SyncError(f"no reminder {reminder.id!r}")

    # -- helpers ---------------------------------------------------------

    def by_title(self, list_name):
        return {reminder.title: reminder for reminder in self.lists[list_name]}

    def titles(self, list_name):
        return sorted(reminder.title for reminder in self.lists[list_name])

    def touch(self, list_name, reminder_id, *, modified_at=None, **changes):
        for index, current in enumerate(self.lists[list_name]):
            if current.id == reminder_id:
                updated = replace(
                    current,
                    modified_at=(
                        modified_at
                        if modified_at is not None
                        else "2099-01-01T00:00:00+00:00"
                    ),
                    **changes,
                )
                self.lists[list_name][index] = updated
                return updated
        raise AssertionError(f"no reminder {reminder_id!r}")

    def remove(self, list_name, reminder_id):
        self.lists[list_name] = [
            reminder
            for reminder in self.lists[list_name]
            if reminder.id != reminder_id
        ]


LOCAL_TZ = timezone(timedelta(hours=2))


def _jxa_local(value, zone):
    """Spell a stored date the way JXA's ``localIso`` does: wall clock + offset."""

    if value is None:
        return None
    moment = datetime.fromisoformat(value.strip())
    if moment.tzinfo is None:
        # Reminders' dictionary parses date-only and naive values as local.
        moment = moment.replace(tzinfo=zone)
    return moment.astimezone(zone).replace(microsecond=0).isoformat()


class LocalBackend(FakeBackend):
    """Fake backend that stores dates like Apple Reminders/JXA.

    A date-only value is local midnight, and every stored date reads back as
    local wall-clock time with an offset.  That is exactly the behaviour that
    makes UTC midnight (02:00 in this zone) distinguishable from a date.
    """

    def __init__(self, lists=None, zone=LOCAL_TZ):
        self.zone = zone
        super().__init__(lists)

    def _stored(self, reminder):
        return replace(
            reminder,
            due=_jxa_local(reminder.due, self.zone),
            remind=_jxa_local(reminder.remind, self.zone),
            completed_at=_jxa_local(reminder.completed_at, self.zone),
        )

    def create(self, list_name, reminder):
        return super().create(list_name, self._stored(reminder))

    def update(self, reminder):
        return super().update(self._stored(reminder))


@pytest.fixture()
def pad(tmp_path):
    return Pad(tmp_path / "pad")


def sync(pad, backend, maps=("Work=Orchpad",), **kwargs):
    return run_sync(pad, list(maps), backend=backend, **kwargs)


def state_pairs(pad):
    data = json.loads((pad.path / STATE_FILENAME).read_text(encoding="utf-8"))
    return data["pairs"]


# ---------------------------------------------------------------------------
# First sync, both directions


def test_first_sync_creates_both_ways_and_is_idempotent(pad):
    pad.add_task(
        "local task",
        ["Work"],
        priority=2,
        due="2026-12-01",
        notes="hello",
        url="https://example.invalid/x",
    )
    backend = FakeBackend(
        {
            "Orchpad": [Reminder("remote-1", "Orchpad", "remote task")],
            "Other": [Reminder("other-1", "Other", "keep me private")],
        }
    )

    plan = sync(pad, backend)
    assert plan["apply"] is False
    assert {action["action"] for action in plan["actions"]} == {
        "create-reminder",
        "create-item",
    }
    # Dry run changed nothing anywhere.
    assert backend.titles("Orchpad") == ["remote task"]
    assert [item.description for item in pad.list()] == ["local task"]
    assert not (pad.path / STATE_FILENAME).exists()

    applied = sync(pad, backend, apply=True)
    assert applied["apply"] is True
    assert backend.titles("Orchpad") == ["local task", "remote task"]
    assert sorted(item.description for item in pad.list()) == [
        "local task",
        "remote task",
    ]
    assert backend.titles("Other") == ["keep me private"]
    assert backend.deletes == 0
    assert backend.fetches == ["Orchpad", "Orchpad"]

    local = backend.by_title("Orchpad")["local task"]
    assert local.priority == 5
    assert local.due == "2026-12-01"
    assert local.body == "hello\n\nURL: https://example.invalid/x"

    imported = next(item for item in pad.list() if item.description == "remote task")
    assert imported.boards == ["Work"]

    assert len(state_pairs(pad)) == 2
    assert sync(pad, backend)["actions"] == []


def test_completed_reminder_imports_as_done(pad):
    backend = FakeBackend(
        {
            "Orchpad": [
                Reminder(
                    "remote-1",
                    "Orchpad",
                    "already done",
                    completed=True,
                    completed_at="2026-11-01T00:00:00+00:00",
                )
            ]
        }
    )
    sync(pad, backend, apply=True)
    item = pad.list()[0]
    assert item.status == "done"
    assert item.completed_at == "2026-11-01T00:00:00+00:00"


def test_notes_are_skipped_and_reported(pad):
    pad.add_task("task", ["Work"])
    pad.add_note("memo", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    plan = sync(pad, backend)
    assert any("notes stay orchpad-only" in line for line in plan["skipped"])
    sync(pad, backend, apply=True)
    assert backend.titles("Orchpad") == ["task"]


def test_repeat_and_subtasks_are_reported_as_orchpad_only(pad):
    parent = pad.add_task("parent", ["Work"], repeat="weekly")
    pad.add_task("child", ["Work"], parent=parent.id)
    backend = FakeBackend({"Orchpad": []})
    plan = sync(pad, backend)
    assert any("repeat rules stay orchpad-only" in line for line in plan["warnings"])
    assert any("subtasks stay orchpad-only" in line for line in plan["warnings"])


# ---------------------------------------------------------------------------
# Updates, completion and conflicts


def test_update_from_pad(pad):
    item = pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)

    pad.edit_fields(item.id, notes="new notes", due="2026-12-02")
    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["update-reminder"]
    assert backend.by_title("Orchpad")["task"].body == ""

    sync(pad, backend, apply=True)
    reminder = backend.by_title("Orchpad")["task"]
    assert reminder.body == "new notes"
    assert reminder.due == "2026-12-02"


def test_update_from_reminder(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)
    reminder = backend.by_title("Orchpad")["task"]

    backend.touch(
        "Orchpad",
        reminder.id,
        title="renamed",
        body="remote notes\n\nURL: https://example.invalid/r",
        due="2026-12-05",
        priority=1,
        flagged=True,
    )
    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["update-item"]
    assert "Reminders changed since the last sync" in plan["actions"][0]["reason"]

    sync(pad, backend, apply=True)
    item = pad.list()[0]
    assert item.description == "renamed"
    assert item.notes == "remote notes"
    assert item.url == "https://example.invalid/r"
    assert item.due == "2026-12-05"
    assert item.priority == 3
    assert item.starred is True


def test_complete_from_pad(pad):
    item = pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)

    pad.check(item.id)
    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["complete-reminder"]

    sync(pad, backend, apply=True)
    reminder = backend.by_title("Orchpad")["task"]
    assert reminder.completed is True
    assert reminder.completed_at


def test_complete_from_reminder(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)
    reminder = backend.by_title("Orchpad")["task"]

    backend.touch(
        "Orchpad",
        reminder.id,
        completed=True,
        completed_at="2026-11-20T10:00:00+00:00",
    )
    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["complete-item"]

    sync(pad, backend, apply=True)
    item = pad.list()[0]
    assert item.status == "done"
    assert item.completed_at == "2026-11-20T10:00:00+00:00"


def test_conflict_most_recent_side_wins(pad):
    item = pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)
    reminder = backend.by_title("Orchpad")["task"]

    # Both sides changed; the pad edit is newer than the reminder's clock.
    pad.edit_fields(item.id, notes="pad edit")
    backend.touch(
        "Orchpad",
        reminder.id,
        title="old reminder edit",
        modified_at="2000-01-01T00:00:00+00:00",
    )
    plan = sync(pad, backend)
    assert plan["actions"][0]["action"] == "update-reminder"
    assert "orchpad side is newer" in plan["actions"][0]["reason"]
    sync(pad, backend, apply=True)
    assert backend.by_title("Orchpad")["task"].title == "task"

    # Now the reminder is newer and wins the conflict.
    pad.edit_fields(item.id, notes="pad edit 2")
    backend.touch(
        "Orchpad",
        reminder.id,
        title="new reminder edit",
        modified_at="2099-01-01T00:00:00+00:00",
    )
    plan = sync(pad, backend)
    assert plan["actions"][0]["action"] == "update-item"
    assert "Reminders side is newer" in plan["actions"][0]["reason"]
    sync(pad, backend, apply=True)
    assert pad.list()[0].description == "new reminder edit"


# ---------------------------------------------------------------------------
# Deletions and first-sync safety


def test_pad_deletion_removes_previously_synced_reminder(pad):
    item = pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)

    pad.delete(item.id)
    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["delete-reminder"]
    assert backend.titles("Orchpad") == ["task"]
    assert backend.deletes == 0

    sync(pad, backend, apply=True)
    assert backend.titles("Orchpad") == []
    assert backend.deletes == 1
    assert state_pairs(pad) == []


def test_reminder_deletion_archives_previously_synced_item(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)
    backend.remove("Orchpad", backend.by_title("Orchpad")["task"].id)

    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["delete-item"]
    sync(pad, backend, apply=True)
    assert pad.list() == []
    assert "1" in pad.store.load_archive()["items"]


def test_first_sync_never_deletes_anything(pad):
    pad.add_task("local only", ["Work"])
    backend = FakeBackend(
        {"Orchpad": [Reminder("remote-1", "Orchpad", "remote only")]}
    )
    plan = sync(pad, backend)
    assert plan["counts"]["total"] == 2
    assert backend.deletes == 0
    sync(pad, backend, apply=True)
    assert backend.deletes == 0
    assert sorted(item.description for item in pad.list()) == [
        "local only",
        "remote only",
    ]


# ---------------------------------------------------------------------------
# Mapping guards and directions


def test_unmapped_list_is_never_fetched_or_touched(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend(
        {
            "Orchpad": [],
            "Unmapped": [Reminder("p1", "Unmapped", "private")],
        }
    )
    sync(pad, backend, apply=True)
    assert backend.fetches == ["Orchpad"]
    assert backend.titles("Unmapped") == ["private"]


def test_exclude_list_refuses_before_any_backend_call(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend({"Private": []})
    with pytest.raises(SyncError, match="deny list"):
        sync(pad, backend, maps=["Work=Private"], exclude_lists=["Private"])
    assert backend.fetches == []
    assert backend.creates == 0
    assert not (pad.path / STATE_FILENAME).exists()


def test_environment_deny_list_refuses_case_insensitively(pad, monkeypatch):
    backend = FakeBackend({"Denied": []})
    with pytest.raises(SyncError, match="deny list"):
        run_sync(
            pad,
            ["Work=Denied"],
            backend=backend,
            env={"ORCHPAD_SYNC_DENY": "denied, something-else"},
        )
    assert backend.fetches == []


def test_missing_list_is_refused_and_never_created(pad):
    backend = FakeBackend({"Other": []})
    with pytest.raises(SyncError, match="no such Reminders list"):
        run_sync(pad, ["Work=Missing"], backend=backend)
    assert set(backend.lists) == {"Other"}
    assert backend.fetches == []


def test_to_reminders_ignores_unpaired_reminders(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend(
        {"Orchpad": [Reminder("remote-1", "Orchpad", "remote")]}
    )
    plan = sync(pad, backend, direction="to-reminders")
    assert [action["action"] for action in plan["actions"]] == ["create-reminder"]
    sync(pad, backend, direction="to-reminders", apply=True)
    assert [item.description for item in pad.list()] == ["task"]
    assert backend.titles("Orchpad") == ["remote", "task"]


def test_from_reminders_ignores_unpaired_items(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend(
        {"Orchpad": [Reminder("remote-1", "Orchpad", "remote")]}
    )
    plan = sync(pad, backend, direction="from-reminders")
    assert [action["action"] for action in plan["actions"]] == ["create-item"]
    sync(pad, backend, direction="from-reminders", apply=True)
    assert backend.titles("Orchpad") == ["remote"]


# ---------------------------------------------------------------------------
# Field mapping helpers


def test_url_and_body_round_trip():
    assert encode_body(None, "https://example.invalid/a") == (
        "URL: https://example.invalid/a"
    )
    assert decode_body("URL: https://example.invalid/a") == (
        None,
        "https://example.invalid/a",
    )
    assert encode_body("note", "https://example.invalid/b") == (
        "note\n\nURL: https://example.invalid/b"
    )
    assert decode_body("note\n\nURL: https://example.invalid/b") == (
        "note",
        "https://example.invalid/b",
    )
    assert decode_body("just notes") == ("just notes", None)
    assert decode_body("") == (None, None)


def test_priority_and_flag_mapping_from_reminder(pad):
    pad.add_task("high", ["Work"], priority=3)
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, apply=True)
    reminder = backend.by_title("Orchpad")["high"]
    assert reminder.priority == 1  # Reminders high

    backend.touch("Orchpad", reminder.id, priority=5, flagged=True)
    sync(pad, backend, apply=True)
    item = pad.list()[0]
    assert item.priority == 2  # medium
    assert item.starred is True


# ---------------------------------------------------------------------------
# Dates around midnight in non-UTC zones


def test_date_only_round_trip_is_stable_in_a_utc_plus_two_zone(pad, monkeypatch):
    monkeypatch.setattr(sync_reminders, "_local_timezone", lambda: LOCAL_TZ)
    pad.add_task("dated", ["Work"], due="2026-12-01")
    backend = LocalBackend({"Orchpad": []})

    assert sync(pad, backend, apply=True)["failures"] == []
    live = backend.by_title("Orchpad")["dated"]
    # A date-only due is local midnight, not UTC midnight.
    assert live.due == "2026-12-01T00:00:00+02:00"
    assert pad.list()[0].due == "2026-12-01"

    # Editing the pad and pushing again must not move the date.
    pad.edit_fields(pad.list()[0].id, description="dated again")
    assert sync(pad, backend, apply=True)["failures"] == []
    live = backend.by_title("Orchpad")["dated again"]
    assert live.due == "2026-12-01T00:00:00+02:00"
    assert sync(pad, backend)["actions"] == []
    assert sync(pad, backend, apply=True)["actions"] == []


def test_local_midnight_reminder_keeps_its_date_when_pushed_back(
    pad, monkeypatch
):
    monkeypatch.setattr(sync_reminders, "_local_timezone", lambda: LOCAL_TZ)
    backend = LocalBackend(
        {
            "Orchpad": [
                Reminder(
                    "remote-1",
                    "Orchpad",
                    "local midnight",
                    due="2026-12-03T00:00:00+02:00",
                    remind="2026-12-03T00:00:00+02:00",
                )
            ]
        }
    )

    sync(pad, backend, apply=True)
    item = pad.list()[0]
    assert item.due == "2026-12-03"
    assert item.remind_at == "2026-12-03T00:00:00+02:00"

    # A later pad edit pushes the reminder value back as local midnight.
    pad.edit_fields(item.id, description="local midnight edited")
    sync(pad, backend, apply=True)
    live = backend.by_title("Orchpad")["local midnight edited"]
    assert live.due == "2026-12-03T00:00:00+02:00"
    assert live.remind == "2026-12-03T00:00:00+02:00"
    assert sync(pad, backend)["actions"] == []


def test_pulled_utc_midnight_reminder_converges_after_one_run(
    pad, monkeypatch
):
    monkeypatch.setattr(sync_reminders, "_local_timezone", lambda: LOCAL_TZ)
    backend = LocalBackend(
        {
            "Orchpad": [
                Reminder(
                    "remote-1",
                    "Orchpad",
                    "utc midnight",
                    due="2026-11-30T02:00:00+02:00",
                    remind="2026-11-30T02:00:00+02:00",
                )
            ]
        }
    )

    assert sync(pad, backend, apply=True)["failures"] == []
    item = pad.list()[0]
    # UTC midnight is a real time, not a date, in this zone.
    assert item.due == "2026-11-30T00:00:00+00:00"
    assert item.remind_at == "2026-11-30T00:00:00+00:00"

    assert sync(pad, backend)["actions"] == []
    assert sync(pad, backend, apply=True)["actions"] == []


def test_update_item_stores_the_live_reminder_fingerprint(pad, monkeypatch):
    monkeypatch.setattr(sync_reminders, "_local_timezone", lambda: LOCAL_TZ)
    pad.add_task("task", ["Work"], due="2026-11-30")
    backend = LocalBackend({"Orchpad": []})
    sync(pad, backend, apply=True)

    live = backend.by_title("Orchpad")["task"]
    assert live.due == "2026-11-30T00:00:00+02:00"
    # Reminders now reports the due instant at UTC midnight.  An item pull
    # cannot represent that as a date, so the pair has to keep the live
    # reminder's own fingerprint or every later run repeats this update.
    backend.touch("Orchpad", live.id, due="2026-11-30T02:00:00+02:00")

    plan = sync(pad, backend)
    assert [action["action"] for action in plan["actions"]] == ["update-item"]
    assert sync(pad, backend, apply=True)["failures"] == []
    assert state_pairs(pad)[0]["reminder_fingerprint"]["due"] == (
        "2026-11-30T00:00:00Z"
    )
    assert sync(pad, backend)["actions"] == []
    assert sync(pad, backend, apply=True)["actions"] == []


# ---------------------------------------------------------------------------
# Saved mappings and the CLI


def test_saved_mappings_are_reused(pad):
    pad.add_task("task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    sync(pad, backend, maps=["Work=Orchpad"], save=True)
    assert (pad.path / MAPS_FILENAME).exists()
    assert not (pad.path / STATE_FILENAME).exists()

    plan = run_sync(pad, backend=backend)
    assert plan["mappings"] == [{"board": "Work", "list": "Orchpad"}]
    assert plan["counts"]["total"] == 1


def test_cli_json_plan_uses_fake_backend(tmp_path, monkeypatch, capsys):
    backend = FakeBackend(
        {"Orchpad": [Reminder("remote-1", "Orchpad", "remote task")]}
    )
    monkeypatch.setattr(sync_reminders.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(sync_reminders, "_make_backend", lambda: backend)
    pad_dir = tmp_path / "pad"

    code = cli.main(
        [
            "sync",
            "reminders",
            "--map",
            "Work=Orchpad",
            "--pad-dir",
            str(pad_dir),
            "--json",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["apply"] is False
    assert payload["counts"] == {"to_reminders": 0, "to_orchpad": 1, "total": 1}
    assert payload["actions"][0]["action"] == "create-item"
    assert not (pad_dir / STATE_FILENAME).exists()


def test_cli_refuses_non_macos(tmp_path, monkeypatch, capsys):
    def explode():  # pragma: no cover - must not be called
        raise AssertionError("backend must not be built off macOS")

    monkeypatch.setattr(sync_reminders.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sync_reminders, "_make_backend", explode)
    pad_dir = tmp_path / "pad"

    code = cli.main(
        [
            "sync",
            "reminders",
            "--map",
            "Work=Orchpad",
            "--pad-dir",
            str(pad_dir),
        ]
    )
    assert code == 1
    assert "macOS" in capsys.readouterr().err


def test_cli_requires_a_mapping(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sync_reminders.platform, "system", lambda: "Darwin")
    code = cli.main(
        ["sync", "reminders", "--pad-dir", str(tmp_path / "pad")]
    )
    assert code == 1
    assert "no list mappings" in capsys.readouterr().err


def test_corrupt_state_is_refused(pad):
    pad.path.mkdir(parents=True, exist_ok=True)
    (pad.path / STATE_FILENAME).write_text("{not json", encoding="utf-8")
    backend = FakeBackend({"Orchpad": []})
    with pytest.raises(SyncError, match="corrupt sync state"):
        sync(pad, backend)


def test_jxa_backend_uses_osascript_javascript(monkeypatch):
    calls = []

    class Completed:
        returncode = 0
        stderr = ""
        stdout = json.dumps(
            [
                {
                    "id": "x-apple-reminder://1",
                    "list_name": "Orchpad",
                    "title": "remote",
                    "body": "",
                    "priority": 0,
                    "flagged": False,
                    "completed": False,
                }
            ]
        )

    def fake_run(command, **kwargs):
        calls.append(command)
        return Completed()

    monkeypatch.setattr(sync_reminders.subprocess, "run", fake_run)
    backend = sync_reminders.JxaRemindersBackend()
    reminders = backend.fetch("Orchpad")

    assert calls[0][:3] == ["osascript", "-l", "JavaScript"]
    assert calls[0][3] == "-e"
    assert json.loads(calls[0][-1]) == {"op": "fetch", "list": "Orchpad"}
    assert reminders[0].title == "remote"
    assert reminders[0].id == "x-apple-reminder://1"


def test_jxa_backend_passes_a_timeout_and_reports_a_hang(monkeypatch):
    """B4: a hung Reminders.app or an unanswered permission prompt used to
    block ``sync --apply`` forever — one osascript call with no deadline."""

    seen = {}

    def hung_run(command, **kwargs):
        seen.update(kwargs)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(sync_reminders.subprocess, "run", hung_run)
    backend = sync_reminders.JxaRemindersBackend()
    with pytest.raises(SyncError, match="timed out"):
        backend.fetch("Orchpad")
    assert seen["timeout"] > 0


# ---------------------------------------------------------------------------
# Backend type mapping and per-item resilience


class StrictBackend(FakeBackend):
    """Fake backend that only accepts values JXA can coerce losslessly."""

    def _validate(self, reminder):
        assert type(reminder.priority) is int
        assert reminder.priority in (0, 1, 5, 9)
        assert type(reminder.flagged) is bool
        assert type(reminder.completed) is bool
        assert reminder.due is None or isinstance(reminder.due, str)
        assert reminder.remind is None or isinstance(reminder.remind, str)
        assert reminder.completed_at is None or isinstance(
            reminder.completed_at, str
        )

    def create(self, list_name, reminder):
        self._validate(reminder)
        return super().create(list_name, reminder)

    def update(self, reminder):
        self._validate(reminder)
        return super().update(reminder)


def test_reminder_payload_types_match_apples_dictionary(pad):
    expected = {1: 0, 2: 5, 3: 1}
    for priority in (1, 2, 3):
        item = pad.add_task(
            f"p{priority}",
            ["Work"],
            priority=priority,
            due="2026-12-04",
            remind_at="2026-12-04T09:30:00+01:00",
        )
        reminder = sync_reminders.reminder_for_item(item, "Orchpad")
        assert reminder.priority == expected[priority]
        assert type(reminder.priority) is int
        assert type(reminder.flagged) is bool
        assert type(reminder.completed) is bool

    item = pad.add_task("done", ["Work"], priority=3, due="2026-12-05")
    item = pad.star(item.id)[0]
    done = pad.check(item.id)[0]
    reminder = sync_reminders.reminder_for_item(done, "Orchpad")
    assert reminder.priority == 1
    assert reminder.flagged is True
    assert reminder.completed is True
    payload = json.loads(json.dumps(reminder.to_dict()))
    assert payload["priority"] == 1
    assert type(payload["priority"]) is int
    assert payload["completed"] is True
    assert payload["completed_at"] == done.completed_at
    assert payload["due"] == "2026-12-05"


def test_strict_backend_accepts_completed_and_pending_payloads(pad):
    done = pad.add_task(
        "done", ["Work"], priority=2, due="2026-12-06", notes="n"
    )
    pad.check(done.id)
    pad.add_task("pending", ["Work"], priority=3, due="2026-12-07")
    backend = StrictBackend({"Orchpad": []})

    payload = sync(pad, backend, apply=True)
    assert payload["failures"] == []
    stored = backend.by_title("Orchpad")
    assert stored["done"].completed is True
    assert stored["done"].priority == 5
    assert stored["pending"].completed is False
    assert stored["pending"].priority == 1
    assert sync(pad, backend)["actions"] == []


class FailingBackend(FakeBackend):
    """Fake backend that fails on selected titles, like a bad JXA write."""

    def __init__(self, lists=None, failing_titles=()):
        super().__init__(lists)
        self.failing_titles = set(failing_titles)
        self.failed_calls = []

    def _maybe_fail(self, operation, reminder):
        if reminder.title in self.failing_titles:
            self.failed_calls.append((operation, reminder.title))
            raise SyncError(
                "Apple Reminders error: execution error: Error: "
                "Error: Can't convert types. (-1700)"
            )

    def create(self, list_name, reminder):
        self._maybe_fail("create", reminder)
        return super().create(list_name, reminder)

    def update(self, reminder):
        self._maybe_fail("update", reminder)
        return super().update(reminder)


def test_one_item_failure_is_reported_and_others_still_apply(pad):
    for title in ("bad task", "good one", "good two"):
        pad.add_task(title, ["Work"], due="2026-12-01")
    backend = FailingBackend(
        {"Orchpad": [Reminder("remote-1", "Orchpad", "remote task")]},
        failing_titles={"bad task"},
    )

    payload = sync(pad, backend, apply=True)
    assert len(payload["failures"]) == 1
    failure = payload["failures"][0]
    assert failure["action"] == "create-reminder"
    assert failure["title"] == "bad task"
    assert "Can't convert types" in failure["error"]

    # Both the other pushes and the pull still happened.
    assert backend.titles("Orchpad") == ["good one", "good two", "remote task"]
    assert sorted(item.description for item in pad.list()) == [
        "bad task",
        "good one",
        "good two",
        "remote task",
    ]
    items = {item.id: item.description for item in pad.list()}
    paired = sorted(items[pair["item_id"]] for pair in state_pairs(pad))
    assert paired == ["good one", "good two", "remote task"]

    # A re-run retries only the failed item, then converges.
    backend.failing_titles.clear()
    creates_before = backend.creates
    retry = sync(pad, backend, apply=True)
    assert retry["failures"] == []
    assert backend.creates == creates_before + 1
    assert backend.failed_calls == [("create", "bad task")]
    assert len(state_pairs(pad)) == 4
    assert sync(pad, backend)["actions"] == []


def test_failed_update_keeps_previous_state_and_retries(pad):
    item = pad.add_task("task", ["Work"])
    backend = FailingBackend({"Orchpad": []})
    sync(pad, backend, apply=True)
    before = state_pairs(pad)

    pad.edit_fields(item.id, notes="updated")
    backend.failing_titles.add("task")
    payload = sync(pad, backend, apply=True)
    assert [failure["action"] for failure in payload["failures"]] == [
        "update-reminder"
    ]
    assert state_pairs(pad) == before
    assert backend.by_title("Orchpad")["task"].body == ""

    backend.failing_titles.clear()
    retry = sync(pad, backend, apply=True)
    assert retry["failures"] == []
    assert backend.by_title("Orchpad")["task"].body == "updated"
    assert sync(pad, backend)["actions"] == []


def test_cli_exits_one_when_an_item_fails(tmp_path, monkeypatch, capsys):
    backend = FailingBackend({"Orchpad": []}, failing_titles={"bad task"})
    monkeypatch.setattr(sync_reminders.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(sync_reminders, "_make_backend", lambda: backend)
    pad_dir = tmp_path / "pad"
    local = Pad(pad_dir)
    local.add_task("bad task", ["Work"])
    local.add_task("good task", ["Work"])

    code = cli.main(
        [
            "sync",
            "reminders",
            "--map",
            "Work=Orchpad",
            "--pad-dir",
            str(pad_dir),
            "--apply",
        ]
    )
    assert code == 1
    out = capsys.readouterr().out
    assert "FAILED create-reminder" in out
    assert "Can't convert types" in out
    assert "1 of 2 actions applied; 1 failed" in out
    assert backend.titles("Orchpad") == ["good task"]
    assert len(state_pairs(local)) == 1


# B7 — sync state was read-modify-written with no lock, and --save wrote the
# map file before the backend ever validated it.


def test_save_does_not_persist_maps_when_the_backend_refuses_them(tmp_path):
    pad = Pad(tmp_path / "pad")
    pad.add_task("Task", ["Work"])
    backend = FakeBackend()  # knows no list named "Nowhere"
    maps_path = tmp_path / "maps.json"
    with pytest.raises(SyncError):
        run_sync(
            pad,
            ["Work=Nowhere"],
            save=True,
            backend=backend,
            state_path=tmp_path / "state.json",
            maps_path=maps_path,
        )
    assert not maps_path.exists()


def test_save_persists_maps_the_backend_accepted(tmp_path):
    pad = Pad(tmp_path / "pad")
    pad.add_task("Task", ["Work"])
    maps_path = tmp_path / "maps.json"
    sync(
        pad,
        FakeBackend({"Orchpad": []}),
        maps=("Work=Orchpad",),
        save=True,
        maps_path=maps_path,
    )
    assert json.loads(maps_path.read_text(encoding="utf-8"))["maps"] == {
        "Work": "Orchpad"
    }


def test_run_sync_holds_the_sync_lock_through_the_backend(tmp_path):
    """B7: two overlapping syncs used to interleave their state
    read-modify-write, losing one run's pairs so the next sync re-created
    duplicate reminders.  The whole plan+apply must sit under a lock."""

    import fcntl
    import os

    pad = Pad(tmp_path / "pad")
    pad.add_task("Task", ["Work"])
    probe = {}

    class ProbingBackend(FakeBackend):
        def fetch(self, list_name):
            fd = os.open(
                pad.path / SYNC_LOCK_FILENAME, os.O_RDWR | os.O_CREAT, 0o644
            )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                probe["held"] = True
            else:
                probe["held"] = False
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
            return super().fetch(list_name)

    sync(pad, ProbingBackend({"Orchpad": []}))
    assert probe and probe["held"] is True


# C5 — the named error paths had no tests; these pin them.


def test_saved_maps_are_the_default_for_the_next_run(tmp_path):
    """--save persists the maps AND the next map-less run reads them."""

    pad = Pad(tmp_path / "pad")
    pad.add_task("Task", ["Work"])
    maps_path = tmp_path / "maps.json"
    backend = FakeBackend({"Orchpad": []})
    sync(
        pad,
        backend,
        maps=("Work=Orchpad",),
        save=True,
        maps_path=maps_path,
    )
    second = run_sync(
        pad,
        None,  # no --map: must fall back to the saved file
        backend=backend,
        state_path=tmp_path / "state.json",
        maps_path=maps_path,
    )
    assert any(
        action["action"] == "create-reminder" for action in second["actions"]
    )


def test_malformed_maps_refuse_before_any_backend_call(tmp_path):
    """parse_mapping names the expected shape; run_sync calls no backend."""

    for bad in ("Work", "=Orchpad", "Work=", "   =   ", "Work=   "):
        with pytest.raises(SyncError, match="BOARD=LIST"):
            parse_mapping(bad)

    pad = Pad(tmp_path / "pad")
    pad.add_task("Task", ["Work"])
    backend = FakeBackend({"Orchpad": []})
    with pytest.raises(SyncError, match="BOARD=LIST"):
        run_sync(
            pad,
            ["NoEquals"],
            backend=backend,
            state_path=tmp_path / "state.json",
            maps_path=tmp_path / "maps.json",
        )
    assert backend.fetches == []
