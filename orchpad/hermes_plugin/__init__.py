"""Hermes plugin entry point: register the orchpad agent tools.

Hermes loads this directory from ``<profile home>/plugins/orchpad`` and
calls :func:`register`.  Install it with
``orchpad install-hermes-plugin --hermes-home DIR [--profile NAME]``.
"""

from __future__ import annotations

from typing import Any

# Hermes loads this directory as a package (``hermes_plugins.orchpad``), so the
# plugin's own modules are reachable only through the package parent.  A bare
# ``import tools`` fallback must never come back: in a Hermes process the name
# ``tools`` is Hermes' own top-level package, and an ImportError raised *inside*
# tools.py (e.g. the ``orchpad`` distribution missing from the runtime) would
# land there and resurface as a misleading
# ``module 'tools' has no attribute 'build_handlers'``.
from . import tools as _tools

TOOLSET = "orchpad"
EMOJI = "\U0001f5d2"


def register(ctx: Any) -> None:
    """Register the four orchpad tools with a Hermes plugin context."""

    handlers = _tools.build_handlers(_tools.OrchpadTools())
    for name, schema, description in _tools.TOOL_SPECS:
        ctx.register_tool(
            name=name,
            toolset=TOOLSET,
            schema=schema,
            handler=handlers[name],
            emoji=EMOJI,
            description=description,
        )
