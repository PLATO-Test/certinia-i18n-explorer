import contextlib
import hashlib
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from certinia_i18n_explorer import sf_cli
from certinia_i18n_explorer.sf_cli import SfCliError


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_PLUGIN_DATA", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))


def make_data(tmp_path, *ids):
    for i in ids:
        (tmp_path / "claude" / "plugins" / "data" / i).mkdir(parents=True)
    return tmp_path / "claude" / "plugins" / "data"


# --- data_dir ---
def test_explicit_wins_over_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "env"))
    assert sf_cli.data_dir(tmp_path / "x") == tmp_path / "x"


def test_env_wins_over_lookup(monkeypatch, tmp_path):
    make_data(tmp_path, sf_cli.DATA_IDS[0])
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "env"))
    assert sf_cli.data_dir() == tmp_path / "env"


def test_lookup_finds_the_one_folder(tmp_path):
    base = make_data(tmp_path, sf_cli.DATA_IDS[1])
    assert sf_cli.data_dir() == base / sf_cli.DATA_IDS[1]


def test_lookup_none_is_an_error_and_creates_nothing(tmp_path):
    with pytest.raises(SfCliError, match="--data-dir"):
        sf_cli.data_dir()
    assert not (tmp_path / "claude").exists()


def test_lookup_both_names_both(tmp_path):
    make_data(tmp_path, *sf_cli.DATA_IDS)
    with pytest.raises(SfCliError) as info:
        sf_cli.data_dir()
    assert all(i in str(info.value) for i in sf_cli.DATA_IDS) and "--data-dir" in str(info.value)


# --- cli_root / command / environment ---
def fake_cli(data: Path, version: str, complete=True):
    root = data / "sf" / version
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "node.exe").write_text("")
    if complete:
        (root / "bin" / "run.js").write_text("")
    return root


def test_pinned_version_preferred(tmp_path):
    fake_cli(tmp_path, "1.0.0")
    pinned = fake_cli(tmp_path, sf_cli.VERSION)
    assert sf_cli.cli_root(tmp_path) == pinned


def test_older_complete_version_used(tmp_path):
    fake_cli(tmp_path, "1.0.0")
    newer = fake_cli(tmp_path, "1.10.0")
    assert sf_cli.cli_root(tmp_path) == newer
    argv = sf_cli.command(tmp_path)
    assert argv[1] == "--no-deprecation" and argv[0].endswith("node.exe") and argv[2].endswith("run.js")


def test_incomplete_folders_ignored(tmp_path):
    fake_cli(tmp_path, sf_cli.VERSION, complete=False)
    fake_cli(tmp_path, "3.0.0.partial-1")
    assert sf_cli.cli_root(tmp_path) is None


def test_missing_cli_names_the_install_command(tmp_path):
    with pytest.raises(SfCliError) as info:
        sf_cli.command(tmp_path)
    assert sf_cli.install_cmd() in str(info.value)


def test_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("KEEP_ME", "1")
    env = sf_cli.environment(tmp_path)
    h = str(tmp_path / "sf-home")
    assert env["HOME"] == env["USERPROFILE"] == h
    assert env["SF_DATA_DIR"] == str(tmp_path / "sf-home" / "sf-data")
    assert env["SF_CACHE_DIR"] == str(tmp_path / "sf-home" / "sf-cache")
    assert env["KEEP_ME"] == "1"


def test_the_not_installed_message_names_the_skill():
    assert "/i18n-setup" in sf_cli.install_cmd() and "--project" not in sf_cli.install_cmd()
    assert sf_cli.TERMINAL_INSTALL.startswith("uv run --project $plugin ")


# --- install ---
def build_archive(path: Path, evil=False):
    with tarfile.open(path, "w:xz") as tar:
        def add_file(name, data=b"x"):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        top = tarfile.TarInfo("sf")
        top.type = tarfile.DIRTYPE
        tar.addfile(top)
        add_file("sf/bin/node.exe")
        add_file("sf/bin/run.js")
        sym = tarfile.TarInfo("sf/bin/sfdx")
        sym.type, sym.linkname = tarfile.SYMTYPE, "sf"
        tar.addfile(sym)
        hard = tarfile.TarInfo("sf/bin/hard")
        hard.type, hard.linkname = tarfile.LNKTYPE, "sf/bin/run.js"
        tar.addfile(hard)
        if evil:
            add_file("sf/../evil")


