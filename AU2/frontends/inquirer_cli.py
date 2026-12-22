# -*- coding: utf-8 -*-
import copy
import datetime
import itertools
import random
import tabulate
from typing import Any, Dict, List, Optional, Sequence, Tuple

from typing import Any, Dict, List, Optional, Tuple

import editor
import html5lib
import inquirer
import tabulate

from inquirer.errors import ValidationError, EndOfInput

from AU2 import TIMEZONE
from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.database import save_all_databases
from AU2.html_components import HTMLComponent
from AU2.html_components.DependentComponents.AssassinDependentTransferEntry import AssassinDependentTransferEntry
from AU2.html_components.DependentComponents.KillDependentSelector import KillDependentSelector
from AU2.html_components.MetaComponents.ComponentOverride import ComponentOverride
from AU2.html_components.MetaComponents.Searchable import Searchable
from AU2.html_components.DependentComponents.AssassinDependentCrimeEntry import AssassinDependentCrimeEntry
from AU2.html_components.DependentComponents.AssassinDependentFloatEntry import AssassinDependentFloatEntry
from AU2.html_components.DependentComponents.AssassinDependentIntegerEntry import AssassinDependentIntegerEntry
from AU2.html_components.DependentComponents.AssassinDependentReportEntry import AssassinDependentReportEntry
from AU2.html_components.DependentComponents.AssassinDependentSelector import AssassinDependentSelector
from AU2.html_components.DependentComponents.AssassinDependentTextEntry import AssassinDependentTextEntry
from AU2.html_components.DependentComponents.AssassinDependentInputWithDropdown import AssassinDependentInputWithDropDown
from AU2.html_components.DependentComponents.AssassinPseudonymPair import AssassinPseudonymPair
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.DatetimeEntry import DatetimeEntry
from AU2.html_components.SimpleComponents.OptionalDatetimeEntry import OptionalDatetimeEntry
from AU2.html_components.SimpleComponents.DefaultNamedSmallTextbox import DefaultNamedSmallTextbox
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.html_components.SimpleComponents.EmailSelector import EmailSelector
from AU2.html_components.HiddenComponent import HiddenComponent
from AU2.html_components.SimpleComponents.InputWithDropDown import InputWithDropDown
from AU2.html_components.DependentComponents.AssassinDependentKillEntry import AssassinDependentKillEntry
from AU2.html_components.SimpleComponents.IntegerEntry import IntegerEntry
from AU2.html_components.SimpleComponents.OptionalIntegerEntry import OptionalIntegerEntry
from AU2.html_components.SimpleComponents.FloatEntry import FloatEntry
from AU2.html_components.SimpleComponents.Label import Label
from AU2.html_components.SimpleComponents.Table import Table
from AU2.html_components.SimpleComponents.LargeTextEntry import LargeTextEntry
from AU2.html_components.SimpleComponents.HtmlEntry import HtmlEntry
from AU2.html_components.SimpleComponents.NamedSmallTextbox import NamedSmallTextbox
from AU2.html_components.SimpleComponents.PathEntry import PathEntry
from AU2.html_components.SimpleComponents.SelectorList import SelectorList
from AU2.html_components.SpecialComponents.DigitsChallenge import DigitsChallenge
from AU2.html_components.SpecialComponents.EditablePseudonymList import EditablePseudonymList, PseudonymData, \
    ListUpdates
from AU2.html_components.SpecialComponents.EditablePseudonymList import EditablePseudonymList, ListUpdates, PseudonymData
from AU2.html_components.SpecialComponents.TeamsEditor import TeamsEditor
from AU2.plugins.AbstractPlugin import DangerousExport, Export
from AU2.plugins.CorePlugin import PLUGINS, CorePlugin
from AU2.plugins.util.date_utils import get_now_dt, DATETIME_FORMAT
from AU2.plugins.util.game import escape_format_braces, soft_escape


def ANSI_colour_red(s: str) -> str:
    """Wraps the string given as the argument in ANSI escape codes so that it is rendered red in the terminal.
    Note that the second escape code is a 'reset' code that will remove all styling: ANSI codes do not support 'nesting'
    like HTML. This should be fine for our purposes, however.
    """
    return f"\033[31m{s}\033[0m"


def datetime_validator(_, current) -> bool:
    try:
        if current is None:
            raise KeyboardInterrupt
        s = datetime.datetime.strptime(current, DATETIME_FORMAT)
    except ValueError:
        return False
    return True


# same as above except allows blank values (for pseudonym datetimes this represents being valid forever)
def optional_datetime_validator(_, current) -> bool:
    try:
        if current is None:
            raise KeyboardInterrupt
        if current == "":
            return True
        s = datetime.datetime.strptime(current, DATETIME_FORMAT)
    except ValueError:
        return False
    return True


def html_validator(_, to_validate: str) -> bool:
    parser = html5lib.HTMLParser(strict=True)
    try:
        parser.parse(f"<!DOCTYPE html>{to_validate}")
    except Exception:
        raise ValidationError("", reason="Invalid HTML")
    return True


def soft_html_validator(_, to_validate: str) -> bool:
    to_validate = soft_escape(to_validate)
    return html_validator(_, to_validate)


# TODO: Create a generic type validator

