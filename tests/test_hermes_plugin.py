from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from orchpad import Pad
from orchpad.hermes_plugin import register
from orchpad.hermes_plugin import tools as plugin_tools
from orchpad.hermes_plugin.cli import main as hermes_main
from orchpad.hermes_plugin.install import (
    install_hermes_plugin,
    plugin_source,
    resolve_profile_home,
)


@pytest.fixture()
def hermes_home(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


@pytest.fixture()
def tools(tmp_path):
    return plugin_tools.OrchpadTools(tmp_path / "pad")


@pytest.fixture()
def handlers(tools):
    return plugin_tools.build_handlers(tools)


class StubRunner:
    def __init__(self, create=None, status=None, fail=False):
        self.calls = []
        self.create = create or {"id": "t_100", "status": "ready"}
        self.status = status
        self.fail = fail

    def __call__(self, argv, stdin=""):
        self.calls.append((list(argv), stdin))
        if self.fail:
            raise plugin_tools.KanbanError("kanban unavailable")
        if "create" in argv:
            return json.dumps(self.create)
        return json.dumps({"id": "t_100", "status": self.status})


def test_pad_path_follows_profile_home(hermes_home):
    assert plugin_tools.default_profile_home() == hermes_home
    assert plugin_tools.default_pad_path() == hermes_home / "orchpad"
    plugin_tools.OrchpadTools().add(description="from env")
    assert Pad(hermes_home / "orchpad").list()[0].description == "from env"


def test_default_profile_home_without_env(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert plugin_tools.default_profile_home() == tmp_path / ".hermes"


def _scratch_hermes_root(tmp_path, *profiles):
    """A Hermes root (``$HOME/.hermes``) with named profile homes, nothing pinned."""

    root = tmp_path / ".hermes"
    for name in profiles:
        (root / "profiles" / name).mkdir(parents=True)
    return root


def test_sticky_profile_never_shares_items_with_another(tmp_path, monkeypatch):
    """The defect: with no HERMES_HOME and a sticky active_profile, both
    orchestrators resolved to the shared root pad and saw each other's items."""

    root = _scratch_hermes_root(tmp_path, "alpha", "beta")
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    (root / "active_profile").write_text("beta\n", encoding="utf-8")

    assert plugin_tools.resolve_profile_home() == (root / "profiles" / "beta", "sticky")
    plugin_tools.OrchpadTools().add(description="beta note")
    # beta's item never reaches the shared pad or alpha's pad, and beta
    # never sees items that are already sitting there.
    (root / "orchpad").mkdir()
    Pad(root / "orchpad").add_note("alpha note")
    Pad(root / "profiles" / "alpha" / "orchpad").add_note("private to alpha")
    listed = json.loads(
        plugin_tools.build_handlers(plugin_tools.OrchpadTools())["orchpad_list"]({})
    )
    descriptions = [item["description"] for item in listed["items"]]
    assert descriptions == ["beta note"]


def test_env_pin_beats_sticky(tmp_path, monkeypatch):
    root = _scratch_hermes_root(tmp_path, "alpha", "beta")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(root / "profiles" / "alpha"))
    (root / "active_profile").write_text("beta", encoding="utf-8")
    assert plugin_tools.default_profile_home() == root / "profiles" / "alpha"


def test_default_profile_still_uses_root_pad(tmp_path, monkeypatch):
    root = _scratch_hermes_root(tmp_path, "alpha")
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    (root / "active_profile").write_text("default", encoding="utf-8")
    assert plugin_tools.default_pad_path() == root / "orchpad"
    plugin_tools.OrchpadTools().add(description="default profile item")
    assert Pad(root / "orchpad").list()[0].description == "default profile item"


def test_unresolvable_named_profile_refuses(tmp_path, monkeypatch):
    root = tmp_path / ".hermes"
    root.mkdir()
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    (root / "active_profile").write_text("ghost", encoding="utf-8")
    with pytest.raises(plugin_tools.PadHomeError) as excinfo:
        plugin_tools.default_pad_path()
    assert "ghost" in str(excinfo.value)
    assert "shared" in str(excinfo.value)
    # The refusal surfaces as a tool error, never as writes to the root pad.
    result = json.loads(
        plugin_tools.build_handlers(plugin_tools.OrchpadTools())["orchpad_add"](
            {"description": "stranded"}
        )
    )
    assert result["ok"] is False
    assert not (root / "orchpad").exists()


def test_hermes_scope_override_wins(monkeypatch, tmp_path):
    import sys
    import types

    module = types.ModuleType("hermes_constants")
    module.get_hermes_home_override = lambda: str(tmp_path / "scoped")
    monkeypatch.setitem(sys.modules, "hermes_constants", module)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "other"))
    home, source = plugin_tools.resolve_profile_home()
    assert home == tmp_path / "scoped"
    assert source == "hermes"


