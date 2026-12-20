"""
Self-update support for AU2 installs made with au2_installer.py.

An install looks like this (the installer runs `pip install -e <install>/AU2`):

    <install>/
        au2_installer.py
        au2_win.bat / au2_mac
        src/                 <- virtual environment
        AU2/                 <- REPO_ROOT (setup.py, requirements.txt)
            AU2/             <- PACKAGE_DIR (the Python package, this file lives here)

Updating downloads the source archive of the latest GitHub release and copies its
`AU2/` package, `setup.py` and `requirements.txt` over the current ones, keeping a backup
that "Rollback last update" can restore.

This module deliberately imports nothing from the rest of AU2 (other than the version)
so that the CLI can use it at start-up without pulling in the plugin system.
It works on Windows as well as Linux/macOS: files are overwritten in place (Windows does not
lock .py files that Python has imported), the running au2.exe launcher is never touched
(see _install_dependencies), and pip is only invoked when dependencies actually change.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from AU2._version import __version__

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent
BACKUP_DIR_NAME = "_au2_backup"

# Overridable for testing a release before it is published, e.g. with file:// URLs pointing at a
# release JSON ({"tag_name": "v1.8.0", ...}) and at a source zip laid out like GitHub's tag archive.
GITHUB_API_URL = os.environ.get("AU2_UPDATE_API_URL",
                                "https://api.github.com/repos/jsyiek/AU2/releases/latest")
GITHUB_ARCHIVE_URL = os.environ.get("AU2_UPDATE_ARCHIVE_URL",
                                    "https://github.com/jsyiek/AU2/archive/refs/tags/{tag}.zip")
USER_AGENT = f"AU2-updater/{__version__}"

# Set once an update or rollback has replaced the code on disk: the running process is now
# out of step with the files, so the CLI asks the user to restart.
RESTART_REQUIRED = False

_VERSION_RE = re.compile(r"""__version__\s*=\s*["']([^"']+)["']""")


class UpdateError(Exception):
    """An update or rollback could not be carried out; the message is shown to the user."""


def parse_version(version_str: str) -> tuple:
    """
    Strips leading 'v', removes pre-release suffix, splits on '.', returns comparable tuple of ints.
    Handles formats like 'v1.4.1', '1.5.0', 'v1.4.0-pre3'.
    """
    version_str = version_str.strip().lstrip("v")
    base = version_str.split("-")[0]
    parts = []
    for part in base.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _http_get(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def fetch_latest_release(timeout: float = 10) -> dict:
    """Returns GitHub's 'latest release' JSON (never a pre-release). Raises on network errors."""
    return json.loads(_http_get(GITHUB_API_URL, timeout).decode("utf-8"))


def check_for_update(current_version: str = __version__, timeout: float = 3,
                     fetch: Callable[..., dict] = fetch_latest_release) -> Optional[dict]:
    """
    Returns the latest release's info if it is newer than `current_version`, else None.
    Never raises: being offline or rate-limited just means "no update found".
    """
    try:
        release = fetch(timeout=timeout)
        if release.get("prerelease", False) or release.get("draft", False):
            return None
        latest_tag = release.get("tag_name", "")
        if latest_tag and parse_version(latest_tag) > parse_version(current_version):
            return release
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- file helpers