def integer_validator(_, current):
    try:
        if current is None:
            raise KeyboardInterrupt
        s = int(current)
    except ValueError:
        return False
    return True


def optional_integer_validator(_, current):
    try:
        if current is None:
            raise KeyboardInterrupt
        if current == "":
            return True
        s = int(current)
    except ValueError:
        return False
    return True


def float_validator(_, current):
    try:
        if current is None:
            raise KeyboardInterrupt
        s = float(current)
    except ValueError:
        return False
    return True

def optional_float_validator(_, current):
    try:
        if current is None:
            raise KeyboardInterrupt
        # allow null values
        if current == "":
            return True
        s = float(current)
    except ValueError:
        return False
    return True


def inquirer_prompt_with_abort(*args, **kwargs) -> Any:
    """
    Catches implicit keyboard interrupts in user code (i.e., inquirer output = None)
    """
    output = inquirer.prompt(*args, **kwargs)
    if output is None:
        raise KeyboardInterrupt
    return output


def render(html_component, dependency_context={}):
    """
    dependency context is a MUTABLE DEFAULT ARGUMENT
    if you are modifying it THEN MODIFY A COPY
    TODO: don't use a mutable default arg!
    """
    if isinstance(html_component, Dependency):
        iteration = 0
        last_step = 1
        while iteration < len(html_component.htmlComponents):
            if iteration == -1:
                raise KeyboardInterrupt
            try:
                if iteration == 0:
                    # we can guarantee the necessary context is at front of Dependency
                    needed = html_component.htmlComponents[0]
                    # if this fails check the sorting function (merge_dependency)
                    assert (needed.identifier == html_component.dependentOn)
                    out = render(needed, dependency_context)
                    new_dependency = dependency_context.copy()
                    new_dependency.update(out)
                elif iteration > 0:
                    h = html_component.htmlComponents[iteration]
                    if h.noInteraction and last_step == -1:
                        iteration -= 1
                        continue
                    value = render(h, new_dependency)
                    if value.get("skip", False) and last_step == -1:
                        iteration -= 1
                        continue
                    out.update(value)
                iteration += 1
                last_step = 1
            except KeyboardInterrupt:
                iteration -= 1
                last_step = -1

        if "skip" in out:
            del out["skip"]
        return out

    elif isinstance(html_component, Searchable):
        answer = ""
        while True:
            q = [inquirer.Text(
                name="q",
                default=answer,
                message=f"{html_component.title} (separate with commas for each searchable)"
            )]
            answer = inquirer_prompt_with_abort(q)["q"]
            filters = [candidate.strip() for candidate in answer.split(",") if candidate.strip()]
            component_copy = copy.copy(html_component.component)
            options = html_component.accessor(component_copy)

            is_default = lambda o: hasattr(html_component.component, "default") \
                                   and o in html_component.component.default

            if filters:
                options = [o for o in options if any(f.lower() in o.lower() for f in filters) or is_default(o)]
            html_component.setter(component_copy, options)
            try:
                return render(component_copy, dependency_context)
            except KeyboardInterrupt:
                continue

    # dependent component
    elif isinstance(html_component, AssassinPseudonymPair):
        assassins = list(set([a[0] for a in html_component.assassins] + [a for a in html_component.default.keys()]))
        assassins.sort()
        if not assassins:
            return {html_component.identifier: {}, "skip": True}
        q = [
            inquirer.Checkbox(
                name="q",
                message="Choose which assassins are in this event",
                choices=assassins,
                default=list(html_component.default.keys())
            )]
        chosen_assassins = inquirer_prompt_with_abort(q)["q"]
        mappings = {}
        for player in chosen_assassins:
            values = [a[1] for a in html_component.assassins if a[0] == player][0]
            choices = [(c, i) for i, c in enumerate(values) if c]  # hide any null (i.e. deleted) pseudonyms
            if len(choices) != 1:
                q = [
                    inquirer.List(
                        name="q",
                        message=f"{escape_format_braces(player)}: Choose pseudonym",
                        choices=choices,
                        default=html_component.default.get(player, choices[-1])
                    )]
                pseudonym_index = inquirer_prompt_with_abort(q)["q"]
            else:
                pseudonym_index = choices[0][1]
            pseudonym = values[pseudonym_index]
            mappings[player] = pseudonym_index
            print(f"Using {player}: {pseudonym}")
        return {html_component.identifier: mappings}

    # dependent component
    elif isinstance(html_component, AssassinDependentReportEntry):
        reports = list(html_component.default)

        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping and not reports:
            return {html_component.identifier: [], "skip": True}

        assassin_pseudonyms = {aId : pseudonyms for (aId, pseudonyms) in html_component.assassins if aId in assassins_mapping}
        Report = Tuple[str, Optional[int], str]

        def _render_report_editor(old_report: Report) -> Optional[Report]:
            """
            Renders the report editor UI for `report`, returning the edited report,
            or `None` if the report should be deleted.
            """
            q = [inquirer.List(
                name="author",
                message="Select the AUTHOR of the report",
                choices=[("*DELETE REPORT*", None), *((ASSASSINS_DATABASE.get(a).snapshot(), a) for a in assassins_mapping.keys())],
                default=old_report[0]
            )]
            ident: Optional[str] = inquirer_prompt_with_abort(q)["author"]
            if ident is None:
                # signals that the report should be deleted
                return None
            # ignore deleted pseudonyms
            pseudonym_options = ((p, i) for i, p in enumerate(assassin_pseudonyms[ident]) if p)
            q = [inquirer.List(
                name="pseudonym",
                message="Select the PSEUDONYM to attribute the report to",
                choices=[("(Auto)", None), *pseudonym_options],
                default=old_report[1]
            )]
            pseudonym_id = inquirer_prompt_with_abort(q)["pseudonym"]
            pseudonym_id = int(pseudonym_id) if pseudonym_id is not None else assassins_mapping[ident]
            pseudonym = (assassin_pseudonyms[ident][pseudonym_id]
                         if pseudonym_id is not None and len(assassin_pseudonyms[ident]) > pseudonym_id
                         else None)

            print("FORMATTING ADVICE")
            print("    [PX] Renders pseudonym of assassin with ID X (if in the event)")
            print("    [PX_i] Renders the ith pseudonym (with 0 as first pseudonym) of assassin with ID X")
            print("    [LX] Renders ALL pseudonyms of assassin with ID X (if in the event)")
            print("    [NX] Renders real name of assassin with ID X (if in the event)")
            print("    [VX] Is a shortcut for [LX] ([NX])")
            print("ASSASSIN IDENTIFIERS")
            # This is taken from the old AssassinDependentReportEntry implementation
            # TODO: find a better way of doing this?
            for a in assassins_mapping:
                assassin_model = ASSASSINS_DATABASE.get(a)
                print(f"    ({assassin_model._secret_id}) {assassin_model.real_name}")
            report_text = render(HtmlEntry(
                identifier="report",
                title=f"Report: {escape_format_braces(ASSASSINS_DATABASE.get(ident).snapshot())}"
                    + (f" as {pseudonym}" if pseudonym else ""),
                default=old_report[2],
                soft=True,
                short=False,
            ))["report"]
            return ident, pseudonym_id, report_text

        CONTINUE = -1
        NEW = -2

        while True:
            report_options = [
                ("*CONTINUE*", CONTINUE),
                *(
                    (
                        (
                           f"{ASSASSINS_DATABASE.get(ident).snapshot()}"
                           + (f" as {assassin_pseudonyms[ident][p]}" if p is not None else "")
                        ),
                        i
                    )
                    for i, (ident, p, _) in enumerate(reports)
                ),
                ("*NEW*", NEW)
            ]
            q = [inquirer.List(
                name=html_component.identifier,
                message=escape_format_braces(html_component.title),
                choices=report_options
            )]
            a = inquirer_prompt_with_abort(q)
            c = a[html_component.identifier]  # index of choice
            if c == NEW:
                try:
                    new_report = _render_report_editor(("", None, ""))
                    if new_report is not None:
                        reports.append(new_report)
                except KeyboardInterrupt:
                    continue

            elif c == CONTINUE:
                break
            else:  # case where editing existing report
                old_report = reports[c]
                try:
                    new_report = _render_report_editor(old_report)
                    if new_report is None:
                        reports.pop(c)
                    else:
                        reports[c] = new_report
                except KeyboardInterrupt:
                    continue
        return {html_component.identifier: reports}

    # dependent component
    elif isinstance(html_component, AssassinDependentKillEntry):
        dependent = html_component.assassins_list_identifier
        assert dependent in dependency_context
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: [], "skip": True}
        assassins = list(assassins_mapping.keys())
        if len(assassins) <= 1:
            return {html_component.identifier: tuple(), "skip": True}
        potential_kills = {}
        defaults = []
        for a1 in assassins:
            for a2 in assassins:
                if a1 != a2:
                    key = f"{a1} kills {a2}"
                    potential_kills[key] = (a1, a2)
                    if (a1, a2) in html_component.default:
                        defaults.append(key)
        q = [inquirer.Checkbox(
            name="q",
            message="Select kills",
            choices=list(potential_kills.keys()),
            default=defaults
        )]
        # TODO: Confirm what happens if option in default isn't in choices
        a = inquirer_prompt_with_abort(q)["q"]
        a = tuple(potential_kills[k] for k in a)
        return {html_component.identifier: a}

    # dependent component
    elif isinstance(html_component, AssassinDependentTransferEntry):
        dependent = html_component.assassins_list_identifier
        assert dependent in dependency_context
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: [], "skip": True}
        assassins = list(assassins_mapping.keys())
        if len(assassins) == 0:
            return {html_component.identifier: tuple(), "skip": True}

        # correct the defaults format -- sometimes it seems to end up as tuples
        # (also turn into a set so that `in` is faster)
        html_component.default = {tuple(l) for l in html_component.default}

        # TODO: below is the original implementation of this component, however it requires knowledge of the current
        #       multiplier owners, which forces the MW plugin to (unintuitively!) process events in the order they were
        #       added rather than their in-game datetimes.
        #       If https://github.com/jsyiek/AU2/pull/164 this can be fixed, but for now it is replaced by a less
        #       sophisticated implementation that does not use the current multiplier holders.
        """potential_transfers = {}
        defaults = []
        owners = [a for a in html_component.owners if a in assassins]
        receivers = [a for a in assassins if a not in owners]
        for a1 in itertools.chain(owners, [None]):
            for a2 in itertools.chain(receivers, [None]):
                if a1 != a2:
                    key = f"{a1} --> {a2}"
                    potential_transfers[key] = (a1, a2)
                    if (a1, a2) in html_component.default:
                        defaults.append(key)

        q = [inquirer.Checkbox(
            name="q",
            message=html_component.title,
            choices=list(potential_transfers.keys()),
            default=defaults
        )]
        # TODO: Confirm what happens if option in default isn't in choices
        a = inquirer_prompt_with_abort(q)["q"]
        a = tuple(potential_transfers[k] for k in a)"""
        # temporary interface: just ask who gained / lost multipliers, without using existing holders
        default_gainers = {g_id for _, g_id in html_component.default if g_id}
        default_losers = {l_id for l_id, _ in html_component.default if l_id}
        print(html_component.title)
        q = [inquirer.Checkbox(
            name="gainers",
            message=f"Select players to GAIN {html_component.transfer_item_name} (if applicable)",
            choices=assassins,
            default=list(default_gainers),
        ), inquirer.Checkbox(
            name="losers",
            message=f"Select players to LOSE {html_component.transfer_item_name} (if applicable)",
            choices=assassins,
            default=list(default_losers),
        )]
        response = inquirer_prompt_with_abort(q)

        # convert into transfers, since this is the expected return format of this component...
        a = [(None, g_id) for g_id in response["gainers"]] + [(l_id, None) for l_id in response["losers"]]

        return {html_component.identifier: a}

    # dependent component
    elif isinstance(html_component, KillDependentSelector):
        dependent = html_component.kills_identifier
        assert dependent in dependency_context
        kills = dependency_context[dependent]

        mapping = {}
        defaults = []
        for (a1, a2) in kills:
            key = f"{a1} kills {a2}"
            mapping[key] = (a1, a2)
            if (a1, a2) in html_component.default:
                defaults.append(key)

        # if there are no kills don't render anything
        if not mapping:
            return {html_component.identifier: [], "skip": True}

        q = [inquirer.Checkbox(
            name="q",
            message=html_component.title,
            choices=list(mapping.keys()),
            default=defaults
        )]

        a = inquirer_prompt_with_abort(q)["q"]
        a = tuple(mapping[k] for k in a)
        return {html_component.identifier: a}

    # dependent component
    elif isinstance(html_component, AssassinDependentCrimeEntry):
        # render info pertaining to licitness of victims if available
        if html_component.kill_entry_identifier in dependency_context and html_component.targeting_graph:
            kills = dependency_context[html_component.kill_entry_identifier]
            for (killer, victim) in kills:
                if victim in html_component.targeting_graph.get(killer, []):
                    print(f"{killer} has {victim} as a target.")
                elif killer in html_component.targeting_graph.get(victim, []):
                    print(f"{killer} is a target of {victim}.")
                else:
                    print(f"{killer} does not have {victim} as a target nor targeter; this may be an illicit kill.")

        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]

        if not assassins_mapping:
            return {html_component.identifier: {}, "skip": True}
        q = [inquirer.Checkbox(
            name="q",
            message=escape_format_braces(html_component.title),
            choices=list(assassins_mapping.keys()),
            default=list(html_component.default.keys())  # default: Dict[str, int]
        )]
        assassins = inquirer_prompt_with_abort(q)["q"]
        results = {}
        if assassins:
            print("Duration is specified in days:")
            print("    >0 sets them as WANTED")
            print("    =0 sets them as NOT WANTED")
            print("    <0 removes any mention of wantedness from this event")
        for a in assassins:
            q = [
                inquirer.Text(
                    name="duration",
                    message=f"WANTED DURATION for: {escape_format_braces(a)} ",
                    default=html_component.default.get(a, ("", "", ""))[0],
                    validate=integer_validator
                ), inquirer.Text(
                    name="crime",
                    message=f"CRIME for: {escape_format_braces(a)}",
                    default=escape_format_braces(html_component.default.get(a, ("", "", ""))[1]),
                    ignore=lambda x: int(x["duration"]) <= 0
                ), inquirer.Text(
                    name="redemption",
                    message=f"REDEMPTION for: {escape_format_braces(a)}",
                    default=escape_format_braces(html_component.default.get(a, ("", "", ""))[2]),
                    ignore=lambda x: int(x["duration"]) <= 0
                )]
            value = inquirer_prompt_with_abort(q)
            if int(value["duration"]) >= 0:
                results[a] = (int(value["duration"]), value.get("crime", ""), value.get("redemption", ""))
        return {html_component.identifier: results}

    # dependent component
    elif isinstance(html_component, AssassinDependentSelector):
        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: [], "skip": True}
        assassins = [a for a in assassins_mapping]
        q = [inquirer.Checkbox(
            name=html_component.identifier,
            message=escape_format_braces(html_component.title),
            choices=assassins,
            default=html_component.default
        )]
        return inquirer_prompt_with_abort(q)

    # dependent component
    elif isinstance(html_component, AssassinDependentFloatEntry):
        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: {}, "skip": True}
        assassins = [a for a in assassins_mapping]
        q = [inquirer.Checkbox(
            name="assassins",
            message=escape_format_braces(html_component.title),
            choices=assassins,
            default=list(html_component.default.keys())
        )]
        selected_assassins = inquirer_prompt_with_abort(q)["assassins"]
        q = []
        for a in selected_assassins:
            q.append(inquirer.Text(
                name=a,
                message=f"Value for {escape_format_braces(a)}",
                default=html_component.default.get(a, None),
                validate=float_validator
            ))
        points = inquirer_prompt_with_abort(q)
        return {html_component.identifier: {k: float(v) for (k, v) in points.items()}}

    # dependent component
    elif isinstance(html_component, AssassinDependentIntegerEntry):
        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: {}, "skip": True}
        assassins = [a for a in assassins_mapping]
        q = [inquirer.Checkbox(
            name="assassins",
            message=escape_format_braces(html_component.title),
            choices=assassins,
            default=list(html_component.default.keys())
        )]
        selected_assassins = inquirer_prompt_with_abort(q)["assassins"]
        q = []
        for a in selected_assassins:
            val_if_exists = html_component.default.get(a, None)
            q.append(inquirer.Text(
                name=a,
                message=f"Value for {escape_format_braces(a)}",
                default=val_if_exists if val_if_exists is not None else html_component.global_default,
                validate=integer_validator
            ))
        points = inquirer_prompt_with_abort(q)
        return {html_component.identifier: {k: int(v) for (k, v) in points.items()}}

    # dependent component
    elif isinstance(html_component, AssassinDependentTextEntry):
        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: {}, "skip": True}
        assassins = [a for a in assassins_mapping]
        q = [inquirer.Checkbox(
            name="assassins",
            message=escape_format_braces(html_component.title),
            choices=assassins,
            default=list(html_component.default.keys())
        )]
        selected_assassins = inquirer_prompt_with_abort(q)["assassins"]
        q = []
        for a in selected_assassins:
            q.append(inquirer.Text(
                name=a,
                message=f"Value for {escape_format_braces(a)}",
                default=escape_format_braces(html_component.default.get(a, ""))
            ))
        points = {}
        if q:
            points = inquirer_prompt_with_abort(q)
        return {html_component.identifier: points}

    # dependent component
    elif isinstance(html_component, AssassinDependentInputWithDropDown):
        dependent = html_component.pseudonym_list_identifier
        assert (dependent in dependency_context)
        assassins_mapping = dependency_context[dependent]
        if not assassins_mapping:
            return {html_component.identifier: {}, "skip": True}
        assassins = [a for a in assassins_mapping]
        q = [inquirer.Checkbox(
            name="assassins",
            message=escape_format_braces(html_component.title),
            choices=assassins,
            default=list(html_component.default.keys())
        )]
        selected_assassins = inquirer_prompt_with_abort(q)["assassins"]
        q = []
        for a in selected_assassins:
            q.append(inquirer.List(
                name=a,
                message=f"Value for {escape_format_braces(a)}",
                choices=html_component.options,
                default=html_component.default.get(a)))
        return {html_component.identifier: inquirer_prompt_with_abort(q) if q else {}}

    elif isinstance(html_component, DatetimeEntry):
        q = [inquirer.Text(
            name="dt",
            message=f"{escape_format_braces(html_component.title)} (YYYY-MM-DD HH:MM)",
            default=html_component.default.strftime(DATETIME_FORMAT),
            validate=datetime_validator
        )]
        datetime_str = inquirer_prompt_with_abort(q)["dt"]
        return {
            html_component.identifier: datetime.datetime.strptime(datetime_str, DATETIME_FORMAT).astimezone(TIMEZONE)}

    elif isinstance(html_component, OptionalDatetimeEntry):
        default = html_component.default.strftime(DATETIME_FORMAT) if html_component.default else ""
        q = [inquirer.Text(
            name="dt",
            message=f"{escape_format_braces(html_component.title)} (YYYY-MM-DD HH:MM)",
            default=default,
            validate=optional_datetime_validator
        )]
        datetime_str = inquirer_prompt_with_abort(q)["dt"]
        ts = (datetime.datetime.strptime(datetime_str, DATETIME_FORMAT).astimezone(TIMEZONE) if datetime_str
              else None)
        return {
            html_component.identifier: ts}

    elif isinstance(html_component, IntegerEntry):
        q = [inquirer.Text(
            name="int",
            message=escape_format_braces(html_component.title),
            default=str(html_component.default),  # note: str needed to stop 0 being turned into empty string by inquirer
            validate=integer_validator
        )]
        integer = inquirer_prompt_with_abort(q)["int"]
        return {html_component.identifier: int(integer)}

    elif isinstance(html_component, OptionalIntegerEntry):
        q = [inquirer.Text(
            name="int",
            message=escape_format_braces(html_component.title),
            default=html_component.default,
            validate=optional_integer_validator
        )]
        integer = inquirer_prompt_with_abort(q)["int"]
        return {html_component.identifier: None if integer == "" else int(integer)}

    elif isinstance(html_component, FloatEntry):
        q = [inquirer.Text(
            name="float",
            message=escape_format_braces(html_component.title),
            # note: str needed to stop 0 being turned into empty string by inquirer
            default="" if html_component.default is None else str(html_component.default),
            validate=optional_float_validator if html_component.optional else float_validator
        )]
        number = inquirer_prompt_with_abort(q)["float"]
        return {html_component.identifier: float(number) if number != "" else None}

    elif isinstance(html_component, PathEntry):
        q = [inquirer.Path(
            name=html_component.identifier,
            message=escape_format_braces(html_component.title),
            default=html_component.default
        )]
        return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, Label):
        print(html_component.title)
        return {}

    elif isinstance(html_component, Table):
        print(tabulate.tabulate(html_component.rows, headers=html_component.headings,
                                maxcolwidths=[len(h) for h in html_component.headings]))
        print()
        return {}

    elif isinstance(html_component, Checkbox):
        default = html_component.checked and "Yes" or "No"
        choices = [default] if html_component.force_default else ["No", "Yes"]
        q = [
            inquirer.List(
                name="q",
                message=escape_format_braces(html_component.title),
                choices=choices,
                default=default
            )]
        a = inquirer_prompt_with_abort(q)
        return {html_component.identifier: a["q"] == "Yes"}

    elif isinstance(html_component, HiddenComponent):
        return {html_component.identifier: html_component.default}

    elif isinstance(html_component, NamedSmallTextbox):
        q = [inquirer.Text(name=html_component.identifier, message=escape_format_braces(html_component.title))]
        return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, LargeTextEntry):
        q = [inquirer.Editor(name=html_component.identifier, message=escape_format_braces(html_component.title),
                             default=escape_format_braces(html_component.default))]
        return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, HtmlEntry):
        q_type = inquirer.Text if html_component.short else inquirer.Editor
        q = [q_type(name=html_component.identifier,
                    message=escape_format_braces(html_component.title),
                    default=escape_format_braces(html_component.default),
                    validate=soft_html_validator if html_component.soft else html_validator)]
        return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, InputWithDropDown):
        q = [inquirer.List(
            name=html_component.identifier,
            message=escape_format_braces(html_component.title),
            choices=html_component.options,
            default=html_component.selected)]
        return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, DefaultNamedSmallTextbox):
        q = [inquirer.Text(
            name=html_component.identifier,
            message=escape_format_braces(html_component.title),
            default=escape_format_braces(html_component.default))]
        return inquirer_prompt_with_abort(q)

    # TODO: fundamentally this component is just editing a list where each entry has multiple parts to this value,
    #       so we may want to abstract this component
    elif isinstance(html_component, EditablePseudonymList):
        values = html_component.values
        old_n_values = len(values)
        edited = {}  # dict mapping index to new value
        new_values = []
        deleted_indices = set()
        while True:
            q = [inquirer.List(
                name=html_component.identifier,
                message=escape_format_braces(html_component.title),
                choices=[("*CONTINUE*", -1)] + [(f"{i}: {v.text}", i) for i, v in enumerate(values) if v.text] + [("*NEW*", -2)],
            )]
            a = inquirer_prompt_with_abort(q)
            c = a[html_component.identifier]  # index of choice
            if c == -2:  # case where "*NEW*" selected
                q = [inquirer.Text(
                    name="newpseudonym",
                    message="Enter a new pseudonym",
                    validate=soft_html_validator
                )]
                try:
                    p = inquirer_prompt_with_abort(q)["newpseudonym"]
                except KeyboardInterrupt:
                    continue
                if p.strip() == "":
                    continue

                q = [inquirer.Text(
                    name="dt",
                    message=f"Enter start of validity (YYYY-MM-DD HH:MM) (blank if always valid)",
                    default=get_now_dt().strftime(DATETIME_FORMAT),
                    validate=optional_datetime_validator,
                )]
                try:
                    dt_str = inquirer_prompt_with_abort(q)["dt"]
                    valid_from = (None if dt_str == ""
                                  else datetime.datetime.strptime(dt_str, DATETIME_FORMAT).astimezone(TIMEZONE))
                except KeyboardInterrupt:
                    continue

                p_data = PseudonymData(p, valid_from)
                new_values.append(p_data)
                values.append(p_data)
            elif c == -1:  # case where "*CONTINUE*" selected
                break
            else:
                v = values[c]
                q = [inquirer.Text(
                    name="editpseudonym",
                    message="Enter replacement" + ("" if c == 0 else " (blank to delete)"),
                    # (cannot delete initial pseudonym)
                    default=escape_format_braces(v.text),
                    validate=soft_html_validator
                )]
                try:
                    p = inquirer_prompt_with_abort(q)["editpseudonym"]
                except KeyboardInterrupt:
                    continue
                # whitespace values => delete.
                # could change this to some other input e.g. "-"
                if p.strip() == "":
                    if c == 0:  # if we don't catch this case then delete_pseudonym will throw an error down the line...
                        print("Can't delete initial pseudonym!")
                        continue

                    q = [inquirer.Confirm(
                        name="deletepseudonym",
                        message=f"Do you wish to delete the pseudonym {escape_format_braces(v.text)}?",
                        default=False
                    )]
                    try:
                        if inquirer_prompt_with_abort(q)["deletepseudonym"]:
                            deleted_indices.add(c)
                            values[c] = PseudonymData("", None)
                    finally:
                        continue

                if c == 0:  # initial pseudonym should always be valid forever
                    valid_from = v.valid_from
                else:
                    q = [inquirer.Text(
                        name="dt",
                        message=f"Enter start of validity (YYYY-MM-DD HH:MM) (blank if always valid)",
                        default=v.valid_from.strftime(DATETIME_FORMAT) if v.valid_from else "",
                        validate=optional_datetime_validator,
                    )]
                    try:
                        dt_str = inquirer_prompt_with_abort(q)["dt"]
                    except KeyboardInterrupt:
                        continue
                    valid_from = (None if dt_str == ""
                                  else datetime.datetime.strptime(dt_str, DATETIME_FORMAT).astimezone(TIMEZONE))
                p_data = PseudonymData(p, valid_from)
                values[c] = p_data
                if c < old_n_values:
                    edited[c] = p_data
                else:
                    new_values[c - old_n_values] = p_data

        return {html_component.identifier:
                    ListUpdates(edited, new_values, deleted_indices)}

    elif isinstance(html_component, TeamsEditor):
        values = html_component.values

        def display_team(member_idents: Sequence[str]):
            TRUNCATE_TO = 100
            team = "; ".join(member_idents)
            if len(team) > TRUNCATE_TO:
                return team[:TRUNCATE_TO] + "..."
            else:
                return team

        while True:
            q = [inquirer.List(
                name=html_component.identifier,
                message=escape_format_braces(html_component.title),
                choices=[("*CONTINUE*", -1)] + [(display_team(v), i) for i, v in enumerate(values)] + [
                    ("*NEW*", -2)],
            )]
            c = inquirer_prompt_with_abort(q)[html_component.identifier]  # index of choice

            if c == -1: # case where *CONTINUE* selected
                break

            q = [
                inquirer.Checkbox(name="team_members",
                              message="Select team members",
                              choices=html_component.assassins,
                              default=values[c] if c >= 0 else [])
            ]
            team_members = inquirer_prompt_with_abort(q)["team_members"]
            if c >= 0:
                values[c] = team_members
            else:
                values.append(team_members)

        return {html_component.identifier: values}

    elif isinstance(html_component, SelectorList):
        q = [
            inquirer.Checkbox(
                name=html_component.identifier,
                message=escape_format_braces(html_component.title),
                choices=html_component.options,
                default=html_component.defaults
            )
        ]
        return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, EmailSelector):
        q = [
            inquirer.List(
                name="emails",
                message="Which assassins would you like to email? (All options exclude hidden assassins)",
                choices=["UPDATES ONLY", "ALL", "ALL ALIVE", "ALL CITY WATCH", "MANUAL SELECTION"],
                default="UPDATES ONLY",
            )
        ]
        out = inquirer_prompt_with_abort(q)["emails"]
        if out == "ALL":
            return {html_component.identifier: html_component.assassins}
        elif out == "ALL ALIVE":
            return {html_component.identifier: html_component.alive_assassins}
        elif out == "ALL CITY WATCH":
            return {html_component.identifier: html_component.city_watch_assassins}
        elif out == "UPDATES ONLY":
            return {html_component.identifier: ["UPDATES ONLY"]}
        else:
            q = [
                inquirer.Checkbox(
                    name=html_component.identifier,
                    message="Select assassins to send an email:",
                    choices=html_component.assassins
                )
            ]
            return inquirer_prompt_with_abort(q)

    elif isinstance(html_component, DigitsChallenge):
        retry = True
        while retry:
            i = str(random.randint(0, 1000000))
            if i == inquirer.text(html_component.title.format(digits=i)):
                return {html_component.identifier: True}
            else:
                retry = inquirer.confirm("Incorrect! Retry?")
        return {html_component.identifier: False}

    else:
        raise Exception("Unknown component type:", type(html_component))


