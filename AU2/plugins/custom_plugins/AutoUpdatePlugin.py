from typing import List, Optional

from AU2 import updater
from AU2._version import __version__
from AU2.html_components import HTMLComponent
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.Label import Label
from AU2.plugins.AbstractPlugin import AbstractPlugin, Export
from AU2.plugins.CorePlugin import registered_plugin


@registered_plugin
class AutoUpdatePlugin(AbstractPlugin):
    """Lets umpires update AU2 to the latest GitHub release (and roll back) from the menu."""

    def __init__(self):
        super().__init__("AutoUpdatePlugin")
        self._pending_update: Optional[dict] = None

        self.exports = [
            Export(
                identifier="auto_update_check",
                display_name="Check for updates",
                ask=self.ask_check_update,
                answer=self.answer_check_update,
            ),
            Export(
                identifier="auto_update_rollback",
                display_name="Rollback last update",
                ask=self.ask_rollback,
                answer=self.answer_rollback,
            ),
        ]

    def ask_check_update(self) -> List[HTMLComponent]:
        components: List[HTMLComponent] = [Label(f"Current version: {__version__}")]

        try:
            release = updater.fetch_latest_release()
        except Exception as e:
            self._pending_update = None
            components.append(Label(f"Couldn't reach GitHub to check for updates ({e})."))
            return components

        update = updater.check_for_update(__version__, fetch=lambda **_: release)
        if update is None:
            self._pending_update = None
            components.append(Label(f"You are up to date (latest release: {release.get('tag_name', '?')})."))
            return components

        try:
            updater.check_install()
        except updater.UpdateError as e:
            self._pending_update = None
            components.append(Label(f"AU2 {update['tag_name'].lstrip('v')} is available, "
                                    f"but this copy can't update itself: {e}"))
            return components

        tag = update["tag_name"].lstrip("v")
        components.append(Label(f"New version available: {tag}"))
        body = (update.get("body") or "").strip()
        if body:
            components.append(Label(f"Release notes:\n{body}"))
        components.append(Checkbox(
            identifier="auto_update_confirm",
            title=f"Update to {tag}? (your databases are not affected)",
            checked=False,
        ))
        self._pending_update = update
        return components

    def answer_check_update(self, htmlResponse) -> List[HTMLComponent]:
        if self._pending_update is None:
            return [Label("[UPDATE] No update to apply.")]
        if not htmlResponse.get("auto_update_confirm", False):
            return [Label("[UPDATE] Update cancelled.")]

        update, self._pending_update = self._pending_update, None
        try:
            result = updater.apply_update(update)
        except Exception as e:
            result = f"Error: {e}"
        return [Label(f"[UPDATE] {result}")]

    def ask_rollback(self) -> List[HTMLComponent]:
        backup_dir = updater.REPO_ROOT / updater.BACKUP_DIR_NAME
        if not (backup_dir / "AU2" / "__init__.py").is_file():
            return [Label("[UPDATE] No backup found. Nothing to roll back to.")]

        version = updater.read_version_file(backup_dir / "AU2")
        return [
            Label(f"A backup of {'version ' + version if version else 'the previous version'} "
                  f"exists at: {backup_dir}"),
            Checkbox(
                identifier="auto_update_rollback_confirm",
                title=f"Restore it (you have {__version__})?",
                checked=False,
            ),
        ]

    def answer_rollback(self, htmlResponse) -> List[HTMLComponent]:
        if not htmlResponse.get("auto_update_rollback_confirm", False):
            return [Label("[UPDATE] Rollback cancelled.")]

        try:
            result = updater.rollback_update()
        except Exception as e:
            result = f"Error during rollback: {e}"
        return [Label(f"[UPDATE] {result}")]