def test_hermes_override_ignored_for_explicit_env(monkeypatch, tmp_path):
    import sys
    import types

    module = types.ModuleType("hermes_constants")
    module.get_hermes_home_override = lambda: str(tmp_path / "scoped")
    monkeypatch.setitem(sys.modules, "hermes_constants", module)
    home, source = plugin_tools.resolve_profile_home(
        {"HERMES_HOME": str(tmp_path / "pinned")}
    )
    assert home == tmp_path / "pinned"
    assert source == "env"


def test_pad_path_resolves_late(tmp_path, monkeypatch):
    """A tools object built before the profile is pinned follows the pin."""

    root = _scratch_hermes_root(tmp_path, "alpha")
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    tools = plugin_tools.OrchpadTools()
    monkeypatch.setenv("HERMES_HOME", str(root / "profiles" / "alpha"))
    assert tools.pad_path == root / "profiles" / "alpha" / "orchpad"


def test_audit_shared_root_is_read_only(tmp_path, capsys):
    root = _scratch_hermes_root(tmp_path, "alpha")
    shared = Pad(root / "orchpad")
    shared.add_task("stranded follow-up", boards=["ops"])
    shared.add_note("note mirrored in alpha")
    Pad(root / "profiles" / "alpha" / "orchpad").add_note(
        "note mirrored in alpha"
    )
    before = {
        path.name: path.read_bytes()
        for path in (root / "orchpad").glob("*.json")
    }

    rc = hermes_main(
        [
            "audit-shared",
            "--hermes-home",
            str(root),
            "--profile",
            "alpha",
            "--json",
        ]
    )
    assert rc == 0
    result = json.loads(capsys.readouterr().out)
    assert [entry["summary"] for entry in result["foreign"]] == [
        "stranded follow-up"
    ]
    assert [entry["summary"] for entry in result["default_profile"]] == [
        "note mirrored in alpha"
    ]
    assert result["plan"][0].startswith("dry run")
    assert "would move item" in result["plan"][1]
    assert result["moved"] == 0
    # Nothing on disk changed.
    after = {
        path.name: path.read_bytes()
        for path in (root / "orchpad").glob("*.json")
    }
    assert after == before


def test_audit_shared_root_requires_named_profile(tmp_path, capsys):
    rc = hermes_main(
        ["audit-shared", "--hermes-home", str(tmp_path), "--json"]
    )
    assert rc == 2
    assert "--profile" in capsys.readouterr().err


def test_add_task_and_note(handlers):
    result = json.loads(
        handlers["orchpad_add"](
            {"kind": "task", "description": "follow up", "boards": ["ops"], "priority": 3}
        )
    )
    assert result["ok"] is True
    assert result["item"]["kind"] == "task"
    assert result["item"]["priority"] == 3
    assert result["item"]["boards"] == ["ops"]

    note = json.loads(
        handlers["orchpad_add"]({"kind": "note", "description": "an idea"})
    )
    assert note["ok"] is True
    assert note["item"]["kind"] == "note"
    assert note["item"]["status"] is None


def test_add_rejects_bad_input(handlers):
    assert json.loads(handlers["orchpad_add"]({}))["ok"] is False
    assert (
        json.loads(
            handlers["orchpad_add"](
                {"kind": "note", "description": "x", "priority": 2}
            )
        )["ok"]
        is False
    )
    assert (
        json.loads(handlers["orchpad_add"]({"kind": "bug", "description": "x"}))["ok"]
        is False
    )


def test_update_actions(tools):
    task = tools.add(description="work")["id"]
    assert tools.update(task, "begin")["status"] == "in_progress"
    assert tools.update(task, "star")["starred"] is True
    assert tools.update(task, "priority", 3)["priority"] == 3
    assert tools.update(task, "edit", "better text")["description"] == "better text"
    assert tools.update(task, "move", ["home", "work"])["boards"] == ["home", "work"]
    assert tools.update(task, "check")["status"] == "done"
    assert tools.update(task, "check")["status"] == "pending"
    deleted = tools.update(task, "delete")
    assert deleted["archived_at"] is not None
    assert tools.list()["items"] == []
    restored = tools.update(task, "restore")
    assert restored["archived_at"] is None
    assert [item["id"] for item in tools.list()["items"]] == [task]


def test_update_errors_are_json(handlers):
    for args in (
        {"id": 999, "action": "star"},
        {"id": 1, "action": "explode"},
        {"id": 1, "action": "priority", "value": "high"},
    ):
        payload = json.loads(handlers["orchpad_update"](args))
        assert payload["ok"] is False
        assert payload["error"]