def _on_rm_error(func, path, _exc):
    """shutil.rmtree error hook: clear the read-only bit (Windows) and retry once."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _rmtree(path: Path) -> None:
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_on_rm_error)
    else:
        shutil.rmtree(path, onerror=_on_rm_error)


def _retry(fn: Callable[[], None], attempts: int = 5, delay: float = 0.4) -> None:
    """Windows antivirus/indexers can briefly hold files open; retry PermissionErrors a few times."""
    for i in range(attempts):
        try:
            fn()
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay)


def _make_writable(path: Path) -> None:
    if path.exists() and not os.access(path, os.W_OK):
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    _make_writable(dst)
    _retry(lambda: shutil.copy2(src, dst))


def _iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            yield Path(dirpath, name).relative_to(root)


def _delete_pycache(directory: Path) -> None:
    for pycache_dir in list(directory.rglob("__pycache__")):
        _rmtree(pycache_dir)


def sync_tree(src: Path, dst: Path) -> None:
    """
    Makes `dst` contain exactly the files of `src` (ignoring __pycache__), overwriting in place.
    Works when `dst` is the running package, and when it is the process's working directory,
    which a rename-based swap would not on Windows.
    """
    _delete_pycache(dst)
    wanted = set(_iter_files(src))
    for rel in sorted(wanted):
        _copy_file(src / rel, dst / rel)
    for rel in set(_iter_files(dst)) - wanted:
        path = dst / rel
        _make_writable(path)
        _retry(path.unlink)
    # remove directories that are now empty (deepest first)
    for dirpath, _, _ in sorted(os.walk(dst), key=lambda w: -len(w[0])):
        if Path(dirpath) != dst and not any(Path(dirpath).iterdir()):
            Path(dirpath).rmdir()


def read_version_file(package_dir: Path) -> Optional[str]:
    path = package_dir / "_version.py"
    if not path.exists():
        return None
    m = _VERSION_RE.search(path.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def _read(path: Path) -> Optional[str]:
    return path.read_text(encoding="utf-8") if path.exists() else None


def _setup_without_version(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    return re.sub(r"version\s*=\s*[^,\n]+", "version=", text)


# ---------------------------------------------------------------- update / rollback

def check_install(repo_root: Path = REPO_ROOT) -> None:
    """Raises UpdateError if this isn't an install the updater may overwrite."""
    if (repo_root / ".git").exists():
        raise UpdateError(f"{repo_root} is a git checkout. Update it with `git pull` instead.")
    if not (repo_root / "setup.py").is_file() or not (repo_root / "AU2" / "__init__.py").is_file():
        raise UpdateError(f"{repo_root} doesn't look like an AU2 install made by au2_installer.py "
                          "(expected setup.py and AU2/ there). Please reinstall manually.")
    if not os.access(repo_root, os.W_OK):
        raise UpdateError(f"No permission to write to {repo_root}.")


def _find_source_root(extract_dir: Path) -> Path:
    """The archive's top folder (e.g. AU2-1.8.0/) holding setup.py and the AU2 package."""
    candidates = [extract_dir] + [p for p in extract_dir.iterdir() if p.is_dir()]
    for c in candidates:
        if (c / "setup.py").is_file() and (c / "AU2" / "__init__.py").is_file():
            return c
    raise UpdateError("The downloaded archive doesn't contain AU2's source (setup.py and AU2/).")


def download_release_source(tag: str, dest_zip: Path, timeout: float = 120) -> None:
    dest_zip.write_bytes(_http_get(GITHUB_ARCHIVE_URL.format(tag=tag), timeout))


def run_pip(args, cwd: Path) -> None:
    proc = subprocess.run([sys.executable, "-m", "pip", *args], cwd=str(cwd))
    if proc.returncode != 0:
        raise UpdateError(f"pip {' '.join(args)} failed (exit code {proc.returncode}).")


def _install_dependencies(old_reqs: Optional[str], old_setup: Optional[str],
                          repo_root: Path, pip: Callable, windows: bool) -> Optional[str]:
    """
    Calls pip only when something it manages changed. The package itself is installed in editable
    mode, so new code needs no reinstall. Returns a note for the user if they need to do something.

    Re-running `pip install -e` is only needed if setup.py changed (e.g. new entry points), and on
    Windows it must not be done from inside AU2: the running au2.exe is locked, pip fails half-way
    through uninstalling the old version, and the install is left unable to start.
    """
    if _read(repo_root / "requirements.txt") != old_reqs:
        pip(["install", "-r", "requirements.txt"], repo_root)
    if _setup_without_version(_read(repo_root / "setup.py")) != _setup_without_version(old_setup):
        if windows:
            return ("This changes how AU2 is installed: after closing AU2, "
                    "run au2_installer.py again to finish.")
        pip(["install", "--no-deps", "-e", "."], repo_root)
    return None


