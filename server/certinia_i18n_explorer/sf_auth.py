"""Auth preflight for the roles of the run config (design §1 "Auth preflight").

Per role, with no LLM and no browser:
  1. the alias exists          (sf org display)
  2. the token is alive        (a real SOQL call on the user; the CLI refreshes the access token)
  3. this is the right user    (username matches the run config, IsActive)

Usage, from the working folder (the one with config/ and .tools/):
    uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.sf_auth check [--config PATH]

The working folder is I18N_EXPLORER_PROJECT_DIR (set by .mcp.json for the server), else the
current directory. Defaults: <working folder>/config/run.yaml and <working folder>/.tools/sf.ps1.

Exit code: 0 all roles OK, 1 a role failed, 2 bad config.
The access token from `sf org display` is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

SF_TIMEOUT_S = 120


def project_dir() -> Path:
    """The working folder, as in server.project_dir (not imported: the server pulls in mcp)."""
    return Path(os.environ.get("I18N_EXPLORER_PROJECT_DIR") or os.getcwd())


def default_config() -> Path:
    return project_dir() / "config" / "run.yaml"


def default_sf() -> list[str]:
    return ["pwsh", "-NoProfile", "-File", str(project_dir() / ".tools" / "sf.ps1")]

EXPIRED_MARKERS = ("invalid_grant", "expired access/refresh token", "refreshtokenautherror")
NETWORK_MARKERS = ("enotfound", "etimedout", "econnreset", "econnrefused", "eai_again", "socket hang up")

# (exit code, parsed JSON payload of the sf CLI)
Runner = Callable[[list[str]], tuple[int, dict]]


class ConfigError(Exception):
    pass


@dataclass
class Role:
    name: str
    alias: str
    username: str


@dataclass
class Result:
    role: str
    alias: str
    status: str  # ok | not-logged-in | re-login | retry | wrong-user | inactive | error
    detail: str = ""
    fix: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def load_config(path: Path) -> tuple[str, list[str], list[Role]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    url = data.get("instance_url")
    roles_raw = data.get("roles") or {}
    if not url or not roles_raw:
        raise ConfigError(f"{path}: 'instance_url' and 'roles' are required")
    roles = []
    for name, r in roles_raw.items():
        if not isinstance(r, dict) or not r.get("alias") or not r.get("username"):
            raise ConfigError(f"{path}: role '{name}' needs 'alias' and 'username'")
        roles.append(Role(name, r["alias"], r["username"]))
    names = [r.username.lower() for r in roles]
    if len(set(names)) != len(names):
        raise ConfigError(f"{path}: roles must have different usernames")
    sf = data.get("sf_command") or default_sf()
    return url, list(sf), roles


def make_runner(sf_command: list[str]) -> Runner:
    def run(args: list[str]) -> tuple[int, dict]:
        try:
            proc = subprocess.run(
                [*sf_command, *args], capture_output=True, encoding="utf-8",
                errors="replace", timeout=SF_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            return -1, {"name": "Timeout", "message": f"sf did not answer in {SF_TIMEOUT_S} s (ETIMEDOUT)"}
        except FileNotFoundError as exc:
            return -1, {"name": "SfNotFound", "message": f"cannot start the sf CLI: {exc}"}
        for stream in (proc.stdout, proc.stderr):
            try:
                payload = json.loads(stream)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(payload, dict):
                return proc.returncode, payload
        text = (proc.stderr or proc.stdout or "").strip()
        return proc.returncode, {"name": "NoJson", "message": text[:500]}

    return run


def soql_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def login_cmd(instance_url: str, alias: str) -> str:
    return f".tools/sf.ps1 org login web --instance-url {instance_url} --alias {alias}"


def _failure(role: Role, payload: dict, instance_url: str) -> Result:
    name = str(payload.get("name") or payload.get("code") or "")
    message = str(payload.get("message") or "").strip()
    first_line = message.splitlines()[0] if message else name
    text = f"{name} {message}".lower()
    if name == "NamedOrgNotFoundError":
        return Result(role.name, role.alias, "not-logged-in", "never logged in",
                      login_cmd(instance_url, role.alias))
    if any(m in text for m in EXPIRED_MARKERS):
        return Result(role.name, role.alias, "re-login",
                      "refresh token is gone (revoked, expired by policy or sandbox refresh)",
                      login_cmd(instance_url, role.alias))
    if any(m in text for m in NETWORK_MARKERS):
        return Result(role.name, role.alias, "retry", f"network: {first_line}", "run the check again")
    return Result(role.name, role.alias, "error", f"{name}: {first_line}")


def check_role(role: Role, instance_url: str, run: Runner) -> Result:
    # 1. The alias exists.
    code, out = run(["org", "display", "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out, instance_url)
    actual = (out.get("result") or {}).get("username", "")

    # 2. The token is alive: a real API call.
    soql = f"SELECT Username, IsActive FROM User WHERE Username = '{soql_quote(actual)}'"
    code, out = run(["data", "query", "--query", soql, "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out, instance_url)
    records = (out.get("result") or {}).get("records") or []
    if not records:
        return Result(role.name, role.alias, "error", f"user {actual} not visible through the API")
    user = records[0]

    # 3. The right user, and active.
    if str(user.get("Username", "")).lower() != role.username.lower():
        return Result(role.name, role.alias, "wrong-user",
                      f"alias is {user.get('Username')}, expected {role.username}",
                      login_cmd(instance_url, role.alias)
                      + "  (log out of Salesforce in the browser first, or add --browser chrome)")
    if not user.get("IsActive"):
        return Result(role.name, role.alias, "inactive", f"{role.username} is deactivated",
                      "ask the admin to activate the user")
    return Result(role.name, role.alias, "ok", role.username)


def format_results(results: list[Result]) -> str:
    rows = [("ROLE", "ALIAS", "STATUS", "DETAIL")] + [(r.role, r.alias, r.status, r.detail) for r in results]
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row[:3], widths)) + "  " + row[3] for row in rows]
    fixes = [f"  {r.role}: {r.fix}" for r in results if r.fix]
    if fixes:
        lines += ["", "To fix:", *fixes]
    return "\n".join(lines)


def main(argv: list[str] | None = None, run: Runner | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-auth", description="Check the sf CLI login of each role.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check every role of the run config")
    check.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        instance_url, sf_command, roles = load_config(args.config or default_config())
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    run = run or make_runner(sf_command)
    results = [check_role(role, instance_url, run) for role in roles]
    print(format_results(results))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