def fetcher(tmp_path, evil=False):
    def fetch(url, dest):
        build_archive(dest, evil)
        return hashlib.sha256(dest.read_bytes()).hexdigest()
    return fetch


def ok_version(root, env):
    return 0, "@salesforce/cli/9 win32-x64 node-v26"


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


def sf_leftovers(data):
    return sorted(p.name for p in (data / "sf").iterdir()) if (data / "sf").exists() else []


def test_wrong_sha_rejected_and_nothing_left(data):
    with pytest.raises(SfCliError, match="sha256"):
        sf_cli.install(data, fetch=lambda url, dest: (dest.write_bytes(b"x"), "0" * 64)[1],
                       run_version=ok_version, out=lambda t: None)
    assert sf_leftovers(data) == ["install.lock"]


@pytest.fixture
def pinned(monkeypatch, tmp_path):
    probe = tmp_path / "probe.tar.xz"
    build_archive(probe)
    monkeypatch.setattr(sf_cli, "ARCHIVE_SHA256", hashlib.sha256(probe.read_bytes()).hexdigest())


def test_install_unpacks_without_links(data, pinned):
    fetch = fetcher(data)
    root = sf_cli.install(data, fetch=fetch, run_version=ok_version, out=lambda t: None)
    assert root == data / "sf" / sf_cli.VERSION
    assert (root / "bin" / "run.js").is_file() and (root / "bin" / "node.exe").is_file()
    assert not (root / "bin" / "sfdx").exists() and not (root / "bin" / "hard").exists()
    assert not (root / "sf").exists()
    assert sf_leftovers(data) == [sf_cli.VERSION, "install.lock"]
    messages = []
    assert sf_cli.install(data, fetch=pytest.fail, run_version=ok_version, out=messages.append) == root
    assert "already installed" in messages[0]


def test_evil_member_fails_and_writes_nothing_outside(data, tmp_path, monkeypatch):
    def fetch(url, dest):
        build_archive(dest, evil=True)
        return sf_cli.ARCHIVE_SHA256

    monkeypatch.setattr(sf_cli, "ARCHIVE_SHA256", "a" * 64)
    with pytest.raises(SfCliError):
        sf_cli.install(data, fetch=fetch, run_version=ok_version, out=lambda t: None)
    assert not (data / "sf" / sf_cli.VERSION).exists()
    assert not (data / "evil").exists() and not (data / "sf" / "evil").exists()
    assert sf_leftovers(data) == ["install.lock"]


def test_failing_version_check_leaves_nothing(data, pinned):
    with pytest.raises(SfCliError, match="does not start"):
        sf_cli.install(data, fetch=fetcher(data), run_version=lambda r, e: (1, "boom"), out=lambda t: None)
    assert sf_leftovers(data) == ["install.lock"]


def test_incomplete_version_replaced_and_leftovers_removed(data, pinned):
    fake_cli(data, sf_cli.VERSION, complete=False)
    (data / "sf" / "2.0.0.partial-99").mkdir()
    (data / "sf" / "2.0.0-99.tar.xz.part").write_bytes(b"x")
    other = fake_cli(data, "1.0.0")
    root = sf_cli.install(data, fetch=fetcher(data), run_version=ok_version, out=lambda t: None)
    assert (root / "bin" / "run.js").is_file()
    assert sf_leftovers(data) == ["1.0.0", sf_cli.VERSION, "install.lock"]
    assert other.is_dir()


def test_held_lock_blocks_install(data):
    with sf_cli._lock(data / "sf" / "install.lock"):
        with pytest.raises(SfCliError, match="another install"):
            sf_cli.install(data, fetch=pytest.fail, run_version=ok_version, out=lambda t: None)
    assert sf_leftovers(data) == ["install.lock"]