def move_dependent_to_front(dependency: Dependency) -> None:
    # only the required element should have score False(=0) (and the rest True(=1))
    dependency.htmlComponents.sort(key=lambda h: h.identifier != dependency.dependentOn)
    assert (dependency.htmlComponents[0].identifier == dependency.dependentOn)


def merge_dependency(component_list: List[HTMLComponent]) -> List[HTMLComponent]:
    final = []
    deps: List[Dependency] = []
    for c in component_list:
        if isinstance(c, Dependency):
            deps.append(c)
        else:
            final.append(c)
    deps.sort(key=lambda d: d.dependentOn)
    if deps:
        d1 = deps[0]
        for d2 in deps[1:]:
            if d1.dependentOn == d2.dependentOn:
                d1.htmlComponents += d2.htmlComponents
            else:
                final.insert(0, d1)
                move_dependent_to_front(d1)
                d1 = d2
        final.insert(0, d1)
        # merge nested dependencies
        for c in final:
            if isinstance(c, Dependency):
                c.htmlComponents = merge_dependency(c.htmlComponents)
        move_dependent_to_front(d1)

    return final


def replace_overrides(component_list: List[HTMLComponent], existing_overrides={}) -> List[HTMLComponent]:
    override_map: Dict[str, ComponentOverride]
    if not existing_overrides:
        override_map = {o.overrides: o for o in component_list
                        if isinstance(o, ComponentOverride)}
    else:
        override_map = existing_overrides

    others: List[HTMLComponent] = [o for o in component_list if not isinstance(o, ComponentOverride)]
    final = []

    for component in others:
        if isinstance(component, Dependency):
            component.htmlComponents = replace_overrides(component.htmlComponents, override_map)
            final.append(component)
        elif component.identifier in override_map:
            override_map[component.identifier].replacement_effects(component,
                                                                   override_map[component.identifier].replace_with)
            final.append(override_map[component.identifier].replace_with)
        else:
            final.append(component)
    return final

