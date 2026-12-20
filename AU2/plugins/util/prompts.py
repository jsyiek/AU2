"""
Frontend-neutral interactive prompts.

Almost all user interaction in AU2 goes through the declarative `Export` / `HTMLComponent` contract: a plugin returns
components from an `ask` function, the frontend renders them, and the answers are handed to an `answer` function.

A small amount of backend code needs to ask the user something *synchronously*, in the middle of running (e.g. the
SRCF plugin asking for login details, or whether to download newer databases). That code must not talk to a specific
UI library directly, otherwise it only works in one frontend. Instead it should call the functions in this module,
which delegate to whichever frontend is currently active.

Each function returns `None` if the user cancelled the prompt.

Frontends register a handler with `set_prompt_handler`. If no handler is registered, a terminal (inquirer) handler is
used, which reproduces the behaviour the CLI has always had.
"""
from typing import List, Optional, Protocol, Sequence


class PromptHandler(Protocol):
    def text(self, message: str, default: str = "") -> Optional[str]: ...

    def password(self, message: str) -> Optional[str]: ...

    def confirm(self, message: str, default: bool = False) -> Optional[bool]: ...

    def choose(self, message: str, choices: Sequence[str], default: Optional[str] = None) -> Optional[str]: ...


class InquirerPromptHandler:
    """Asks questions in the terminal. Used by the CLI frontend (and as the fallback)."""

    @staticmethod
    def _ask(question) -> Optional[dict]:
        import inquirer  # imported lazily so that non-terminal frontends never need a working terminal
        return inquirer.prompt([question])

    def text(self, message: str, default: str = "") -> Optional[str]:
        import inquirer
        a = self._ask(inquirer.Text("q", message=message, default=default))
        return None if a is None else a["q"]

    def password(self, message: str) -> Optional[str]:
        import inquirer
        a = self._ask(inquirer.Password("q", message=message))
        return None if a is None else a["q"]

    def confirm(self, message: str, default: bool = False) -> Optional[bool]:
        import inquirer
        a = self._ask(inquirer.Confirm("q", message=message, default=default))
        return None if a is None else a["q"]

    def choose(self, message: str, choices: Sequence[str], default: Optional[str] = None) -> Optional[str]:
        import inquirer
        a = self._ask(inquirer.List("q", message=message, choices=list(choices), default=default))
        return None if a is None else a["q"]


_handler: PromptHandler = InquirerPromptHandler()


def set_prompt_handler(handler: PromptHandler) -> None:
    """Registers the handler used by all subsequent prompts. Called by frontends at start-up."""
    global _handler
    _handler = handler


def get_prompt_handler() -> PromptHandler:
    return _handler


def prompt_text(message: str, default: str = "") -> Optional[str]:
    return _handler.text(message, default)


def prompt_password(message: str) -> Optional[str]:
    return _handler.password(message)


def prompt_confirm(message: str, default: bool = False) -> Optional[bool]:
    return _handler.confirm(message, default)


def prompt_choose(message: str, choices: List[str], default: Optional[str] = None) -> Optional[str]:
    return _handler.choose(message, choices, default)
