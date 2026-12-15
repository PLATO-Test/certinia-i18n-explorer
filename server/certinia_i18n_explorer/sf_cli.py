"""The sf CLI in the plugin's data folder (standard library only).

The plugin starts Salesforce's own standalone sf CLI (it ships its Node) from `${CLAUDE_PLUGIN_DATA}`; the login
lives beside it. Nothing of that is in the working folder:

    <data>/sf/<version>/     the unpacked CLI (bin/node.exe, bin/run.js, node_modules/ ...)
    <data>/sf-home/          HOME and USERPROFILE of the CLI: .sfdx/ (aliases, key, tokens), .sf/ (logs)
      sf-data/, sf-cache/    SF_DATA_DIR, SF_CACHE_DIR (so a global sf's plugins are never loaded)

Install it once (about 2 minutes, 250 MB): `/i18n-setup` does it (`setup install`). From a terminal, without Claude
Code, with $plugin the folder Claude Code downloaded the plugin to:
    uv run --project $plugin python -m certinia_i18n_explorer.sf_cli install [--data-dir DIR]

There is no pass-through to sf: `org login web --json` and `org auth show-access-token` print tokens. The login is
`setup login`, which drops the login's output.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

VERSION = "2.161.16"
ARCHIVE_URL = ("https://developer.salesforce.com/media/salesforce-cli/sf/versions/2.161.16/2bb9238/"
               "sf-v2.161.16-2bb9238-win32-x64.tar.xz")
ARCHIVE_SHA256 = "bc7b7c4467f90c69589e929edad686edd56c0b2c8880329195b382f805f97856"
DATA_IDS = ("certinia-i18n-explorer-certinia-i18n-explorer", "certinia-i18n-explorer-inline")
TERMINAL_INSTALL = "uv run --project $plugin python -m certinia_i18n_explorer.sf_cli install"
SOCKET_TIMEOUT_S = 60
VERSION_TIMEOUT_S = 300
TOP_FOLDER = "sf"


class SfCliError(Exception):
    """The message says what is wrong and the command that fixes it; it holds no token."""


def install_cmd() -> str:
    return "run /i18n-setup in Claude Code (it installs the sf CLI)"


def data_dir(explicit: Path | None = None) -> Path:
    """--data-dir, else CLAUDE_PLUGIN_DATA, else the one existing plugin data folder. Never creates it."""
    if explicit is not None:
        return Path(explicit)
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    if env:
        return Path(env)
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    found = [config / "plugins" / "data" / i for i in DATA_IDS if (config / "plugins" / "data" / i).is_dir()]
    if len(found) == 1:
        return found[0]
    if not found:
        raise SfCliError("no plugin data folder found: start Claude Code with the plugin once (it creates its "
                         "data folder), or pass --data-dir")
    raise SfCliError("two plugin data folders found (" + " and ".join(str(f) for f in found)
                     + "): pass --data-dir with the one to use")


def home(data: Path) -> Path:
    return data / "sf-home"


def _complete(root: Path) -> bool:
    return (root / "bin" / "node.exe").is_file() and (root / "bin" / "run.js").is_file()


def _version_key(name: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in name.split("."))
    except ValueError:
        return ()


def cli_root(data: Path) -> Path | None:
    """The pinned version if complete, else the highest other complete version (an older plugin's CLI keeps
    working until `install`), else None."""
    base = data / "sf"
    pinned = base / VERSION
    if _complete(pinned):
        return pinned
    others = []
    if base.is_dir():
        others = [p for p in base.iterdir() if p.is_dir() and _version_key(p.name) and _complete(p)]
    return max(others, key=lambda p: _version_key(p.name), default=None)


def command(data: Path) -> list[str]:
    root = cli_root(data)
    if root is None:
        raise SfCliError(f"the sf CLI is not installed in {data / 'sf'}: {install_cmd()}")
    return [str(root / "bin" / "node.exe"), "--no-deprecation", str(root / "bin" / "run.js")]


def environment(data: Path) -> dict[str, str]:
    h = home(data)
    env = dict(os.environ)
    env.update({"HOME": str(h), "USERPROFILE": str(h), "SF_DATA_DIR": str(h / "sf-data"),
                "SF_CACHE_DIR": str(h / "sf-cache"), "SF_DISABLE_TELEMETRY": "true",
                "SF_AUTOUPDATE_DISABLE": "true", "SF_SKIP_NEW_VERSION_CHECK": "true"})
    return env


# -- install ---------------------------------------------------------------------------------
def _long(path: Path) -> str:
    """An absolute path Windows accepts beyond 260 characters (a `\\\\?\\` path takes no forward slashes)."""
    text = str(path.absolute())
    if os.name != "nt" or text.startswith("\\\\?\\"):
        return text
    text = os.path.normpath(text)
    return "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text


def _download(url: str, dest: Path) -> str:
    """Stream `url` to `dest`; return the sha256 of what was written."""
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=SOCKET_TIMEOUT_S) as response, open(dest, "wb") as out:
        while chunk := response.read(1 << 20):
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def _run_version(root: Path, env: dict[str, str]) -> tuple[int, str]:
    argv = [str(root / "bin" / "node.exe"), "--no-deprecation", str(root / "bin" / "run.js"), "--version"]
    try:
        proc = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace", env=env,
                              timeout=VERSION_TIMEOUT_S)
    except subprocess.TimeoutExpired:  # its text starts with the whole command: the message keeps 200 characters
        return -1, f"timed out after {VERSION_TIMEOUT_S} seconds"
    except OSError as exc:
        return -1, str(exc)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


@contextlib.contextmanager
def _lock(path: Path) -> Iterator[None]:
    """An OS lock on `path`, released when the process dies. Held by another process: SfCliError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as handle:
        handle.seek(0)  # a locked byte cannot be read by another handle on Windows: the file is never read
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SfCliError("another install is running (it holds " + str(path) + ")") from None
        try:
            yield
        finally:
            handle.seek(0)
            with contextlib.suppress(OSError):
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _remove(path: Path) -> bool:
    """Remove a file or folder, as much of it as can go; False when something is left (in use, access denied).
    Never raises: a failed cleanup must not hide the error that led to it."""
    with contextlib.suppress(OSError):
        if os.path.isdir(_long(path)):
            shutil.rmtree(_long(path), ignore_errors=True)
        else:
            os.unlink(_long(path))
    return not os.path.lexists(_long(path))


