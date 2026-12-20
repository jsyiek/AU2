import os
import stat
import zipfile
from pathlib import Path

import pytest

from AU2 import updater
from AU2.updater import UpdateError, apply_update, check_for_update, parse_version, rollback_update

SETUP = "import setuptools\nsetuptools.setup(name='x', version='{v}', entry_points={{}})\n"


def make_install(root: Path, version="1.0.0", reqs="inquirer\n", extra=None) -> Path:
    """A fake au2_installer.py install: <root>/AU2 is the repo root holding setup.py and the package."""
    repo = root / "install" / "AU2"
    pkg = repo / "AU2"
    (pkg / "plugins").mkdir(parents=True)
    (repo / "setup.py").write_text(SETUP.format(v=version))
    (repo / "requirements.txt").write_text(reqs)
    (pkg / "__init__.py").write_text("")
    (pkg / "_version.py").write_text(f'__version__ = "{version}"\n')
    (pkg / "plugins" / "OldPlugin.py").write_text("old = True\n")
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "x.cpython-311.pyc").write_bytes(b"\0")
    for rel, text in (extra or {}).items():
        (pkg / rel).parent.mkdir(parents=True, exist_ok=True)
        (pkg / rel).write_text(text)
    return repo


def make_release_zip(path: Path, version="1.1.0", reqs="inquirer\n", setup_version=None, files=None):
    """Mimics GitHub's tag archive: everything under a single AU2-<version>/ folder."""
    top = f"AU2-{version}/"
    files = files if files is not None else {
        "AU2/__init__.py": "",
        "AU2/_version.py": f'__version__ = "{version}"\n',
        "AU2/plugins/NewPlugin.py": "new = True\n",
        "AU2/frontends/cli.py": "cli = 2\n",
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(top + "setup.py", SETUP.format(v=setup_version or version))
        zf.writestr(top + "requirements.txt", reqs)
        zf.writestr(top + ".github/workflows/release.yml", "")
        for rel, text in files.items():
            zf.writestr(top + rel, text)


@pytest.fixture(autouse=True)
def reset_restart_flag():
    updater.RESTART_REQUIRED = False
    yield
    updater.RESTART_REQUIRED = False


class PipRecorder:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, args, cwd):
        self.calls.append(list(args))
        if self.fail:
            raise UpdateError("pip exploded")


def downloader(tmp_path, **kwargs):
    def download(tag, dest):
        make_release_zip(dest, **kwargs)
    return download


class TestVersions:

    def test_parse_version(self):
        assert parse_version("v1.4.1") == (1, 4, 1)
        assert parse_version("1.5") == (1, 5, 0)
        assert parse_version("v1.7.2-pre1") == (1, 7, 2)
        assert parse_version("v1.10.0") > parse_version("1.9.9")

    def test_check_for_update(self):
        newer = {"tag_name": "v1.8.0"}
        assert check_for_update("1.7.1", fetch=lambda **_: newer) is newer
        assert check_for_update("1.8.0", fetch=lambda **_: newer) is None
        assert check_for_update("1.7.1", fetch=lambda **_: {"tag_name": "v1.8.0", "prerelease": True}) is None

    def test_check_for_update_never_raises(self):
        def offline(**_):
            raise OSError("no network")
        assert check_for_update("1.0.0", fetch=offline) is None


