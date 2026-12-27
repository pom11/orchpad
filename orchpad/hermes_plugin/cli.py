"""``orchpad-hermes``: install the bundled plugin into a Hermes profile.

This is a separate console script so the main ``orchpad`` CLI stays free of
any Hermes-specific flags or imports.  Only this package knows where Hermes
keeps its profiles; the installer copies the plugin files and never imports
Hermes.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from .install import install_hermes_plugin
from .shared import audit_shared_root


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orchpad-hermes",
        description="Install the bundled orchpad plugin into a Hermes profile, "
        "or audit the shared default-profile pad.",
    )
    parser.add_argument(
        "verb",
        nargs="?",
        default="install",
        choices=("install", "audit-shared"),
        help="install (default) copies the plugin; audit-shared lists, "
        "read-only, items stranded in the shared root pad for a profile.",
    )
    parser.add_argument(
        "--hermes-home",
        required=True,
        metavar="DIR",
        help="Hermes home (or the root holding profiles/).",
    )
    parser.add_argument(
        "--profile",
        default=None,
        metavar="NAME",
        help="Install for (or audit on behalf of) this named profile "
        "instead of the default one.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the result as JSON.",
    )
    return parser


def _run_install(args: argparse.Namespace) -> int:
    try:
        result = install_hermes_plugin(args.hermes_home, args.profile)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result))
    else:
        print(
            f"Installed the orchpad Hermes plugin for profile "
            f"{result['profile']} into {result['path']}"
        )
    return 0


def _run_audit(args: argparse.Namespace) -> int:
    if not args.profile:
        print(
            "error: audit-shared requires --profile NAME", file=sys.stderr
        )
        return 2
    try:
        result = audit_shared_root(args.hermes_home, args.profile)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result))
        return 0
    print(f"Shared root pad: {result['root_pad']}")
    for entry in result["foreign"]:
        kanban = f" [{entry['kanban']}]" if entry["kanban"] else ""
        print(
            f"  #{entry['id']} {entry['kind']} ({entry['status']}) "
            f"{entry['summary']}{kanban}"
        )
    for line in result["plan"]:
        print(line)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.verb == "audit-shared":
        return _run_audit(args)
    return _run_install(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