def _backup(repo_root: Path) -> Path:
    """Copies the current code to <repo_root>/_au2_backup, replacing the previous backup only once
    the new one is complete."""
    backup_dir = repo_root / BACKUP_DIR_NAME
    staging = repo_root / (BACKUP_DIR_NAME + ".partial")
    if staging.exists():
        _rmtree(staging)
    staging.mkdir()
    shutil.copytree(repo_root / "AU2", staging / "AU2", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("setup.py", "requirements.txt"):
        if (repo_root / name).exists():
            shutil.copy2(repo_root / name, staging / name)
    if backup_dir.exists():
        _rmtree(backup_dir)
    os.replace(staging, backup_dir)
    return backup_dir


def _put_in_place(src_root: Path, repo_root: Path) -> None:
    sync_tree(src_root / "AU2", repo_root / "AU2")
    for name in ("setup.py", "requirements.txt"):
        if (src_root / name).exists():
            _copy_file(src_root / name, repo_root / name)


def apply_update(release_info: dict, repo_root: Path = REPO_ROOT,
                 current_version: str = __version__,
                 download: Callable[[str, Path], None] = download_release_source,
                 pip: Callable = run_pip, windows: bool = os.name == "nt") -> str:
    """
    Downloads and installs the release. Returns a message for the user; raises UpdateError if
    it can't. If anything fails after files start being replaced, the old code is restored.
    """
    global RESTART_REQUIRED
    tag = release_info["tag_name"]
    check_install(repo_root)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        zip_path = tmp / "update.zip"
        download(tag, zip_path)
        extract_dir = tmp / "extracted"
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(extract_dir)
        src_root = _find_source_root(extract_dir)

        new_version = read_version_file(src_root / "AU2")
        if new_version is None:
            raise UpdateError(f"Release {tag} has no AU2/_version.py; it predates self-updating.")
        if parse_version(new_version) <= parse_version(current_version):
            raise UpdateError(f"Release {tag} contains version {new_version}, "
                              f"which is not newer than {current_version}.")

        old_reqs = _read(repo_root / "requirements.txt")
        old_setup = _read(repo_root / "setup.py")
        backup_dir = _backup(repo_root)

        try:
            _put_in_place(src_root, repo_root)
            note = _install_dependencies(old_reqs, old_setup, repo_root, pip, windows)
        except Exception as e:
            try:
                _put_in_place(backup_dir, repo_root)
                RESTART_REQUIRED = True
            except Exception as e2:
                raise UpdateError(f"Update failed ({e}) and restoring the backup also failed ({e2}). "
                                  f"Your previous version is saved in {backup_dir}; "
                                  f"copy its contents back into {repo_root}.") from e
            raise UpdateError(f"Update failed and your previous version was restored: {e}") from e

    RESTART_REQUIRED = True
    return (f"Updated AU2 from {current_version} to {new_version}. "
            f"Your previous version is backed up in {backup_dir}."
            + (f" {note}" if note else ""))


def rollback_update(repo_root: Path = REPO_ROOT, pip: Callable = run_pip,
                    windows: bool = os.name == "nt") -> str:
    """Restores the code saved by the last update."""
    global RESTART_REQUIRED
    backup_dir = repo_root / BACKUP_DIR_NAME
    if not (backup_dir / "AU2" / "__init__.py").is_file():
        raise UpdateError("No complete backup found, so there's nothing to roll back to.")
    check_install(repo_root)
    restored_version = read_version_file(backup_dir / "AU2") or "the previous version"
    old_reqs = _read(repo_root / "requirements.txt")
    old_setup = _read(repo_root / "setup.py")
    _put_in_place(backup_dir, repo_root)
    RESTART_REQUIRED = True
    note = _install_dependencies(old_reqs, old_setup, repo_root, pip, windows)
    return f"Rolled back to {restored_version}." + (f" {note}" if note else "")