def test_unknown_item_id_answers_in_full_words(handlers):
    """A missing id must not reach a worker as the bare number "999"."""

    payload = json.loads(handlers["orchpad_update"]({"id": 999, "action": "check"}))
    assert payload["ok"] is False
    error = payload["error"]
    assert error != "999"
    assert "no item with id 999" in error
    assert "orchpad_list" in error
    assert "restore" in error


def test_promote_of_unknown_id_answers_in_full_words(handlers):
    payload = json.loads(handlers["orchpad_promote"]({"id": 4242, "board": "work"}))
    assert payload["ok"] is False
    error = payload["error"]
    assert error != "4242"
    assert "no item with id 4242" in error


def test_corrupt_pad_reports_in_words_and_stays_untouched(tmp_path):
    """A damaged pad file is an honest tool error, not a traceback,
    and reading it must not alter it."""

    tools = plugin_tools.OrchpadTools(tmp_path / "pad")
    tools.add(description="fine until damaged")
    damaged = tmp_path / "pad" / "storage.json"
    damaged.write_text("{ broken", encoding="utf-8")
    before = damaged.read_bytes()
    handlers = plugin_tools.build_handlers(tools)

    payload = json.loads(handlers["orchpad_list"]({}))
    assert payload["ok"] is False
    assert "corrupt JSON" in payload["error"]
    assert damaged.read_bytes() == before


def test_list_filters_stats_and_archive(tools):
    first = tools.add(description="pending task", boards=["work"])["id"]
    second = tools.add(description="done task", boards=["work"])["id"]
    tools.add(description="note", kind="note", boards=["ideas"])
    tools.update(second, "check")
    tools.update(first, "star")

    work = tools.list(filters=["task"], board="work")
    assert {item["id"] for item in work["items"]} == {first, second}
    assert work["stats"] == {
        "done": 1,
        "in_progress": 0,
        "pending": 1,
        "notes": 1,
        "percent_done": 50,
    }

    starred = tools.list(filters=["starred"])
    assert [item["id"] for item in starred["items"]] == [first]

    tools.update(first, "delete")
    assert {item["id"] for item in tools.list(filters=["task"])["items"]} == {second}
    archived = tools.list(filters=["task"], include_archived=True)
    assert {item["id"] for item in archived["items"]} == {first, second}
    assert archived["stats"]["pending"] == 0


def test_promote_creates_card_links_and_marks_in_progress(tools):
    item = tools.add(
        description="draft the release notes\nsecond line", boards=["work"], priority=2
    )
    runner = StubRunner(create={"id": "t_42", "status": "ready"})
    tools._runner = runner

    result = tools.promote(item["id"], "work", assignee="coder", title="Release notes")

    assert result["kanban"] == "work/t_42"
    assert result["item"]["links"] == {"kanban": "work/t_42"}
    assert result["item"]["status"] == "in_progress"
    argv, stdin = runner.calls[0]
    assert argv == [
        "hermes",
        "kanban",
        "--board",
        "work",
        "create",
        "Release notes",
        "--body-file",
        "-",
        "--json",
        "--idempotency-key",
        plugin_tools.promote_idempotency_key(tools.pad_path, item["id"]),
        "--assignee",
        "coder",
    ]
    assert "draft the release notes" in stdin
    assert "#" in stdin and "orchpad" in stdin.lower()


def test_promote_twice_returns_the_existing_card_without_a_second_one(tools):
    """A linked item is never promoted into a second card.

    The defect: promote created a card first and linked it afterwards with
    no already-linked guard, so any second promote of the same item made a
    second card and silently overwrote the first card's link.
    """

    item = tools.add(description="wire the gate")
    runner = StubRunner(create={"id": "t_500", "status": "ready"})
    tools._runner = runner

    first = tools.promote(item["id"], "work")
    assert first["kanban"] == "work/t_500"
    assert first["item"]["links"] == {"kanban": "work/t_500"}

    second = tools.promote(item["id"], "work")
    assert second["kanban"] == "work/t_500"
    assert second["already_linked"] is True

    # Even a different board never replaces an existing link.
    third = tools.promote(item["id"], "other")
    assert third["kanban"] == "work/t_500"
    assert third["item"]["links"] == {"kanban": "work/t_500"}

    # Only the first promote ever reached kanban.
    assert [argv for argv, _ in runner.calls if "create" in argv] == [
        runner.calls[0][0]
    ]


def test_promote_idempotency_key_is_scoped_to_pad_and_item(tmp_path):
    key_a7 = plugin_tools.promote_idempotency_key(tmp_path / "pad-a", 7)
    assert plugin_tools.promote_idempotency_key(tmp_path / "pad-a", 7) == key_a7
    assert isinstance(key_a7, str) and "7" in key_a7
    # A different item on the same pad, or the same item id on a different
    # pad, must not dedupe onto this card.
    assert plugin_tools.promote_idempotency_key(tmp_path / "pad-a", 8) != key_a7
    assert plugin_tools.promote_idempotency_key(tmp_path / "pad-b", 7) != key_a7
    # A string path resolves to the same key as the Path.
    assert plugin_tools.promote_idempotency_key(str(tmp_path / "pad-a"), 7) == key_a7


