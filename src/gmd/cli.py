"""Local project initialization for the installed gmd command."""

from __future__ import annotations

import argparse
from pathlib import Path

from gmd import __version__
from gmd.core.config import GMDConfig
from gmd.core.constants import ProjectLayout
from gmd.core.state import ProjectState, StateEngine


def main() -> None:
    parser = argparse.ArgumentParser(prog="gmd")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Initialize a local project's state")
    init.add_argument("directory", nargs="?", type=Path, default=Path("."))
    init.add_argument("--name", help="Project name (defaults to directory name)")
    args = parser.parse_args()

    layout = ProjectLayout(root=args.directory.resolve())
    try:
        # Claim the state directory exclusively, including against a competing
        # init or a dangling symlink. Never overwrite an existing project.
        layout.gmd_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error(f"{layout.gmd_dir} already exists; existing state was not changed")
    except OSError as exc:
        parser.exit(1, f"Unable to initialize project: {exc}\n")
    try:
        layout.ensure_dirs()
        GMDConfig().save(layout)
        StateEngine(layout).save(ProjectState(project_name=args.name or layout.root.name))
    except OSError as exc:
        parser.exit(1, f"Unable to initialize project: {exc}\n")
    print(f"Initialized local project: {layout.root}")


if __name__ == "__main__":
    main()