def main():
    # this fixes rendering of ANSI codes in old Windows terminals
    # if it fails we don't want it to cause a crash though
    try:
        from colorama import just_fix_windows_console
        just_fix_windows_console()
    except:
        pass

    exit_val = None
    exit_option: List[Tuple[str, Optional[Export]]] = [("Exit", exit_val)]
    category = exit_val

    while True:
        core_plugin: CorePlugin = PLUGINS["CorePlugin"]

        categories, uncategorised = core_plugin.get_export_categories()

        # note: inquirer Lists let you have any arbitrary type as the return value. In particular, we can have the
        #       Export itself as the return value when a standalone export is selected. We could also do this for the
        #       list of exports belonging to a category, but because a *new* list object is created by
        #       core_plugin.get_export_categories() each time it runs, we couldn't use the value as the `default`.
        #       Hence why in that case we use the name of the category and get the Exports from `categories`!
        #       The ">" at the end of the category names is to indicate to the user that they are categories rather
        #       than standalone exports.
        options = [
            (f"{cat} >", cat) for cat, exps in sorted(categories.items(), key=lambda t: t[0])
        ] + [
            (ANSI_colour_red(exp.display_name) if isinstance(exp, DangerousExport) and exp.danger_explanation()
             else exp.display_name,
             exp) for exp in uncategorised
        ]

        q = [inquirer.List(name="cat", message="Select mode",
                           choices=exit_option + options,
                           default=category)]

        try:
            category = inquirer_prompt_with_abort(q)["cat"]
        except KeyboardInterrupt:
            category = exit_val

        if category == exit_val:
            print("Have a good day!")
            exit()

        if isinstance(category, Export):
            exp = category

        else:
            exports = categories[category]
            try:
                choices = exit_option + [
                    (ANSI_colour_red(e.display_name) if isinstance(e, DangerousExport) and e.danger_explanation()
                     else e.display_name,
                     e) for e in exports
                ]
                q = [inquirer.List(name="mode", message="Select mode",
                                   choices=choices)]
                exp: Optional[Export] = inquirer_prompt_with_abort(q)["mode"]
            except KeyboardInterrupt:
                exp = exit_val
            if exp == exit_val:
                # when selecting the export in a category, 'Exit' should just put us back on the main menu, not quit AU2
                continue

        exp: Export

        if isinstance(exp, DangerousExport):
            if explanation := exp.danger_explanation():
                print(explanation)
                if not render(DigitsChallenge("c", "Type {digits} to access this config option"))["c"]:
                    # TODO: this puts us back on the main menu, but should it put us back in the category where relevant?
                    continue

        params = []
        abort = False
        for f in exp.options_functions:
            options = f(*params)
            try:
                result = render(InputWithDropDown(identifier="options",
                                            title="",
                                            options=["*EXIT*"] + options))
            except KeyboardInterrupt:
                abort = True
                break

            selection = result["options"]
            abort = selection == "*EXIT*"
            if abort:
                break
            params.append(selection)

        if abort:
            continue

        inp = {}
        components = exp.ask(*params)
        components = replace_overrides(components)
        components = merge_dependency(components)
        iteration = 0
        last_step = 1
        while iteration < len(components):
            try:
                if iteration == -1:
                    break
                if last_step == -1 and components[iteration].noInteraction:
                    iteration -= 1
                    continue
                result = render(components[iteration])
                if result.get("skip", False) and last_step == -1:
                    iteration -= 1
                    continue
                inp.update(result)
                iteration += 1
                last_step = 1
            except KeyboardInterrupt:
                iteration -= 1
                last_step = -1
        if iteration != -1:
            components = exp.answer(inp)
            for component in components:
                render(component)

            print("Saving databases...")
            save_all_databases()

