"""Local-only atomic profile editing. All authorizations stay in the private policy file."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing

from policy import Policy, Route, repository_id
from providers import SECRET, _trusted


class ProfileStore:
    def __init__(self, path, sessions, router, db):
        self.path = path
        self.sessions = sessions
        self.router = router
        self.db = db
        self.raw = path.read_bytes()
        self.data = json.loads(self.raw)
        if Policy.parse(self.data) != router.policy:
            raise ValueError("Routing policy changed during startup.")

    @property
    def profiles(self):
        return copy.deepcopy(self.data["profiles"])

    def binding(self, workspace):
        row = self.db.get_project_by_workspace(workspace) if workspace else None
        return self.data["projects"].get(row["channel_id"], {}) if row else {}

    def default_route(self, row) -> Route | None:
        if not row:
            return None
        project = self.router.policy.projects.get(row["channel_id"])
        if not project or not project.mapped(row):
            return None
        return Route(project, project.profiles[project.default])

    def project_model(self, workspace):
        route = self.default_route(self.db.get_project_by_workspace(workspace))
        if not route or route.profile.legacy_models:
            return None
        current = self.db.get_setting(route.model_key) or route.profile.model
        return route, current

    def save_model(self, route: Route, model: str) -> None:
        with self.router._lock:
            row = self.db.get_project_by_workspace(str(route.project.root))
            if route != self.default_route(row) or model not in route.profile.models:
                raise ValueError("Profile changed or model unavailable. Reopen the model list.")
            self.db.set_setting(route.model_key, model)

    def display(self, row):
        route = self.default_route(row)
        if not route:
            return "Unbound"
        profile = route.profile
        key = route.model_key
        model = self.db.get_setting(key) or profile.model
        if profile.legacy_models:
            if profile.model == "auto":
                model = self.db.get_default_model()
            override = row.get("default_model_override")
        else:
            override = self.db.get_setting(key + ":override")
        return f"{profile.name} · " + (f"◆ {override}" if override else model)

    def save(self, key, cfg, workspace=None, action="keep", *, create=False):
        with self.router._lock:
            data = copy.deepcopy(self.data)
            profiles = data["profiles"]
            if create and key in profiles:
                raise ValueError("Choose a unique profile ID.")
            old = profiles.get(key)
            bound = [p for p in data["projects"].values() if key in p["profiles"]]
            if cfg is None:
                if any(p["default"] == key for p in bound):
                    raise ValueError("Change the project default first.")
                if bound:
                    raise ValueError("Detach this profile from its projects before removal.")
                if key not in profiles:
                    raise ValueError("Profile no longer exists.")
                del profiles[key]
            else:
                if cfg.get("cli") == "claude" and not cfg.get("config_dir"):
                    raise ValueError(
                        "Claude Code requires a separate, private config directory."
                    )
                if SECRET.search(json.dumps(cfg)) or SECRET.search(key):
                    raise ValueError("Enter paths or account details only. Never enter credentials.")
                if cfg.get("binary"):
                    binary = Path(cfg["binary"])
                    if not _trusted(binary):
                        raise ValueError("Choose an absolute, trusted executable outside the project.")
                if (
                    old
                    and bound
                    and any(
                        old.get(k, "") != cfg.get(k, "")
                        for k in (
                            "cli",
                            "domain",
                            "email",
                            "organization",
                            "binary",
                            "config_dir",
                            "env_file",
                        )
                    )
                ):
                    raise ValueError(
                        "Detach the profile before changing its account or execution boundary."
                    )
                profiles[key] = cfg
            if action != "keep":
                row = self.db.get_project_by_workspace(workspace) if workspace else None
                if not row or not row["channel_id"]:
                    raise ValueError("Select a mapped project first.")
                channel = row["channel_id"]
                project = data["projects"].get(channel)
                if not project:
                    if action != "default":
                        raise ValueError("Set the first profile as the project default.")
                    project = {"root": workspace, "profiles": [], "default": key}
                    if cfg.get("domain", "personal") != "personal":
                        project.update(domain=cfg["domain"], repo=repository_id(Path(workspace)))
                    data["projects"][channel] = project
                if project["root"] != workspace:
                    raise ValueError("Project mapping changed. Review the local policy.")
                if action == "detach":
                    if project["default"] == key:
                        raise ValueError("Choose another default before detaching.")
                    if key in project["profiles"]:
                        project["profiles"].remove(key)
                elif action in ("default", "allow"):
                    if key not in project["profiles"]:
                        project["profiles"].append(key)
                    if action == "default":
                        project["default"] = key
                else:
                    raise ValueError("Unknown project action.")
            if self.sessions.list_live_sessions() or any(
                self.sessions.get_active_for_workspace(p["root"]) for p in data["projects"].values()
            ):
                raise ValueError("Wait for active and queued turns to finish before editing profiles.")
            try:
                policy = Policy.parse(data)
            except (AttributeError, TypeError, ValueError, KeyError, OSError):
                raise ValueError(
                    "Check model, account, domain and project. One enabled default and "
                    "one identity per CLI per project are required."
                ) from None
            if self.path.read_bytes() != self.raw or self.path.is_symlink():
                raise ValueError("Policy changed on disk. Reload before editing.")
            payload = (json.dumps(data, indent=2) + "\n").encode()
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                temp = Path(f.name)
                try:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                    os.replace(temp, self.path)
                finally:
                    temp.unlink(missing_ok=True)
            self.data, self.raw = data, payload
            self.router.update_policy(policy)


def initialize_policy(
    target: Path,
    *,
    team: str,
    owner: str,
    app: str,
    general: str | None,
    database: str | None,
    personal: list,
    cli: str | None,
) -> None:
    """Create a new private policy offline. Only explicitly reviewed mappings can be seeded."""
    data = dict(team=team, owner=owner, app=app, profiles={}, projects={})
    if general:
        data["general"] = general
    Policy.parse(data)
    if not target.is_absolute() or target.parent.resolve(strict=True) != target.parent:
        raise ValueError("Use an absolute path with a real private parent directory.")
    parent = target.parent.stat()
    if (
        parent.st_uid != os.getuid()
        or parent.st_mode & 0o077
        or any((ancestor / ".git").exists() for ancestor in target.parents)
    ):
        raise ValueError("Choose a private directory you own (0700) outside source control.")
    if target.exists() or target.is_symlink():
        raise FileExistsError()
    if bool(database) != bool(personal) or bool(cli) != bool(personal):
        raise ValueError(
            "To migrate personal projects supply --from-db, --cli and --personal CHANNEL ROOT together."
        )
    if personal:
        # Read a local backup only. Never import old conversations or infer an owner from them.
        uri = Path(database).expanduser().resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for channel, root in personal:
                rows = db.execute(
                    "SELECT workspace_path FROM projects WHERE channel_id=?", (channel,)
                ).fetchall()
                if rows != [(root,)] or channel in data["projects"]:
                    raise ValueError(
                        "Check the exact channel ID and canonical path against the database backup."
                    )
                data["projects"][channel] = dict(root=root, default=cli, profiles=[cli])
        email = input("Expected personal login email for these projects (never a token)> ").strip()
        if SECRET.search(email):
            raise ValueError("Expected an email only.")
        data["profiles"][cli] = dict(cli=cli, domain="personal", email=email)
    Policy.parse(data)
    with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
