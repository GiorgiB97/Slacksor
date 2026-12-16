"""Create ~/.slacksor and private Claude directories. Existing files are never replaced."""

import argparse
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from contextlib import closing
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
PRIVATE = Path.home() / ".slacksor"


def exists(path: Path, *, directory: bool = False) -> bool:
    """Reject links and insecure paths before using an existing entry."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    expected = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not expected or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SystemExit(f"Expected a private, owner-controlled {'directory' if directory else 'file'}: {path}")
    return True


def ensure_directory(path: Path) -> None:
    if not exists(path, directory=True):
        path.mkdir(mode=0o700)


def ensure_database(path: Path) -> None:
    if exists(path):
        return
    from db import Database

    # Finish the backup and schema creation before publishing a new database.
    source = ROOT / "slacksor.db"
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        if source.is_file() and not source.is_symlink():
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as old:
                with closing(sqlite3.connect(staged)) as new:
                    old.backup(new)
        Database(staged).close()
        os.link(staged, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organizations", nargs="*", help="Organization directory names, e.g. acme example")
    names = parser.parse_args().organizations
    if any(not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name) for name in names):
        parser.error("Use lowercase organization IDs without path separators.")

    os.umask(0o077)
    sys.path.insert(0, str(ROOT / "src"))
    ensure_directory(PRIVATE)
    helper = PRIVATE / "setup.py"
    if not exists(helper):
        with helper.open("x") as out:
            out.write(f"import runpy\nrunpy.run_path({str(Path(__file__).resolve())!r}, run_name='__main__')\n")
    ensure_database(PRIVATE / "slacksor.db")
    policy = PRIVATE / "policy.json"
    if not exists(policy):
        from profiles import initialize_policy

        initialize_policy(
            policy,
            team=input("Slack workspace ID (T...) > ").strip(),
            owner=input("Slack member ID (U... or W...) > ").strip(),
            app=input("Slack app ID (A...) > ").strip(),
            general=None, database=None, personal=[], cli=None,
        )
    for name in names:
        folder = PRIVATE / name
        ensure_directory(folder)
        ensure_directory(folder / "state")
        env = folder / ".env"
        if not exists(env):
            with env.open("x") as out:
                out.write("ANTHROPIC_API_KEY=\n")
            print(f"Created {env}")
        else:
            print(f"Kept {env}")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Setup stopped. Rerun to finish.") from None
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None
