"""Read-only audit of the shared default-profile pad.

Before per-profile resolution was enforced, a named profile's tools could
write into the default profile's pad at ``<root>/orchpad`` — one pad holding
notes of two orchestrators.  This module lists the items sitting in that
shared pad, flags the ones not present in a named profile's own pad as
candidates to move there, and prints a dry-run move plan.

It never writes, moves or deletes anything.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from orchpad import Pad

from .install import resolve_profile_home


def _key(item: Any) -> tuple[str, str]:
    return (item.kind, " ".join(item.description.split()))


def _summary(item: Any) -> dict[str, Any]:
    first = next(
        (line.strip() for line in item.description.splitlines() if line.strip()),
        "",
    )
    return {
        "id": item.id,
        "kind": item.kind,
        "status": item.status,
        "summary": first[:80],
        "boards": list(item.boards),
        "kanban": item.links.get("kanban"),
    }


def audit_shared_root(
    hermes_home: str | Path, profile: str
) -> dict[str, Any]:
    """Audit ``<root>/orchpad`` against ``<root>/profiles/<profile>/orchpad``.

    Returns the shared-pad items split into ``foreign`` (absent from the
    profile's own pad — the dry-run move candidates) and
    ``default_profile`` (already mirrored in the profile's pad, so they may
    genuinely belong to the default profile).  ``plan`` holds the lines a
    real move would perform, printed for review but never executed.
    """

    if not profile or profile == "default":
        raise ValueError(
            "audit-shared needs --profile naming the profile whose items "
            "may be stranded in the shared root pad"
        )
    root = Path(hermes_home).expanduser()
    home = resolve_profile_home(root, profile)
    if home == root:
        raise ValueError(
            f"profile {profile!r} resolves to the Hermes root itself; "
            "audit-shared only makes sense for a named profile"
        )
    shared = Pad(root / "orchpad")
    target = Pad(home / "orchpad")
    target_keys = {
        _key(item) for item in [*target.list(), *target.list("archived")]
    }

    foreign: list[dict[str, Any]] = []
    default_profile: list[dict[str, Any]] = []
    for item in [*shared.list(), *shared.list("archived")]:
        entry = _summary(item)
        if _key(item) in target_keys:
            default_profile.append(entry)
        else:
            foreign.append(entry)

    target_pad = home / "orchpad"
    plan = [
        f"dry run — nothing written; {len(foreign)} item(s) would move "
        f"from {root / 'orchpad'} to {target_pad}"
    ]
    for entry in foreign:
        plan.append(
            f"would move item {entry['id']} [{entry['kind']}] "
            f"\u201c{entry['summary']}\u201d -> {target_pad}"
        )

    return {
        "root_pad": str(root / "orchpad"),
        "profile": profile,
        "profile_pad": str(target_pad),
        "foreign": foreign,
        "default_profile": default_profile,
        "plan": plan,
        "moved": 0,
    }