def test_promote_sends_the_idempotency_key_on_create(tools):
    item = tools.add(description="real work")
    runner = StubRunner()
    tools._runner = runner
    tools.promote(item["id"], "work")
    argv = runner.calls[0][0]
    at = argv.index("--idempotency-key")
    assert argv[at + 1] == plugin_tools.promote_idempotency_key(
        tools.pad_path, item["id"]
    )


def test_promote_link_back_failure_keeps_the_card_id(tmp_path):
    """A failed link-back surfaces the card id, and a retry re-links it.

    The defect: any failure between create and link lost the card id from
    the message — an orphan card whose only record was gone, with a retry
    making a second one.
    """

    pad_path = tmp_path / "pad"
    tools = plugin_tools.OrchpadTools(pad_path)
    item = tools.add(description="promote me")
    good_document = (pad_path / "storage.json").read_bytes()

    class CreateThenCorrupt:
        """Deterministic create; the first create also corrupts the pad."""

        def __init__(self):
            self.corrupt = True
            self.calls = []

        def __call__(self, argv, stdin=""):
            self.calls.append((list(argv), stdin))
            if "create" in argv and self.corrupt:
                self.corrupt = False
                (pad_path / "storage.json").write_text("{ broken", encoding="utf-8")
            return json.dumps({"id": "t_900", "status": "ready"})

    runner = CreateThenCorrupt()
    tools._runner = runner
    handlers = plugin_tools.build_handlers(tools)

    payload = json.loads(
        handlers["orchpad_promote"]({"id": item["id"], "board": "work"})
    )
    assert payload["ok"] is False
    # The card id is NOT lost: it rides back on the error payload.
    assert payload["kanban"] == "work/t_900"
    assert "could not be linked" in payload["error"]
    assert "retry" in payload["error"].lower()

    # Operator repairs the document and retries: the retry carries the
    # SAME idempotency key, so hermes finds the existing card again and
    # the link finally lands.
    (pad_path / "storage.json").write_bytes(good_document)
    retry = json.loads(
        handlers["orchpad_promote"]({"id": item["id"], "board": "work"})
    )
    assert retry["ok"] is True
    assert retry["kanban"] == "work/t_900"
    assert retry["item"]["links"] == {"kanban": "work/t_900"}

    keys = [
        argv[argv.index("--idempotency-key") + 1]
        for argv, _ in runner.calls
        if "create" in argv
    ]
    assert len(keys) == 2 and keys[0] == keys[1]


def test_promote_defaults_title_to_first_line(tools):
    item = tools.add(description="first line\nsecond line")
    runner = StubRunner()
    tools._runner = runner
    tools.promote(item["id"], "default")
    assert runner.calls[0][0][5] == "first line"


def test_promote_rejects_notes_and_failed_calls(tools):
    note = tools.add(description="just a note", kind="note")
    with pytest.raises(ValueError):
        tools.promote(note["id"], "work")

    task = tools.add(description="real work")
    runner = StubRunner(fail=True)
    tools._runner = runner
    with pytest.raises(plugin_tools.KanbanError):
        tools.promote(task["id"], "work")
    stored = next(
        item for item in Pad(tools.pad_path).list() if item.id == task["id"]
    )
    assert stored.links == {}
    assert stored.status == "pending"


def test_promote_bad_json_is_an_error(tools):
    item = tools.add(description="real work")
    tools._runner = lambda argv, stdin: "not json"
    with pytest.raises(plugin_tools.KanbanError):
        tools.promote(item["id"], "work")


def test_list_auto_checks_finished_kanban_cards(tools):
    runner = StubRunner(status="done")
    tools._runner = runner
    item = tools.add(description="linked work")
    tools.promote(item["id"], "work")
    # promote itself does not read the card back
    calls_after_promote = len(runner.calls)

    result = tools.list()
    assert result["items"][0]["status"] == "done"
    assert len(runner.calls) == calls_after_promote + 1
    show_argv, show_stdin = runner.calls[-1]
    assert show_argv == [
        "hermes",
        "kanban",
        "--board",
        "work",
        "show",
        "t_100",
        "--json",
    ]
    assert show_stdin == ""

    # Cached for five minutes: no second read.
    tools.list()
    assert len(runner.calls) == calls_after_promote + 1