from readchar import key
def key_addons(f):
    """Wrapper function adding extra key handling to List.process_input or Checkbox.process_input"""
    def g(self, pressed):
        if pressed == key.PAGE_UP:
            self.current = max(0, self.current - inquirer.render.console.base.half_options)
        elif pressed == key.PAGE_DOWN:
            self.current = min(len(self.question.choices) - 1, self.current + inquirer.render.console.base.half_options)
        elif pressed == key.HOME:
            self.current = 0
        elif pressed == key.END:
            self.current = len(self.question.choices) - 1
        else:
            f(self, pressed)
    return g
# wrap List and Checkbox input processing for PgUp, PgDown, Home and End key support
inquirer.render.console._list.List.process_input = key_addons(inquirer.render.console._list.List.process_input)
inquirer.render.console._checkbox.Checkbox.process_input = key_addons(inquirer.render.console._checkbox.Checkbox.process_input)


def editor_process_input_addon(f):
    """Wrapper function that fixes the process_input method of inquirer Editor input,
    so that validation doesn't wipe user input."""
    def process_input(self, pressed):
        if pressed in (key.CR, key.LF, key.ENTER):
            data = editor.editor(text=self.question.default or "")
            self.question._default = data
            raise EndOfInput(data)
        f(self, pressed)
    return process_input
inquirer.render.console._editor.Editor.process_input = editor_process_input_addon(inquirer.render.console._editor.Editor.process_input)

if __name__ == "__main__":
    main()