def test_main_reports_errors_on_stderr(tmp_path, capsys, monkeypatch):
    def boom(data):
        raise SfCliError("nope")

    monkeypatch.setattr(sf_cli, "install", boom)
    assert sf_cli.main(["install", "--data-dir", str(tmp_path / "d")]) == 1
    assert "nope" in capsys.readouterr().err


# --- the installer's failure points, through the command line ---
class FakeResponse:
    """What urlopen returns: the body in chunks, then `end` (b"" or an exception)."""

    def __init__(self, chunks, end=b""):
        self.chunks, self.end = list(chunks), end

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        if isinstance(self.end, BaseException):
            raise self.end
        return self.end


def serve(monkeypatch, response):
    monkeypatch.setattr(sf_cli.urllib.request, "urlopen", lambda url, timeout: response)


def archive_bytes(tmp_path):
    build_archive(tmp_path / "a.tar.xz")
    return (tmp_path / "a.tar.xz").read_bytes()


def install_via_main(data, monkeypatch, capsys, fetch, run_version=ok_version):
    real_install = sf_cli.install
    monkeypatch.setattr(sf_cli, "install", lambda d: real_install(d, fetch=fetch, run_version=run_version))
    code = sf_cli.main(["install", "--data-dir", str(data)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def write_and_claim_sha(content):
    def fetch(url, dest):
        dest.write_bytes(content)
        return sf_cli.ARCHIVE_SHA256
    return fetch


def case_download_fails(data, tmp_path, monkeypatch, stack):
    import urllib.error

    def fetch(url, dest):
        raise urllib.error.URLError("offline")
    return fetch, ok_version, "download failed"


def case_download_cut_short_chunked(data, tmp_path, monkeypatch, stack):
    import http.client

    serve(monkeypatch, FakeResponse([archive_bytes(tmp_path)[:100]], http.client.IncompleteRead(b"", 50)))
    return sf_cli._download, ok_version, "download failed"


def case_download_cut_short_with_length(data, tmp_path, monkeypatch, stack):
    serve(monkeypatch, FakeResponse([archive_bytes(tmp_path)[:100]]))
    return sf_cli._download, ok_version, "unexpected sha256"


def case_archive_not_xz(data, tmp_path, monkeypatch, stack):
    return write_and_claim_sha(b"not an archive"), ok_version, "cannot be unpacked"


def case_disk_full_while_unpacking(data, tmp_path, monkeypatch, stack):
    def full(self, *args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(tarfile.TarFile, "extract", full)
    return fetcher(data), ok_version, "No space left on device"


def case_archive_without_the_cli(data, tmp_path, monkeypatch, stack):
    with tarfile.open(tmp_path / "empty.tar.xz", "w:xz") as tar:
        info = tarfile.TarInfo("sf/README")
        tar.addfile(info, io.BytesIO(b""))
    return write_and_claim_sha((tmp_path / "empty.tar.xz").read_bytes()), ok_version, "no bin/node.exe"


def case_version_fails(data, tmp_path, monkeypatch, stack):
    return fetcher(data), lambda r, e: (1, "boom"), "does not start (--version: boom)"


def case_version_times_out(data, tmp_path, monkeypatch, stack):
    def hangs(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(sf_cli.subprocess, "run", hangs)
    expected = f"does not start (--version: timed out after {sf_cli.VERSION_TIMEOUT_S} seconds)"
    return fetcher(data), sf_cli._run_version, expected


def case_target_locked(data, tmp_path, monkeypatch, stack):
    def denied(src, dst):
        raise PermissionError(13, "Access is denied", str(dst))

    monkeypatch.setattr(sf_cli.os, "replace", denied)
    return fetcher(data), ok_version, "Access is denied"


def case_incomplete_target_cannot_be_removed(data, tmp_path, monkeypatch, stack):
    fake_cli(data, sf_cli.VERSION, complete=False)
    monkeypatch.setattr(sf_cli.shutil, "rmtree", lambda path, ignore_errors=False: None)
    return pytest.fail, ok_version, "delete that folder by hand"


def case_second_install_at_the_same_time(data, tmp_path, monkeypatch, stack):
    stack.enter_context(sf_cli._lock(data / "sf" / "install.lock"))
    return pytest.fail, ok_version, "another install is running"


def case_lock_file_cannot_be_opened(data, tmp_path, monkeypatch, stack):
    (data / "sf" / "install.lock").mkdir(parents=True)
    return pytest.fail, ok_version, "install.lock"


@pytest.mark.parametrize("case", [
    case_download_fails, case_download_cut_short_chunked, case_download_cut_short_with_length, case_archive_not_xz,
    case_disk_full_while_unpacking, case_archive_without_the_cli, case_version_fails, case_version_times_out,
    case_target_locked, case_incomplete_target_cannot_be_removed, case_second_install_at_the_same_time,
    case_lock_file_cannot_be_opened,
], ids=lambda c: c.__name__.removeprefix("case_"))
def test_every_failure_is_a_message_and_exit_1_with_nothing_installed(case, data, pinned, tmp_path, monkeypatch,
                                                                      capsys):
    with contextlib.ExitStack() as stack:
        fetch, run_version, expected = case(data, tmp_path, monkeypatch, stack)
        code, out, err = install_via_main(data, monkeypatch, capsys, fetch, run_version)
    assert code == 1 and err.startswith("error: ") and expected in err and "Traceback" not in err
    assert sf_cli.cli_root(data) is None
    assert not any(".partial-" in n or n.endswith(".part") for n in sf_leftovers(data))
    assert "could not remove" not in out


# --- a cleanup that fails is reported and never hides the result ---
def cannot_remove(monkeypatch, *markers):
    """Files and folders whose path holds one of `markers` stay where they are, as if in use."""
    real_rmtree, real_unlink = sf_cli.shutil.rmtree, sf_cli.os.unlink

    def rmtree(path, ignore_errors=False):
        if not any(m in str(path) for m in markers):
            real_rmtree(path, ignore_errors=ignore_errors)

    def unlink(path):
        if any(m in str(path) for m in markers):
            raise PermissionError(32, "The process cannot access the file", str(path))
        real_unlink(path)

    monkeypatch.setattr(sf_cli.shutil, "rmtree", rmtree)
    monkeypatch.setattr(sf_cli.os, "unlink", unlink)


def test_a_failed_cleanup_after_a_failure_keeps_the_error_and_names_the_paths(data, pinned, monkeypatch, capsys):
    cannot_remove(monkeypatch, f".partial-{os.getpid()}", f"-{os.getpid()}.tar.xz.part")
    code, out, err = install_via_main(data, monkeypatch, capsys, fetcher(data), lambda r, e: (1, "boom"))
    assert code == 1 and "does not start (--version: boom)" in err and "Traceback" not in err
    staged = data / "sf" / f"{sf_cli.VERSION}.partial-{os.getpid()}"
    part = data / "sf" / f"{sf_cli.VERSION}-{os.getpid()}.tar.xz.part"
    assert f"could not remove {staged}" in out and f"could not remove {part}" in out and "by hand" in out
    assert staged.is_dir() and part.is_file()
    assert sf_cli.cli_root(data) is None and not (data / "sf" / sf_cli.VERSION).exists()


def test_a_failed_cleanup_after_a_success_is_only_a_note(data, pinned, monkeypatch, capsys):
    (data / "sf" / "2.0.0.partial-99").mkdir(parents=True)
    cannot_remove(monkeypatch, ".partial-99", ".tar.xz.part")  # an old staging folder and this download
    code, out, err = install_via_main(data, monkeypatch, capsys, fetcher(data))
    assert code == 0 and err == ""
    assert f"could not remove {data / 'sf' / '2.0.0.partial-99'}" in out
    assert f"could not remove {data / 'sf' / f'{sf_cli.VERSION}-{os.getpid()}.tar.xz.part'}" in out
    assert sf_cli.cli_root(data) == data / "sf" / sf_cli.VERSION
