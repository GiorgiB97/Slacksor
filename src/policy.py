"""Local authorization. No path, identity, permission flag or executable comes from Slack."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

PERSONAL_CLIS = ("grok", "codex", "cursor")
CLI_NAMES = (*PERSONAL_CLIS, "claude")
CLI_BINARIES = {
    "cursor": ("agent", "cursor-agent", "cursor"),
    "grok": ("grok", "agent", "cursor-agent"),
    "codex": ("codex",),
    "claude": ("claude",),
}
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}")
NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")


def require(condition: object) -> None:
    if not condition:
        raise ValueError("Invalid Slacksor policy. Check IDs, accounts, approved roots and domains.")


def repository_id(root: Path) -> str:
    """Pin the actual checkout on this Mac, never a remote URL or channel name."""
    require(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir())
    git = root / ".git"
    require(git.is_dir() and git.resolve(strict=True) == git)
    identity = [str(root), root.stat().st_dev, root.stat().st_ino, git.stat().st_dev, git.stat().st_ino]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _unique(items):
    result = {}
    for k, v in items:
        require(k not in result)
        result[k] = v
    return result


@dataclass(frozen=True)
class Profile:
    name: str
    cli: str
    domain: str
    email: str
    organization: str
    binary: Path | None
    config_dir: Path | None
    models: tuple[str, ...]
    label: str
    model: str
    enabled: bool
    repos: tuple[str, ...]
    env_file: Path | None = None

    @property
    def legacy_models(self) -> bool:
        return self.cli == "cursor" and self.domain == "personal"

    @property
    def fingerprint(self) -> str:
        # Display names, model lists and other profiles do not identify an account.
        values = [
            self.name,
            self.cli,
            self.domain,
            self.email,
            self.organization,
            str(self.binary),
            str(self.config_dir),
        ]
        if self.env_file:
            values.extend(["api_key", str(self.env_file)])
        return hashlib.sha256(json.dumps(values).encode()).hexdigest()


@dataclass(frozen=True)
class Project:
    team: str
    root: Path
    identity: tuple[int, int]
    default: str
    profiles: dict[str, Profile]
    scope: str
    domain: str
    repo: str
    checkout_roots: tuple[Path, ...]

    def mapped(self, row: dict | None) -> bool:
        if not row or row["workspace_path"] != str(self.root):
            return False
        try:
            info = self.root.stat()
            return (
                (self.domain == "personal" or repository_id(self.root) == self.repo)
                and self.root.resolve(strict=True) == self.root
                and (info.st_dev, info.st_ino) == self.identity
            )
        except (OSError, ValueError):
            return False


@dataclass(frozen=True)
class Route:
    project: Project
    profile: Profile

    @property
    def model_key(self) -> str:
        return f"model:{self.project.scope}:{self.profile.fingerprint}"


@dataclass(frozen=True)
class Policy:
    team: str
    owner: str
    app: str
    projects: dict[str, Project]
    general: str | None
    shell_channel: str | None = None

    @classmethod
    def read(cls, path: Path) -> Policy:
        try:
            info = path.lstat()
            require(
                path.is_file()
                and not path.is_symlink()
                and info.st_uid == os.getuid()
                and not info.st_mode & 0o077
            )
            return cls.parse(json.loads(path.read_text(), object_pairs_hook=_unique))
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            raise ValueError(
                "Set SLACKSOR_POLICY to a private (0600) valid local routing file."
            ) from None

    @classmethod
    def parse(cls, data: dict[str, Any]) -> Policy:
        require(set(data) <= {"team", "owner", "app", "general", "profiles", "projects", "shell_channel"})
        team, owner, app = data["team"], data["owner"], data["app"]
        for prefix, value in (("T", team), ("[UW]", owner), ("A", app)):
            require(re.fullmatch(prefix + "[A-Z0-9]{2,31}", value))
        general = data.get("general")
        shell_channel = data.get("shell_channel")
        for channel in (general, shell_channel):
            if channel is not None:
                require(re.fullmatch("[CG][A-Z0-9]{2,31}", channel))
        profiles = {}
        for name, cfg in data["profiles"].items():
            require(
                NAME.fullmatch(name)
                and set(cfg)
                <= {
                    "cli",
                    "domain",
                    "email",
                    "organization",
                    "binary",
                    "config_dir",
                    "models",
                    "label",
                    "model",
                    "enabled",
                    "auth",
                    "env_file",
                    "repos",
                }
            )
            cli, domain, email = cfg["cli"], cfg["domain"], cfg.get("email", "")
            require(cli in CLI_NAMES and NAME.fullmatch(domain))
            organization = cfg.get("organization", "")
            require(isinstance(organization, str))
            if domain != "personal":
                require(organization.strip())
            env_file = Path(cfg["env_file"]) if "env_file" in cfg else None
            if env_file:
                require(
                    cfg.get("auth") == "api_key" and cli == "claude" and email == ""
                    and env_file.is_absolute() and env_file.resolve() == env_file
                    and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", organization)
                )
            else:
                require(cfg.get("auth", "login") == "login")
                require(re.fullmatch(r"[^\s@]+@[^\s@]+", email))
            binary = Path(cfg["binary"]) if "binary" in cfg else None
            if binary:
                require(binary.is_absolute() and binary.name in CLI_BINARIES[cli])
            config_dir = Path(cfg["config_dir"]) if "config_dir" in cfg else None
            if config_dir:
                require(cli in ("codex", "claude") and config_dir.is_absolute())
            models = cfg.get("models", [])
            require(isinstance(models, list) and all(MODEL.fullmatch(m) for m in models))
            label = cfg.get("label", name)
            model = cfg.get("model", "auto")
            enabled = cfg.get("enabled", True)
            require(re.fullmatch(r"[\w .()-]{1,50}", label))
            require(model in ["auto", *models] and type(enabled) is bool and name != "clear")
            if cli == "claude":
                standard = Path.home() / ".claude"
                require(config_dir and config_dir.resolve() != standard.resolve())
                if standard.exists() and config_dir.exists():
                    require(not config_dir.samefile(standard))
            for previous in profiles.values():
                if env_file and env_file == previous.env_file:
                    require((domain, organization) == (previous.domain, previous.organization))
                if config_dir and previous.config_dir:
                    # Reject aliases on case-insensitive filesystems too. An absent optional
                    # configuration is reported by doctor when that profile is selected.
                    same = config_dir.resolve() == previous.config_dir.resolve() or (
                        config_dir.exists()
                        and previous.config_dir.exists()
                        and config_dir.samefile(previous.config_dir)
                    )
                    if same:
                        require(
                            cli == previous.cli
                            and env_file == previous.env_file
                            and (domain, email.casefold(), organization)
                            == (previous.domain, previous.email, previous.organization)
                        )
            repos = cfg.get("repos", [])
            require(isinstance(repos, list) and all(re.fullmatch("[a-f0-9]{64}", r) for r in repos))
            if domain == "personal":
                require(cli in PERSONAL_CLIS and not repos)
            else:
                require(
                    repos
                    and all(
                        not set(repos).intersection(other.repos)
                        for other in profiles.values()
                        if other.domain != domain
                    )
                )
            profiles[name] = Profile(
                name,
                cli,
                domain,
                email.casefold(),
                organization,
                binary,
                config_dir,
                tuple(dict.fromkeys(["auto", *models])),
                label,
                model,
                enabled,
                tuple(repos),
                env_file,
            )
        projects: dict[str, Project] = {}
        checkout_roots = tuple(
            Path(cfg["root"]) for channel, cfg in data["projects"].items() if channel != general
        )
        for channel, cfg in data["projects"].items():
            require(re.fullmatch("[CG][A-Z0-9]{2,31}", channel))
            require(set(cfg) <= {"root", "default", "profiles", "domain", "repo"})
            root = Path(cfg["root"])
            require(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir())
            if channel == general:
                # The pre-existing broad home mapping requires a second, explicit opt-in.
                require(root == Path.home())
            else:
                require(
                    root != Path.home()
                    and root not in Path.home().parents
                    and root != Path.home() / "Desktop"
                    and len(root.parts) >= 3
                )
            info = root.stat()
            identity = (info.st_dev, info.st_ino)
            for other_channel, other in projects.items():
                if general in (other_channel, channel):
                    continue
                require(
                    identity != other.identity
                    and other.root not in root.parents
                    and root not in other.root.parents
                )
            selected = cfg["profiles"]
            require(isinstance(selected, list) and selected)
            choices = {n: profiles[n] for n in selected}
            require(len(choices) == len(selected) and cfg["default"] in choices)
            require(choices[cfg["default"]].enabled)
            domain = cfg.get("domain", "personal")
            if channel == shell_channel:
                require(domain == "personal")
            repo = cfg.get("repo", "")
            if channel == general:
                require(
                    domain == "personal" and all(p.cli in PERSONAL_CLIS for p in choices.values())
                )
            require(all(p.domain == domain for p in choices.values()))
            if domain != "personal":
                require(repository_id(root) == repo and all(repo in p.repos for p in choices.values()))
            else:
                require(not repo)
            # Different accounts for one CLI belong to distinct project bindings.
            for cli in CLI_NAMES:
                require(
                    len(
                        {
                            (p.email, p.organization, p.config_dir, p.env_file)
                            for p in choices.values()
                            if p.cli == cli
                        }
                    )
                    <= 1
                )
            choices = {k: p for k, p in choices.items() if p.enabled}
            if domain == "personal" and channel != general and (root / ".git").is_dir():
                require(not any(repository_id(root) in p.repos for p in profiles.values()))
            binding = [team, owner, app, channel, str(root), identity, domain, repo, channel == general]
            scope = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
            projects[channel] = Project(
                team, root, identity, cfg["default"], choices, scope, domain, repo, checkout_roots
            )
        require(isinstance(data["projects"], dict))
        for profile in profiles.values():
            for source in (profile.binary, profile.config_dir, profile.env_file):
                if source:
                    require(not any(source.resolve().is_relative_to(root) for root in checkout_roots))
        return cls(team, owner, app, projects, general, shell_channel)
