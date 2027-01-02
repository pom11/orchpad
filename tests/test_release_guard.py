"""C1: the version ships as one value written in three places — a partial
bump advertises the wrong version from the plugin copy (the stale-copy
incident).  This guard fails on any two-of-three mismatch."""

from __future__ import annotations

import re
from pathlib import Path

import orchpad

ROOT = Path(orchpad.__file__).resolve().parent.parent


def test_version_triple_matches():
    # A regex, not tomllib: the package supports Python 3.10, which has none.
    pyproject_version = re.search(
        r'(?m)^version\s*=\s*"([^"]+)"\s*$',
        (ROOT / "pyproject.toml").read_text(encoding="utf-8"),
    ).group(1)
    plugin_version = re.search(
        r"(?m)^version:\s*(\S+)\s*$",
        (ROOT / "orchpad" / "hermes_plugin" / "plugin.yaml").read_text(
            encoding="utf-8"
        ),
    ).group(1)
    assert orchpad.__version__ == pyproject_version == plugin_version


def test_readme_status_line_never_restates_a_version():
    """F6: the status line said "0.3.x" while pyproject shipped 0.3.3.

    A version restated in prose goes stale on every release, so the
    Status paragraph must name no dotted number — the real version
    lives in pyproject and answers `orchpad --version`.
    """

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    status = re.search(r"(?ms)^Status:.*?(?:\n\n|$)", readme).group(0)
    assert not re.search(r"\b\d+\.\d+\.[0-9x]\b", status), status
