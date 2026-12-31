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