class TestApplyUpdate:

    def test_update_replaces_code_and_keeps_backup(self, tmp_path):
        repo = make_install(tmp_path)
        pip = PipRecorder()
        msg = apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                           download=downloader(tmp_path), pip=pip)

        pkg = repo / "AU2"
        assert "1.1.0" in msg
        assert updater.read_version_file(pkg) == "1.1.0"
        assert (pkg / "plugins" / "NewPlugin.py").read_text() == "new = True\n"
        assert (pkg / "frontends" / "cli.py").exists()
        # files removed upstream are removed (stale plugins would otherwise still be auto-imported)
        assert not (pkg / "plugins" / "OldPlugin.py").exists()
        assert not (pkg / "__pycache__").exists()
        # only the package, setup.py and requirements.txt are taken from the archive
        assert not (repo / ".github").exists()
        assert "version='1.1.0'" in (repo / "setup.py").read_text()
        # backup of the old version
        backup = repo / updater.BACKUP_DIR_NAME
        assert updater.read_version_file(backup / "AU2") == "1.0.0"
        assert (backup / "AU2" / "plugins" / "OldPlugin.py").exists()
        assert not (backup / "AU2" / "__pycache__").exists()
        # nothing pip manages changed (only the version), so pip isn't run
        assert pip.calls == []
        assert updater.RESTART_REQUIRED

    def test_changed_requirements_are_installed(self, tmp_path):
        repo = make_install(tmp_path, reqs="inquirer\n")
        pip = PipRecorder()
        apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                     download=downloader(tmp_path, reqs="inquirer\nmarkdown\n"), pip=pip)
        assert pip.calls == [["install", "-r", "requirements.txt"]]

    def test_changed_setup_reinstalls_package(self, tmp_path):
        repo = make_install(tmp_path)
        (repo / "setup.py").write_text(SETUP.format(v="1.0.0") + "# entry points changed\n")
        pip = PipRecorder()
        msg = apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                           download=downloader(tmp_path), pip=pip, windows=False)
        assert pip.calls == [["install", "--no-deps", "-e", "."]]
        assert "au2_installer" not in msg

    def test_changed_setup_on_windows_asks_for_installer_instead_of_pip(self, tmp_path):
        # pip can't replace the running au2.exe on Windows, and failing half-way breaks the install
        repo = make_install(tmp_path)
        (repo / "setup.py").write_text(SETUP.format(v="1.0.0") + "# entry points changed\n")
        pip = PipRecorder()
        msg = apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                           download=downloader(tmp_path), pip=pip, windows=True)
        assert pip.calls == []
        assert "run au2_installer.py again" in msg
        assert updater.read_version_file(repo / "AU2") == "1.1.0"

    def test_pip_failure_restores_previous_version(self, tmp_path):
        repo = make_install(tmp_path)
        with pytest.raises(UpdateError, match="previous version was restored"):
            apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                         download=downloader(tmp_path, reqs="something-new\n"), pip=PipRecorder(fail=True))
        pkg = repo / "AU2"
        assert updater.read_version_file(pkg) == "1.0.0"
        assert (pkg / "plugins" / "OldPlugin.py").exists()
        assert not (pkg / "plugins" / "NewPlugin.py").exists()
        assert (repo / "requirements.txt").read_text() == "inquirer\n"

    def test_refuses_git_checkout(self, tmp_path):
        repo = make_install(tmp_path)
        (repo / ".git").mkdir()
        with pytest.raises(UpdateError, match="git pull"):
            apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                         download=downloader(tmp_path), pip=PipRecorder())
        assert updater.read_version_file(repo / "AU2") == "1.0.0"

    def test_refuses_non_install(self, tmp_path):
        with pytest.raises(UpdateError, match="doesn't look like an AU2 install"):
            apply_update({"tag_name": "v1.1.0"}, repo_root=tmp_path, current_version="1.0.0",
                         download=downloader(tmp_path), pip=PipRecorder())

    def test_refuses_archive_that_is_not_newer(self, tmp_path):
        repo = make_install(tmp_path, version="1.1.0")
        with pytest.raises(UpdateError, match="not newer"):
            apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.1.0",
                         download=downloader(tmp_path, version="1.1.0"), pip=PipRecorder())
        assert not (repo / updater.BACKUP_DIR_NAME).exists()

    def test_refuses_release_without_version_file(self, tmp_path):
        repo = make_install(tmp_path)
        with pytest.raises(UpdateError, match="predates"):
            apply_update({"tag_name": "v1.7.1"}, repo_root=repo, current_version="1.0.0",
                         download=downloader(tmp_path, files={"AU2/__init__.py": ""}), pip=PipRecorder())
        assert updater.read_version_file(repo / "AU2") == "1.0.0"

    def test_overwrites_read_only_files(self, tmp_path):
        repo = make_install(tmp_path, extra={"frontends/cli.py": "cli = 1\n"})
        cli = repo / "AU2" / "frontends" / "cli.py"
        os.chmod(cli, stat.S_IREAD)
        apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                     download=downloader(tmp_path), pip=PipRecorder())
        assert cli.read_text() == "cli = 2\n"

    def test_works_with_cwd_inside_package(self, tmp_path, monkeypatch):
        # a rename-based swap fails on Windows when the process's cwd is inside the folder
        repo = make_install(tmp_path)
        monkeypatch.chdir(repo / "AU2" / "plugins")
        apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                     download=downloader(tmp_path), pip=PipRecorder())
        assert updater.read_version_file(repo / "AU2") == "1.1.0"


class TestRollback:

    def test_rollback_restores_backup(self, tmp_path):
        repo = make_install(tmp_path, reqs="inquirer\n")
        apply_update({"tag_name": "v1.1.0"}, repo_root=repo, current_version="1.0.0",
                     download=downloader(tmp_path, reqs="inquirer\nmarkdown\n"), pip=PipRecorder())
        updater.RESTART_REQUIRED = False
        pip = PipRecorder()

        msg = rollback_update(repo_root=repo, pip=pip)

        pkg = repo / "AU2"
        assert "1.0.0" in msg
        assert updater.read_version_file(pkg) == "1.0.0"
        assert (pkg / "plugins" / "OldPlugin.py").exists()
        assert not (pkg / "plugins" / "NewPlugin.py").exists()
        assert (repo / "requirements.txt").read_text() == "inquirer\n"
        assert pip.calls == [["install", "-r", "requirements.txt"]]
        assert updater.RESTART_REQUIRED

    def test_rollback_without_backup(self, tmp_path):
        repo = make_install(tmp_path)
        with pytest.raises(UpdateError, match="No complete backup"):
            rollback_update(repo_root=repo, pip=PipRecorder())


class TestLocalReleaseOverride:

    def test_file_urls_work_for_testing_unpublished_releases(self, tmp_path, monkeypatch):
        # AU2_UPDATE_API_URL / AU2_UPDATE_ARCHIVE_URL may point at local files
        (tmp_path / "latest.json").write_text('{"tag_name": "v1.1.0", "body": "test"}')
        make_release_zip(tmp_path / "v1.1.0.zip")
        monkeypatch.setattr(updater, "GITHUB_API_URL", (tmp_path / "latest.json").as_uri())
        monkeypatch.setattr(updater, "GITHUB_ARCHIVE_URL", (tmp_path / "x.zip").as_uri().replace("x.zip", "{tag}.zip"))
        repo = make_install(tmp_path)

        release = check_for_update("1.0.0")
        assert release["tag_name"] == "v1.1.0"
        apply_update(release, repo_root=repo, current_version="1.0.0", pip=PipRecorder())
        assert updater.read_version_file(repo / "AU2") == "1.1.0"