def test_list_cache_expires_and_failures_leave_items_alone(tmp_path):
    clock = [0.0]
    tools = plugin_tools.OrchpadTools(tmp_path / "pad", clock=lambda: clock[0])
    runner = StubRunner(status="ready")
    tools._runner = runner
    item = tools.add(description="linked work")
    tools.promote(item["id"], "work")

    assert tools.list()["items"][0]["status"] == "in_progress"
    reads = len(runner.calls)
    clock[0] = plugin_tools.CACHE_TTL_SECONDS + 1
    tools.list()
    assert len(runner.calls) == reads + 1

    failing = plugin_tools.OrchpadTools(
        tmp_path / "other", runner=StubRunner(fail=True)
    )
    failed_item = failing.add(description="cannot read")
    failing.pad.link(failed_item["id"], "kanban", "work/t_9")
    assert failing.list()["items"][0]["status"] == "pending"

    missing = plugin_tools.OrchpadTools(
        tmp_path / "third", runner=lambda argv, stdin: "garbage"
    )
    missing_item = missing.add(description="unreadable")
    missing.pad.link(missing_item["id"], "kanban", "work/t_10")
    assert missing.list()["items"][0]["status"] == "pending"


def test_add_and_update_reminder_fields(tools, handlers):
    parent = tools.add(description="parent")
    added = json.loads(
        handlers["orchpad_add"](
            {
                "description": "reminder",
                "due": "2099-12-01",
                "remind_at": "2099-11-30T09:00:00+01:00",
                "repeat": "weekly",
                "notes": "body",
                "url": "https://example.invalid/x",
                "tags": ["#work", "home"],
                "parent": parent["id"],
            }
        )
    )
    assert added["ok"] is True
    item = added["item"]
    assert item["due"] == "2099-12-01"
    assert item["remind_at"] == "2099-11-30T09:00:00+01:00"
    assert item["repeat"] == "weekly"
    assert item["notes"] == "body"
    assert item["url"] == "https://example.invalid/x"
    assert item["tags"] == ["work", "home"]
    assert item["parent"] == parent["id"]

    updated = json.loads(
        handlers["orchpad_update"](
            {
                "id": item["id"],
                "action": "due",
                "value": "2099-12-02",
                "tags": ["later"],
                "notes": "changed",
            }
        )
    )
    assert updated["ok"] is True
    assert updated["item"]["due"] == "2099-12-02"
    assert updated["item"]["tags"] == ["later"]
    assert updated["item"]["notes"] == "changed"


def test_update_parent_force_and_clear(tools):
    parent = tools.add(description="parent")
    child = tools.add(description="child", parent=parent["id"])
    with pytest.raises(ValueError):
        tools.update(parent["id"], "check")
    assert tools.update(parent["id"], "check", force=True)["status"] == "done"
    assert tools.update(child["id"], "parent", None)["parent"] is None


def test_list_new_filters(tools):
    from datetime import date, timedelta

    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    tools.add(description="today", due=today, tags=["now"])
    tools.add(description="tomorrow", due=tomorrow)
    tools.add(description="unscheduled")

    assert [
        item["description"]
        for item in tools.list(filters=["today"])["items"]
    ] == ["today"]
    assert [
        item["description"]
        for item in tools.list(filters=["upcoming"])["items"]
    ] == ["tomorrow"]
    assert {
        item["description"]
        for item in tools.list(filters=["#now"])["items"]
    } == {"today"}
    assert {
        item["description"]
        for item in tools.list(filters=["scheduled"])["items"]
    } == {"today", "tomorrow"}


def test_plugin_manifest_shape():
    manifest = (plugin_source() / "plugin.yaml").read_text()
    assert "name: orchpad" in manifest
    for name in ("orchpad_add", "orchpad_update", "orchpad_list", "orchpad_promote"):
        assert f"- {name}" in manifest


def test_register_exposes_four_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))

    class Context:
        def __init__(self):
            self.tools = {}

        def register_tool(self, **kwargs):
            self.tools[kwargs["name"]] = kwargs

    ctx = Context()
    register(ctx)
    assert set(ctx.tools) == {
        "orchpad_add",
        "orchpad_update",
        "orchpad_list",
        "orchpad_promote",
    }
    for tool in ctx.tools.values():
        assert tool["toolset"] == "orchpad"
        assert "kanban" in tool["description"].lower()
        assert callable(tool["handler"])

    added = json.loads(
        ctx.tools["orchpad_add"]["handler"]({"description": "via registered tool"})
    )
    assert added["ok"] is True
    assert Pad(tmp_path / "hermes" / "orchpad").list()[0].description == (
        "via registered tool"
    )


def test_resolve_profile_home(tmp_path):
    root = tmp_path / "hermes"
    assert resolve_profile_home(root) == root
    assert resolve_profile_home(root, "default") == root
    assert resolve_profile_home(root, "coder") == root / "profiles" / "coder"


