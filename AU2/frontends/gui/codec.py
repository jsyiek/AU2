"""
Translation between AU2's `HTMLComponent`s and the JSON spoken by the GUI's browser page.

`FormCodec` takes the components produced by an `Export`'s `ask` function (after `prepare_components`) and:

* `specs()` describes each component as a plain JSON-serialisable dict for the browser to render;
* `decode(values)` turns the JSON values the browser sends back into exactly the `htmlResponse` dictionary the CLI
  (`inquirer_cli.render`) would have produced, so plugins cannot tell which frontend they are talking to.

Choices are always sent to the browser as *labels* and returned as *indices*, so arbitrary Python values (tuples,
`ConfigExport` objects, ...) never have to cross the wire.

Adding a new component type means adding one `_spec_*` / `_decode_*` pair here and one renderer in static/app.js.
"""
import datetime
import html
import json
import random
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from AU2 import TIMEZONE
from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.html_components import HTMLComponent
from AU2.html_components.HiddenComponent import HiddenComponent
from AU2.html_components.component_utils import is_valid_html
from AU2.html_components.DependentComponents.AssassinDependentCrimeEntry import AssassinDependentCrimeEntry
from AU2.html_components.DependentComponents.AssassinDependentFloatEntry import AssassinDependentFloatEntry
from AU2.html_components.DependentComponents.AssassinDependentInputWithDropdown import \
    AssassinDependentInputWithDropDown
from AU2.html_components.DependentComponents.AssassinDependentIntegerEntry import AssassinDependentIntegerEntry
from AU2.html_components.DependentComponents.AssassinDependentKillEntry import AssassinDependentKillEntry
from AU2.html_components.DependentComponents.AssassinDependentReportEntry import AssassinDependentReportEntry
from AU2.html_components.DependentComponents.AssassinDependentSelector import AssassinDependentSelector
from AU2.html_components.DependentComponents.AssassinDependentTextEntry import AssassinDependentTextEntry
from AU2.html_components.DependentComponents.AssassinDependentTransferEntry import AssassinDependentTransferEntry
from AU2.html_components.DependentComponents.AssassinPseudonymPair import AssassinPseudonymPair
from AU2.html_components.DependentComponents.KillDependentSelector import KillDependentSelector
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.html_components.MetaComponents.Searchable import Searchable
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.DatetimeEntry import DatetimeEntry
from AU2.html_components.SimpleComponents.DefaultNamedSmallTextbox import DefaultNamedSmallTextbox
from AU2.html_components.SimpleComponents.EmailSelector import EmailSelector
from AU2.html_components.SimpleComponents.FloatEntry import FloatEntry
from AU2.html_components.SimpleComponents.HtmlEntry import HtmlEntry
from AU2.html_components.SimpleComponents.InputWithDropDown import InputWithDropDown
from AU2.html_components.SimpleComponents.IntegerEntry import IntegerEntry
from AU2.html_components.SimpleComponents.Label import Label
from AU2.html_components.SimpleComponents.LargeTextEntry import LargeTextEntry
from AU2.html_components.SimpleComponents.NamedSmallTextbox import NamedSmallTextbox
from AU2.html_components.SimpleComponents.OptionalDatetimeEntry import OptionalDatetimeEntry
from AU2.html_components.SimpleComponents.OptionalIntegerEntry import OptionalIntegerEntry
from AU2.html_components.SimpleComponents.PathEntry import PathEntry
from AU2.html_components.SimpleComponents.SelectorList import SelectorList
from AU2.html_components.SimpleComponents.Table import Table
from AU2.html_components.SpecialComponents.ConfigOptionsList import ConfigOptionsList
from AU2.html_components.SpecialComponents.DigitsChallenge import DigitsChallenge
from AU2.html_components.SpecialComponents.EditablePseudonymList import EditablePseudonymList, ListUpdates, \
    PseudonymData
from AU2.html_components.SpecialComponents.TeamsEditor import TeamsEditor
from AU2.plugins.AbstractPlugin import DangerousConfigExport
from AU2.plugins.util.date_utils import DATETIME_FORMAT, get_now_dt

EMAIL_MODES = ["UPDATES ONLY", "ALL", "ALL ALIVE", "ALL CITY WATCH", "MANUAL SELECTION"]


class InputError(Exception):
    """Raised while decoding when the user's input for one component is invalid."""

    def __init__(self, key: str, message: str):
        super().__init__(message)
        self.key = key
        self.message = message