def _cleanup(paths: list[Path], out: Callable[[str], None]) -> None:
    for path in paths:
        if not _remove(path):
            out(f"note: could not remove {path} (in use or access denied); it is safe to delete it by hand")


def _unpack(archive: Path, dest: Path) -> None:
    """Unpack into `dest`: links skipped, the top folder stripped, unsafe members refused."""
    target = _long(dest)
    Path(target).mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:xz") as tar:
            for member in tar:
                if member.issym() or member.islnk():
                    continue
                parts = member.name.replace("\\", "/").split("/")
                if parts[0] != TOP_FOLDER:
                    raise SfCliError(f"unexpected member {member.name!r} in the archive")
                if len(parts) == 1:
                    continue
                member.name = "/".join(parts[1:])
                member = tarfile.data_filter(member, str(dest))
                member.name = member.name.replace("/", "\\") if os.name == "nt" else member.name
                tar.extract(member, target, set_attrs=False, filter=lambda m, p: m)
    except tarfile.TarError as exc:
        raise SfCliError(f"the archive cannot be unpacked: {exc}") from exc


def install(data: Path, fetch: Callable[[str, Path], str] = _download,
            run_version: Callable[[Path, dict[str, str]], tuple[int, str]] = _run_version,
            out: Callable[[str], None] = print) -> Path:
    base = data / "sf"
    final = base / VERSION
    with _lock(base / "install.lock"):
        _cleanup([*base.glob("*.partial-*"), *base.glob("*.tar.xz.part")], out)
        if _complete(final):
            out(f"the sf CLI {VERSION} is already installed in {final}")
            return final
        if final.exists() and not _remove(final):  # what is left of it is incomplete: cli_root skips it
            raise SfCliError(f"an incomplete sf CLI folder cannot be removed: {final}. Close every Claude Code "
                             "session, delete that folder by hand and run the install again")
        pid = os.getpid()
        part = base / f"{VERSION}-{pid}.tar.xz.part"
        staged = base / f"{VERSION}.partial-{pid}"
        try:
            out(f"downloading the sf CLI {VERSION} (40 MB)")
            try:
                digest = fetch(ARCHIVE_URL, part)
            except (OSError, http.client.HTTPException) as exc:  # a cut-short chunked body: IncompleteRead
                raise SfCliError(f"download failed: {exc}; run the install again") from exc
            if digest != ARCHIVE_SHA256:
                raise SfCliError("the downloaded archive has an unexpected sha256 (cut short or changed); "
                                 "nothing was installed. Run the install again")
            out("unpacking (about 2 minutes: Windows scans every file)")
            _unpack(part, staged)
            out("checking")
            if not _complete(staged):
                raise SfCliError("the archive has no bin/node.exe or bin/run.js; nothing was installed")
            code, text = run_version(staged, environment(data))
            if code != 0 or "@salesforce/cli/" not in text:
                raise SfCliError("the unpacked sf CLI does not start (--version: "
                                 + (text.strip().splitlines() or ["no output"])[0][:200] + ")")
            os.replace(_long(staged), _long(final))
        finally:
            _cleanup([staged, part], out)
    out(f"done: {final}")
    return final


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-cli", description="Install the sf CLI into the plugin's data folder.")
    sub = parser.add_subparsers(dest="command", required=True)
    inst = sub.add_parser("install", help=f"download and unpack the sf CLI {VERSION}")
    inst.add_argument("--data-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        data = data_dir(args.data_dir)
        os.environ["CLAUDE_PLUGIN_DATA"] = str(data)
        install(data)
    except SfCliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:  # access denied, disk full, a file in use: no traceback
        print(f"error: {exc}\nClose every Claude Code session and run the install again: {TERMINAL_INSTALL} --data-dir \"{data}\"",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