def test_install_plugin_default_and_idempotent(tmp_path):
    root = tmp_path / "hermes"
    first = install_hermes_plugin(root)
    target = root / "plugins" / "orchpad"
    assert Path(first["path"]) == target
    assert first["profile"] == "default"
    for name in ("plugin.yaml", "__init__.py", "tools.py"):
        assert (target / name).read_bytes() == (plugin_source() / name).read_bytes()

    second = install_hermes_plugin(root)
    assert second["written"] == []
    for name in ("plugin.yaml", "__init__.py", "tools.py"):
        assert (target / name).read_bytes() == (plugin_source() / name).read_bytes()

    (target / "tools.py").write_text("stale")
    third = install_hermes_plugin(root)
    assert third["written"] == ["tools.py"]
    assert (target / "tools.py").read_bytes() == (plugin_source() / "tools.py").read_bytes()


def test_install_plugin_named_profile(tmp_path):
    root = tmp_path / "hermes"
    result = install_hermes_plugin(root, "coder")
    assert Path(result["path"]) == root / "profiles" / "coder" / "plugins" / "orchpad"
    assert (Path(result["path"]) / "plugin.yaml").is_file()


def test_cli_install_json(tmp_path, capsys):
    root = tmp_path / "hermes"
    assert hermes_main(["--hermes-home", str(root), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["path"] == str(root / "plugins" / "orchpad")
    assert set(payload["written"]) == {"plugin.yaml", "__init__.py", "tools.py"}


def test_cli_install_plain_and_profile(tmp_path, capsys):
    root = tmp_path / "hermes"
    assert (
        hermes_main(
            [
                "--hermes-home",
                str(root),
                "--profile",
                "coder",
            ]
        )
        == 0
    )
    assert "coder" in capsys.readouterr().out
    assert (root / "profiles" / "coder" / "plugins" / "orchpad").is_dir()


# --- regression: the plugin must only ever bind its OWN tools module -----------
#
# In a Hermes process a bare ``import tools`` binds Hermes' top-level ``tools``
# package (the hermes-agent install root is first on sys.path). The old
# ``except ImportError: import tools`` fallback therefore converted any
# ImportError raised inside tools.py — e.g. the orchpad distribution missing
# from the runtime — into
# ``AttributeError: module 'tools' has no attribute 'build_handlers'``,
# indistinguishable from a broken plugin (52 hits in the operator's
# errors.log on 2026-11-25..12-11).


def _load_flat_plugin(tmp_path, module_name="hermes_plugins.orchpad"):
    """Import the plugin exactly as Hermes' directory loader does.

    Mirrors ``PluginManager._load_directory_module``: a flat copy of the
    plugin files, a synthetic package parent via ``spec_from_file_location``
    with ``submodule_search_locations``, registered in ``sys.modules`` before
    ``exec_module``.
    """
    import importlib.util
    import sys
    import types

    plugin_dir = tmp_path / "plugins" / "orchpad"
    plugin_dir.mkdir(parents=True)
    for name in ("__init__.py", "tools.py", "plugin.yaml"):
        (plugin_dir / name).write_bytes((plugin_source() / name).read_bytes())

    parent_name, _, leaf = module_name.rpartition(".")
    if parent_name and parent_name not in sys.modules:
        parent = types.ModuleType(parent_name)
        parent.__path__ = []
        sys.modules[parent_name] = parent

    init_file = plugin_dir / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        module_name, init_file, submodule_search_locations=[str(plugin_dir)]
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    module.__package__ = module_name
    module.__path__ = [str(plugin_dir)]
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        for name in list(sys.modules):
            if name == module_name or name.startswith(module_name + "."):
                del sys.modules[name]
        raise
    return module


def test_loader_style_import_binds_plugin_own_tools(tmp_path):
    import sys

    module = _load_flat_plugin(tmp_path)
    try:
        bound = module._tools
        assert bound.__name__ == "hermes_plugins.orchpad.tools"
        assert callable(bound.build_handlers)
        assert bound is not sys.modules.get("tools")
    finally:
        for name in list(sys.modules):
            if name.startswith("hermes_plugins.orchpad"):
                del sys.modules[name]


def test_missing_orchpad_raises_honest_importerror(tmp_path, monkeypatch):
    """With the orchpad distribution absent, the load must fail *naming orchpad*.

    Before the fix the fallback swallowed this and register() later blamed
    Hermes' own ``tools`` package for lacking ``build_handlers``.
    """
    import sys

    class _BlockOrchpad:
        def find_module(self, name, path=None):
            return None

        def find_spec(self, name, path=None, target=None):
            if name == "orchpad" or name.startswith("orchpad."):
                raise ModuleNotFoundError(f"No module named {name!r}")
            return None

    blocker = _BlockOrchpad()
    sys.meta_path.insert(0, blocker)
    saved = {
        name: module
        for name, module in sys.modules.items()
        if name == "orchpad" or name.startswith("orchpad.")
    }
    for name in saved:
        del sys.modules[name]
    try:
        with pytest.raises(ModuleNotFoundError, match="orchpad"):
            _load_flat_plugin(tmp_path, "hermes_plugins.orchpad_missing_probe")
    finally:
        sys.meta_path.remove(blocker)
        sys.modules.update(saved)
        for name in list(sys.modules):
            if name.startswith("hermes_plugins.orchpad_missing_probe"):
                del sys.modules[name]


def test_no_bare_tools_import_in_plugin_package():
    """Audit gate: no bare ``import tools`` anywhere in the shipped plugin files."""
    import re

    bare = re.compile(r"^\s*import\s+tools\b|^\s*from\s+tools(\.|\s+import)", re.M)
    for name in ("plugin.yaml", "__init__.py", "tools.py"):
        source = (plugin_source() / name).read_text()
        assert not bare.search(source), f"bare 'import tools' found in {name}"


# -- update verb surface (t_21551fab) ---------------------------------------------
#
# Two regressions pinned here. (1) The plugin registered each tool's BARE
# JSON Schema, but Hermes reads the served argument list from
# ``schema["parameters"]`` only — every orchpad tool therefore went out to
# the model with NO parameters at all, so the caller could never learn the
# verbs and every verb attempt surfaced as a rejection. (2) The
# unknown-verb refusal named nothing: it did not list the allowed verbs,
# so a caller could not self-correct.


def _registered(hermes_home):
    class Context:
        def __init__(self):
            self.tools = {}

        def register_tool(self, **kwargs):
            self.tools[kwargs["name"]] = kwargs

    ctx = Context()
    register(ctx)
    return ctx.tools


def test_registered_schemas_declare_parameters(hermes_home):
    for name, entry in _registered(hermes_home).items():
        schema = entry["schema"]
        assert schema.get("description"), name
        params = schema.get("parameters")
        assert isinstance(params, dict), f"{name} served with no parameters"
        assert params.get("type") == "object", name
        assert isinstance(params.get("properties"), dict), name
        assert params["properties"], f"{name} served with an empty parameter list"


def test_update_served_enum_is_the_dispatched_verb_set(hermes_home):
    params = _registered(hermes_home)["orchpad_update"]["schema"]["parameters"]
    assert params["properties"]["action"]["enum"] == list(plugin_tools.ACTION_VERBS)


def _seed(handlers, description="subject"):
    out = json.loads(handlers["orchpad_add"]({"description": description}))
    assert out["ok"] is True
    return out["item"]["id"]


def _update(handlers, item_id, action, value=None, **extra):
    return json.loads(
        handlers["orchpad_update"](
            {"id": item_id, "action": action, "value": value, **extra}
        )
    )


@pytest.mark.parametrize(
    "action,value",
    [
        ("check", None),
        ("begin", None),
        ("star", None),
        ("priority", 2),
        ("edit", "edited text"),
        ("move", ["work"]),
        ("due", "tomorrow"),
        ("remind", "+1h"),
        ("repeat", "daily"),
        ("notes", "a note body"),
        ("url", "https://example.com"),
        ("tags", ["alpha"]),
    ],
)
def test_each_update_verb_succeeds(handlers, action, value):
    item_id = _seed(handlers)
    out = _update(handlers, item_id, action, value)
    assert out["ok"] is True, out
    assert out["item"]["id"] == item_id


def test_delete_then_restore_round_trip(handlers):
    item_id = _seed(handlers)
    assert _update(handlers, item_id, "delete")["ok"] is True
    out = _update(handlers, item_id, "restore")
    assert out["ok"] is True, out
    assert out["item"]["id"] == item_id


def test_parent_verb_links_subtask(handlers):
    child = _seed(handlers, "subtask")
    parent = _seed(handlers, "parent task")
    out = _update(handlers, child, "parent", parent)
    assert out["ok"] is True, out
    assert out["item"]["parent"] == parent


def test_unknown_verb_refuses_with_the_allowed_list(handlers):
    item_id = _seed(handlers)
    for verb in ("done", "complete", "set_status"):
        out = _update(handlers, item_id, verb)
        assert out["ok"] is False, f"{verb} must not be accepted"
        error = out["error"]
        assert repr(verb) in error or f"'{verb}'" in error
        assert "allowed actions:" in error
        for allowed in plugin_tools.ACTION_VERBS:
            assert allowed in error, f"{allowed} missing from the refusal"


def test_update_refuses_the_same_field_given_twice(tools, handlers):
    """Action + top-level field for one field: no silent last-write-wins.

    The defect: ``orchpad_update(id, action="due", value=..., due=...)``
    wrote the field twice in two transactions and the LAST one won with
    no signal — a value the caller led with vanished.
    """

    task = tools.add(description="write once", due="2026-12-01")["id"]

    payload = json.loads(
        handlers["orchpad_update"](
            {
                "id": task,
                "action": "due",
                "value": "2026-12-05",
                "due": "2026-12-20",
            }
        )
    )
    assert payload["ok"] is False
    assert "due" in payload["error"] and "twice" in payload["error"]

    # The remind action writes remind_at — the clash names the real field.
    payload = json.loads(
        handlers["orchpad_update"](
            {
                "id": task,
                "action": "remind",
                "value": "today 09:00",
                "remind_at": "2026-12-31T07:00:00+00:00",
            }
        )
    )
    assert payload["ok"] is False
    assert "remind_at" in payload["error"]

    # Nothing was written: the due from add() still stands.
    assert tools.list()["items"][0]["due"] == "2026-12-01"

    # A non-clashing field still rides along with an action.
    payload = json.loads(
        handlers["orchpad_update"](
            {"id": task, "action": "begin", "notes": "moving"}
        )
    )
    assert payload["ok"] is True
    assert payload["item"]["status"] == "in_progress"
    assert payload["item"]["notes"] == "moving"


def test_list_shows_the_linked_card_state(tmp_path):
    """The card state sits next to the link it was fetched for (A3-7).

    The defect: ``orchpad_list`` auto-checked against the kanban card and
    then THREW the state away — the payload carried the link, never the
    card status, so a worker could not see the state beside the link.
    """

    runner = StubRunner(create={"id": "t_9", "status": "ready"}, status="ready")
    tools = plugin_tools.OrchpadTools(tmp_path / "pad", runner=runner)
    plain = tools.add(description="no card")["id"]
    task = tools.add(description="promoted work")["id"]
    tools.promote(task, "work")

    items = {item["id"]: item for item in tools.list()["items"]}
    assert items[task]["links"]["kanban"] == "work/t_9"
    assert items[task]["kanban_status"] == "ready"
    assert "kanban_status" not in items[plain]

    # A failed read is None — no state, not a false "no card".
    tools._status_cache.clear()
    runner.fail = True
    items = {item["id"]: item for item in tools.list()["items"]}
    assert items[task]["kanban_status"] is None

    # An archived card is shown next to the link (and auto-checks).
    runner.fail = False
    runner.status = "archived"
    tools._status_cache.clear()
    items = {item["id"]: item for item in tools.list()["items"]}
    assert items[task]["kanban_status"] == "archived"


def _docstrings(package_dir):
    import ast

    for path in sorted(package_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                doc = ast.get_docstring(node)
                if doc:
                    yield path.name, doc


def test_plugin_docs_only_name_real_commands():
    """F1: docs may not advertise a command that does not exist.

    The defect: this package's own docstring told readers to install
    with ``orchpad install-hermes-plugin`` — a verb the main CLI never
    had (typing it is an unrecognized-arguments error). The main CLI
    takes only flags, so any hyphenated ``orchpad <verb>`` is a phantom;
    the only hyphenated name allowed is a real console script.
    """

    from pathlib import Path

    import orchpad

    root = Path(orchpad.__file__).resolve().parent.parent
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    section = text.split("[project.scripts]", 1)[1].split("[", 1)[0]
    scripts = set(re.findall(r'(?m)^([a-z][a-z0-9-]*)\s*=', section))
    assert "orchpad-hermes" in scripts

    for name, doc in _docstrings(Path(plugin_tools.__file__).parent):
        for verb in re.findall(r"orchpad ([a-z]+(?:-[a-z0-9-]+)+)", doc):
            raise AssertionError(f"{name} advertises phantom verb: orchpad {verb}")
        for suffix in re.findall(r"orchpad-([a-z][a-z0-9-]*)", doc):
            assert f"orchpad-{suffix}" in scripts, (
                f"{name} names a non-installed command: orchpad-{suffix}"
            )


def test_handler_with_missing_required_arg_answers_in_words(handlers):
    """C5: a call missing `id`/`action` is an honest error payload.

    The schema is advisory — a handler called with an absent required
    key must answer with ok=False prose, not raise KeyError through the
    tool wrapper.
    """

    for args in ({}, {"id": 1}, {"action": "check"}):
        payload = json.loads(handlers["orchpad_update"](args))
        assert payload["ok"] is False
        assert isinstance(payload["error"], str) and payload["error"]
    for args in ({}, {"kind": "task"}):
        payload = json.loads(handlers["orchpad_add"](args))
        assert payload["ok"] is False
        assert isinstance(payload["error"], str) and payload["error"]