def normalise_choices(options: Sequence[Any]) -> List[Tuple[str, Any]]:
    """Choices may be plain values or (label, value) pairs, as with inquirer. Returns (label, value) pairs."""
    out = []
    for o in options:
        if isinstance(o, tuple) and len(o) == 2:
            out.append((str(o[0]), o[1]))
        else:
            out.append((str(o), o))
    return out


def _index_of(choices: List[Tuple[str, Any]], wanted: Any) -> int:
    """Index of the choice whose value (or, failing that, label) equals `wanted`; -1 if none."""
    if wanted is None:
        return -1
    for i, (_, value) in enumerate(choices):
        try:
            if value == wanted:
                return i
        except Exception:
            continue
    for i, (label, _) in enumerate(choices):
        if label == wanted:
            return i
    return -1


def format_dt(dt: Optional[datetime.datetime]) -> str:
    return dt.strftime(DATETIME_FORMAT) if dt else ""


def parse_dt(text: str, optional: bool) -> Optional[datetime.datetime]:
    """Parses a datetime exactly as the CLI does. Raises ValueError with a helpful message."""
    text = (text or "").strip().replace("T", " ")
    if text == "":
        if optional:
            return None
        raise ValueError("A date and time is required.")
    try:
        return datetime.datetime.strptime(text, DATETIME_FORMAT).astimezone(TIMEZONE)
    except ValueError:
        raise ValueError("Expected a date and time in the form YYYY-MM-DD HH:MM.")


def _parse_number(raw: Any, cast: Callable[[str], Any], optional: bool, what: str):
    text = "" if raw is None else str(raw).strip()
    if text == "":
        if optional:
            return None
        raise ValueError(f"{what} is required.")
    try:
        return cast(text)
    except ValueError:
        raise ValueError(f"Expected {what.lower()}.")


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return None


def _assassin_label(identifier: str) -> str:
    try:
        return ASSASSINS_DATABASE.get(identifier).snapshot()
    except Exception:
        return identifier


def flatten(components: Sequence[HTMLComponent]) -> Iterator[HTMLComponent]:
    """Dependencies only fix ordering, which `prepare_components` has done; the GUI renders them in place."""
    for c in components:
        if isinstance(c, Dependency):
            yield from flatten(c.htmlComponents)
        else:
            yield c


class FormCodec:
    def __init__(self, components: Sequence[HTMLComponent]):
        self.components: List[HTMLComponent] = list(flatten(components))
        self.keys: List[str] = [f"c{i}" for i in range(len(self.components))]
        # per-component server-side state that must not be trusted to the browser (e.g. challenge digits)
        self._private: Dict[str, Any] = {}
        self._specs = [self._spec(key, c) for key, c in zip(self.keys, self.components)]

    # ------------------------------------------------------------------ specs
    def specs(self) -> List[dict]:
        return self._specs

    def _spec(self, key: str, c: HTMLComponent) -> dict:
        searchable = False
        search_title = ""
        if isinstance(c, Searchable):
            searchable, search_title = True, c.title
            c = c.component
        spec = self._spec_inner(key, c)
        spec["key"] = key
        spec["id"] = getattr(c, "identifier", "")
        if searchable:
            spec["searchable"] = True
            spec["search_title"] = search_title
        return spec

    def _spec_inner(self, key: str, c: HTMLComponent) -> dict:
        # --- order matters where classes inherit from each other (none currently do, but keep specific first)
        if isinstance(c, HiddenComponent):
            # sent only so that dependent components in the browser can read it; decoding uses the server's copy
            return {"kind": "hidden", "value": _jsonable(c.default)}
        if isinstance(c, Label):
            return {"kind": "label", "text": str(c.title)}
        if isinstance(c, Table):
            return {"kind": "table", "headings": [str(h) for h in c.headings],
                    "rows": [[("" if d is None else str(d)) for d in r] for r in c.rows]}
        if isinstance(c, Checkbox):
            return {"kind": "checkbox", "title": c.title, "value": bool(c.checked), "locked": bool(c.force_default)}
        if isinstance(c, DatetimeEntry):
            return {"kind": "datetime", "title": c.title, "value": format_dt(c.default), "optional": False}
        if isinstance(c, OptionalDatetimeEntry):
            return {"kind": "datetime", "title": c.title, "value": format_dt(c.default), "optional": True}
        if isinstance(c, IntegerEntry):
            return {"kind": "number", "title": c.title, "value": "" if c.default is None else str(c.default),
                    "integer": True, "optional": False}
        if isinstance(c, OptionalIntegerEntry):
            return {"kind": "number", "title": c.title, "value": "" if c.default in (None, "") else str(c.default),
                    "integer": True, "optional": True}
        if isinstance(c, FloatEntry):
            return {"kind": "number", "title": c.title, "value": "" if c.default is None else str(c.default),
                    "integer": False, "optional": bool(c.optional)}
        if isinstance(c, PathEntry):
            return {"kind": "text", "title": c.title, "value": c.default or "", "input_type": "text",
                    "hint": "Full path to a file on this computer"}
        if isinstance(c, NamedSmallTextbox):
            return {"kind": "text", "title": c.title, "value": "", "input_type": c.type_}
        if isinstance(c, DefaultNamedSmallTextbox):
            return {"kind": "text", "title": c.title, "value": c.default or "", "input_type": c.type_}
        if isinstance(c, LargeTextEntry):
            return {"kind": "textarea", "title": c.title, "value": c.default or ""}
        if isinstance(c, HtmlEntry):
            return {"kind": "text" if c.short else "textarea", "title": c.title, "value": c.default or "",
                    "input_type": "text", "html": True, "soft": bool(c.soft)}
        if isinstance(c, InputWithDropDown):
            choices = normalise_choices(c.options)
            return {"kind": "select", "title": c.title, "options": [l for l, _ in choices],
                    "selected": _index_of(choices, c.selected)}
        if isinstance(c, SelectorList):
            choices = normalise_choices(c.options)
            selected = sorted({i for d in (c.defaults or [])
                               for i in [_index_of(choices, d[1] if isinstance(d, tuple) else d)] if i >= 0})
            return {"kind": "multiselect", "title": html.unescape(c.title), "options": [l for l, _ in choices],
                    "selected": selected}
        if isinstance(c, EmailSelector):
            return {"kind": "email", "title": "Which assassins would you like to email? (All options exclude hidden "
                                              "assassins)",
                    "modes": EMAIL_MODES, "assassins": list(c.assassins),
                    "counts": {"ALL": len(c.assassins), "ALL ALIVE": len(c.alive_assassins),
                               "ALL CITY WATCH": len(c.city_watch_assassins)}}
        if isinstance(c, ConfigOptionsList):
            options = []
            digits = {}
            for i, opt in enumerate(c.config_options):
                danger = opt.danger_explanation() if isinstance(opt, DangerousConfigExport) else ""
                entry = {"label": opt.display_name, "danger": danger or ""}
                if danger:
                    digits[i] = str(random.randint(0, 1000000))
                    entry["digits"] = digits[i]
                options.append(entry)
            self._private[key] = digits
            return {"kind": "config", "title": c.title, "options": options}
        if isinstance(c, DigitsChallenge):
            digits = str(random.randint(0, 1000000))
            self._private[key] = digits
            return {"kind": "digits", "title": c.title.format(digits=digits)}
        if isinstance(c, EditablePseudonymList):
            return {"kind": "pseudonyms", "title": html.unescape(c.title),
                    "entries": [{"index": i, "text": v.text, "valid_from": format_dt(v.valid_from)}
                                for i, v in enumerate(c.values) if v.text],
                    "now": format_dt(get_now_dt())}
        if isinstance(c, TeamsEditor):
            return {"kind": "teams", "title": html.unescape(c.title), "assassins": list(c.assassins),
                    "teams": [list(t) for t in c.values]}
        if isinstance(c, AssassinPseudonymPair):
            listed = {a[0]: list(a[1]) for a in c.assassins}
            names = sorted(set(listed) | set((c.default or {}).keys()))
            entries = []
            for name in names:
                pseudonyms = [{"index": i, "text": p} for i, p in enumerate(listed.get(name, [])) if p]
                entries.append({"id": name, "pseudonyms": pseudonyms,
                                "default": (c.default or {}).get(name, pseudonyms[-1]["index"] if pseudonyms else 0)})
            return {"kind": "pseudonym_pair", "title": c.title or "Choose which assassins are in this event",
                    "assassins": entries, "selected": dict(c.default or {})}
        if isinstance(c, AssassinDependentReportEntry):
            people = {}
            for ident, pseudonyms in c.assassins:
                try:
                    model = ASSASSINS_DATABASE.get(ident)
                    label, secret, real = model.snapshot(), model._secret_id, model.real_name
                except Exception:
                    label, secret, real = ident, "", ident
                people[ident] = {"label": label, "secret_id": secret, "real_name": real,
                                 "pseudonyms": [{"index": i, "text": p} for i, p in enumerate(pseudonyms) if p]}
            return {"kind": "reports", "title": c.title, "depends_on": c.pseudonym_list_identifier,
                    "people": people,
                    "reports": [{"author": a, "pseudonym": p, "text": t} for (a, p, t) in (c.default or [])]}
        if isinstance(c, AssassinDependentKillEntry):
            return {"kind": "kills", "title": c.title or "Select kills", "depends_on": c.assassins_list_identifier,
                    "selected": [list(k) for k in (c.default or [])]}
        if isinstance(c, AssassinDependentTransferEntry):
            default = [tuple(t) for t in (c.default or [])]
            return {"kind": "transfer", "title": c.title, "depends_on": c.assassins_list_identifier,
                    "item": c.transfer_item_name,
                    "gainers": sorted({g for _, g in default if g}), "losers": sorted({l for l, _ in default if l})}
        if isinstance(c, KillDependentSelector):
            return {"kind": "kill_select", "title": c.title, "depends_on": c.kills_identifier,
                    "selected": [list(k) for k in (c.default or [])]}
        if isinstance(c, AssassinDependentCrimeEntry):
            return {"kind": "crimes", "title": c.title, "depends_on": c.pseudonym_list_identifier,
                    "kills_from": c.kill_entry_identifier,
                    "graph": {k: list(v) for k, v in (c.targeting_graph or {}).items()},
                    "values": {k: {"duration": str(v[0]), "crime": v[1], "redemption": v[2]}
                               for k, v in (c.default or {}).items()}}
        if isinstance(c, AssassinDependentSelector):
            return {"kind": "assassin_select", "title": c.title, "depends_on": c.pseudonym_list_identifier,
                    "selected": list(c.default or [])}
        if isinstance(c, AssassinDependentFloatEntry):
            return self._per_assassin(c, "float", {k: str(v) for k, v in (c.default or {}).items()})
        if isinstance(c, AssassinDependentIntegerEntry):
            spec = self._per_assassin(c, "int", {k: str(v) for k, v in (c.default or {}).items() if v is not None})
            spec["global_default"] = "" if c.global_default is None else str(c.global_default)
            return spec
        if isinstance(c, AssassinDependentTextEntry):
            return self._per_assassin(c, "text", dict(c.default or {}))
        if isinstance(c, AssassinDependentInputWithDropDown):
            choices = normalise_choices(c.options)
            spec = self._per_assassin(c, "select", {k: _index_of(choices, v) for k, v in (c.default or {}).items()})
            spec["options"] = [l for l, _ in choices]
            return spec
        raise TypeError(f"The GUI does not know how to display a {type(c).__name__} component. "
                        f"Add support for it in AU2/frontends/gui/codec.py and static/app.js.")

    @staticmethod
    def _per_assassin(c, input_type: str, values: dict) -> dict:
        return {"kind": "per_assassin", "title": c.title, "depends_on": c.pseudonym_list_identifier,
                "input": input_type, "values": values, "global_default": ""}

    # ----------------------------------------------------------------- decode
    def decode(self, values: Dict[str, Any]) -> Dict[str, Any]:
        """
        Builds the htmlResponse dict. `values` maps component keys to the browser's values.
        Raises a list of InputErrors (as `FormErrors`) if any input is invalid.
        """
        response: Dict[str, Any] = {}
        errors: List[InputError] = []
        for key, c in zip(self.keys, self.components):
            inner = c.component if isinstance(c, Searchable) else c
            try:
                response.update(self._decode(key, inner, values.get(key), response))
            except InputError as e:
                errors.append(e)
            except (ValueError, TypeError, KeyError, IndexError) as e:
                errors.append(InputError(key, str(e) or "Invalid input."))
        if errors:
            raise FormErrors(errors)
        return response

    def _decode(self, key: str, c: HTMLComponent, v: Any, ctx: Dict[str, Any]) -> Dict[str, Any]:
        ident = getattr(c, "identifier", None)
        if isinstance(c, HiddenComponent):
            return {ident: c.default}
        if isinstance(c, (Label, Table)):
            return {}
        if isinstance(c, Checkbox):
            return {ident: bool(c.checked) if c.force_default else bool(v)}
        if isinstance(c, (DatetimeEntry, OptionalDatetimeEntry)):
            return {ident: parse_dt(v, optional=isinstance(c, OptionalDatetimeEntry))}
        if isinstance(c, IntegerEntry):
            return {ident: _parse_number(v, int, False, "A whole number")}
        if isinstance(c, OptionalIntegerEntry):
            return {ident: _parse_number(v, int, True, "A whole number")}
        if isinstance(c, FloatEntry):
            return {ident: _parse_number(v, float, bool(c.optional), "A number")}
        if isinstance(c, (PathEntry, NamedSmallTextbox, DefaultNamedSmallTextbox, LargeTextEntry)):
            return {ident: "" if v is None else str(v)}
        if isinstance(c, HtmlEntry):
            text = "" if v is None else str(v)
            if not is_valid_html(text, soft=bool(c.soft)):
                raise InputError(key, "Invalid HTML: check that every tag is closed and properly nested.")
            return {ident: text}
        if isinstance(c, InputWithDropDown):
            choices = normalise_choices(c.options)
            if not choices:
                return {ident: None}
            return {ident: choices[self._index(v, len(choices))][1]}
        if isinstance(c, SelectorList):
            choices = normalise_choices(c.options)
            return {ident: [choices[self._index(i, len(choices))][1] for i in (v or [])]}
        if isinstance(c, EmailSelector):
            v = v or {}
            mode = v.get("mode", "UPDATES ONLY")
            if mode == "ALL":
                return {ident: c.assassins}
            if mode == "ALL ALIVE":
                return {ident: c.alive_assassins}
            if mode == "ALL CITY WATCH":
                return {ident: c.city_watch_assassins}
            if mode == "UPDATES ONLY":
                return {ident: ["UPDATES ONLY"]}
            if mode == "MANUAL SELECTION":
                allowed = set(c.assassins)
                return {ident: [a for a in v.get("manual", []) if a in allowed]}
            raise InputError(key, "Choose who to email.")
        if isinstance(c, ConfigOptionsList):
            v = v or {}
            index = self._index(v.get("index"), len(c.config_options))
            expected = self._private.get(key, {}).get(index)
            if expected is not None and str(v.get("digits", "")).strip() != expected:
                raise InputError(key, f"Type {expected} to confirm you want to change this option.")
            return {ident: c.config_options[index]}
        if isinstance(c, DigitsChallenge):
            if str(v or "").strip() != self._private.get(key):
                raise InputError(key, "The digits you typed don't match.")
            return {ident: True}
        if isinstance(c, EditablePseudonymList):
            return {ident: self._decode_pseudonyms(key, c, v or {})}
        if isinstance(c, TeamsEditor):
            allowed = set(c.assassins)
            teams = [[a for a in team if a in allowed] for team in (v or [])]
            return {ident: [t for t in teams if t]}
        if isinstance(c, AssassinPseudonymPair):
            listed = {a[0]: list(a[1]) for a in c.assassins}
            out = {}
            for name, index in (v or {}).items():
                if name not in listed and name not in (c.default or {}):
                    raise InputError(key, f"Unknown assassin: {name}")
                index = int(index)
                pseudonyms = listed.get(name)
                if pseudonyms is not None and not (0 <= index < len(pseudonyms) and pseudonyms[index]):
                    raise InputError(key, f"Choose a pseudonym for {name}.")
                out[name] = index
            return {ident: out}
        if isinstance(c, AssassinDependentReportEntry):
            mapping = ctx.get(c.pseudonym_list_identifier) or {}
            known = {a for a, _ in c.assassins}
            reports = []
            for r in v or []:
                author = r.get("author")
                if author not in known:
                    raise InputError(key, "Every report needs an author from this event.")
                text = str(r.get("text", ""))
                if not is_valid_html(text, soft=True):
                    raise InputError(key, f"Invalid HTML in the report by {_assassin_label(author)}.")
                pseudonym = r.get("pseudonym")
                # "(Auto)" means: whichever pseudonym the author has in this event, as in the CLI
                pseudonym = int(pseudonym) if pseudonym not in (None, "") else mapping.get(author)
                reports.append((author, pseudonym, text))
            return {ident: reports}
        if isinstance(c, AssassinDependentKillEntry):
            present = list(ctx.get(c.assassins_list_identifier) or {})
            if not present:
                return {ident: []}
            if len(present) <= 1:
                return {ident: tuple()}
            return {ident: tuple((a, b) for a, b in (v or []) if a != b and a in present and b in present)}
        if isinstance(c, AssassinDependentTransferEntry):
            present = set(ctx.get(c.assassins_list_identifier) or {})
            if not present:
                return {ident: []}
            v = v or {}
            return {ident: [(None, g) for g in v.get("gainers", []) if g in present]
                           + [(l, None) for l in v.get("losers", []) if l in present]}
        if isinstance(c, KillDependentSelector):
            kills = {tuple(k) for k in (ctx.get(c.kills_identifier) or [])}
            if not kills:
                return {ident: []}
            return {ident: tuple(tuple(k) for k in (v or []) if tuple(k) in kills)}
        if isinstance(c, AssassinDependentCrimeEntry):
            present = set(ctx.get(c.pseudonym_list_identifier) or {})
            if not present:
                return {ident: {}}
            out = {}
            for name, entry in (v or {}).items():
                if name not in present:
                    continue
                try:
                    duration = int(str(entry.get("duration", "")).strip())
                except ValueError:
                    raise InputError(key, f"Wanted duration for {name} must be a whole number of days.")
                if duration >= 0:
                    wanted = duration > 0
                    out[name] = (duration, entry.get("crime", "") if wanted else "",
                                 entry.get("redemption", "") if wanted else "")
            return {ident: out}
        if isinstance(c, AssassinDependentSelector):
            present = ctx.get(c.pseudonym_list_identifier) or {}
            if not present:
                return {ident: []}
            return {ident: [a for a in (v or []) if a in present]}
        if isinstance(c, (AssassinDependentFloatEntry, AssassinDependentIntegerEntry, AssassinDependentTextEntry,
                          AssassinDependentInputWithDropDown)):
            present = ctx.get(c.pseudonym_list_identifier) or {}
            out = {}
            for name, raw in (v or {}).items():
                if name not in present:
                    continue
                if isinstance(c, AssassinDependentFloatEntry):
                    out[name] = _parse_number(raw, float, False, f"A number for {name}")
                elif isinstance(c, AssassinDependentIntegerEntry):
                    out[name] = _parse_number(raw, int, False, f"A whole number for {name}")
                elif isinstance(c, AssassinDependentTextEntry):
                    out[name] = "" if raw is None else str(raw)
                else:
                    choices = normalise_choices(c.options)
                    out[name] = choices[self._index(raw, len(choices))][1]
            return {ident: out}
        raise TypeError(f"Cannot decode {type(c).__name__}")

    @staticmethod
    def _index(raw: Any, n: int) -> int:
        try:
            i = int(raw)
        except (TypeError, ValueError):
            raise ValueError("Please choose an option.")
        if not 0 <= i < n:
            raise ValueError("Please choose an option.")
        return i

    def _decode_pseudonyms(self, key: str, c: EditablePseudonymList, v: dict) -> ListUpdates:
        old = c.values
        edited, new_values, deleted = {}, [], set()
        for entry in v.get("existing", []):
            i = int(entry["index"])
            if not 0 <= i < len(old) or not old[i].text:
                continue
            if entry.get("deleted"):
                if i == 0:
                    raise InputError(key, "The initial pseudonym can't be deleted.")
                deleted.add(i)
                continue
            text = str(entry.get("text", ""))
            if not text.strip():
                raise InputError(key, "Pseudonyms can't be blank (use Delete to remove one).")
            if not is_valid_html(text, soft=True):
                raise InputError(key, f"Invalid HTML in pseudonym: {text}")
            raw_dt = str(entry.get("valid_from", "")).strip().replace("T", " ")
            if text == old[i].text and (i == 0 or raw_dt == format_dt(old[i].valid_from)):
                continue  # untouched: leave it alone entirely
            # the initial pseudonym is always valid forever
            valid_from = old[i].valid_from if i == 0 else parse_dt(raw_dt, optional=True)
            if text != old[i].text or valid_from != old[i].valid_from:
                edited[i] = PseudonymData(text, valid_from)
        for entry in v.get("new", []):
            text = str(entry.get("text", ""))
            if not text.strip():
                continue
            if not is_valid_html(text, soft=True):
                raise InputError(key, f"Invalid HTML in pseudonym: {text}")
            new_values.append(PseudonymData(text, parse_dt(entry.get("valid_from", ""), optional=True)))
        return ListUpdates(edited, new_values, deleted)


class FormErrors(Exception):
    def __init__(self, errors: List[InputError]):
        super().__init__("; ".join(e.message for e in errors))
        self.errors = errors

    def as_dict(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for e in self.errors:
            out[e.key] = (out[e.key] + " " + e.message) if e.key in out else e.message
        return out
