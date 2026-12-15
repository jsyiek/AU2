import os
from html import escape
from typing import List

from AU2 import ROOT_DIR
from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.database.EventsDatabase import EVENTS_DATABASE
from AU2.database.GenericStateDatabase import GENERIC_STATE_DATABASE
from AU2.database.model import Assassin, Event
from AU2.html_components import HTMLComponent
from AU2.html_components.DependentComponents.AssassinDependentCrimeEntry import AssassinDependentCrimeEntry
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.html_components.SimpleComponents.Label import Label
from AU2.plugins.AbstractPlugin import AbstractPlugin, AttributePairTableRow, NavbarEntry
from AU2.plugins.CorePlugin import PLUGINS, registered_plugin
from AU2.plugins.custom_plugins.SRCFPlugin import Email
from AU2.plugins.util.CityWatchRankManager import CityWatchRankManager, AUTO_RANK_DEFAULT, CITY_WATCH_KILLS_RANKUP_DEFAULT, \
    DEFAULT_RANKS, DEFAULT_CITY_WATCH_RANK
from AU2.plugins.util.WantedManager import WantedManager

PLAYER_TABLE_ROW_TEMPLATE = "<tr><td>{REAL_NAME}</td><td>{PSEUDONYMS}</td><td>{ADDRESS}</td><td>{COLLEGE}</td><td>{WATER_STATUS}</td><td>{CRIME}</td><td>{REDEMPTION}</td><td>{NOTES}</td></tr>"
CITY_WATCH_TABLE_ROW_TEMPLATE = "<tr><td>{RANK}</td><td>{REAL_NAME}</td><td>{PSEUDONYMS}</td><td>{ADDRESS}</td><td>{COLLEGE}</td><td>{WATER_STATUS}</td><td>{CRIME}</td><td>{REDEMPTION}</td><td>{NOTES}</td></tr>"
DEAD_PLAYER_TABLE_ROW_TEMPLATE = """<tr><td>{REAL_NAME}</td><td>{PSEUDONYMS}</td><td>{CRIME}</td></tr>"""
DEAD_CORRUPT_CITY_WATCH_TABLE_ROW_TEMPLATE = """<tr><td>{RANK}</td><td>{REAL_NAME}</td><td>{PSEUDONYMS}</td><td>{CRIME}</td></tr>"""

NO_WANTED_PLAYERS = """<p xmlns="">Nobody is Wanted at the moment. What a bunch of law-abiding assassins.</p>"""
NO_DEAD_WANTED_PLAYERS = """<p xmlns="">No Wanted players have been killed... yet.</p>"""

WANTED_NAVBAR_ENTRY = NavbarEntry("wanted.html", "Wanted list", 1)


@registered_plugin
class WantedPlugin(AbstractPlugin):
    def __init__(self):
        super().__init__("WantedPlugin")

        self.event_html_ids = {
            "Wanted": self.identifier + "_wanted"
        }

        Assassin.__last_emailed_crime = self.assassin_property("last_emailed_crime", None, store_default=False)

    def on_event_request_create(self) -> List[HTMLComponent]:
        data = {}
        PLUGINS.data_hook("WantedPlugin_targeting_graph", data)
        targeting_graph = data.get("targeting_graph", {})
        return [
            Dependency(
                dependentOn="CorePlugin_assassin_pseudonym",
                htmlComponents=[
                    Dependency(
                        dependentOn="CorePlugin_kills",
                        htmlComponents=[
                            AssassinDependentCrimeEntry(
                                pseudonym_list_identifier="CorePlugin_assassin_pseudonym",
                                identifier=self.event_html_ids["Wanted"],
                                title="WANTED: Choose players to set a new Wanted duration",
                                default={},
                                kill_entry_identifier="CorePlugin_kills",
                                targeting_graph=targeting_graph
                            )
                        ]
                    )]
            )
        ]

    def on_event_create(self, e: Event, htmlResponse) -> List[HTMLComponent]:
        e.pluginState[self.identifier] = htmlResponse[self.event_html_ids["Wanted"]]
        return [Label("[WANTED] Success!")]

    def on_event_request_update(self, e: Event) -> List[HTMLComponent]:
        return [
            Dependency(
                dependentOn="CorePlugin_assassin_pseudonym",
                htmlComponents=[
                    Dependency(
                        dependentOn="CorePlugin_kills",
                        htmlComponents=[
                            AssassinDependentCrimeEntry(
                                pseudonym_list_identifier="CorePlugin_assassin_pseudonym",
                                identifier=self.event_html_ids["Wanted"],
                                title="WANTED: Choose players to set a new Wanted duration",
                                default=e.pluginState.get(self.identifier, {}),
                                kill_entry_identifier="CorePlugin_kills",
                                targeting_graph={}
                            )
                        ]
                    )]
            )
        ]

    def on_event_update(self, e: Event, htmlResponse) -> List[HTMLComponent]:
        e.pluginState[self.identifier] = htmlResponse[self.event_html_ids["Wanted"]]
        return [Label("[WANTED] Success!")]

    def render_event_summary(self, event: Event) -> List[AttributePairTableRow]:
        results = []
        for playerID in event.pluginState.get(self.identifier, ()):
            a = ASSASSINS_DATABASE.get(playerID)
            sec_id = a._secret_id
            name = a.real_name.split(" ")
            if len(name) > 0:
                name = name[0]
            else:
                name = "<no name...?!>"
            duration, crime, redemption = event.pluginState[self.identifier][playerID]
            results.append((f"Wanted duration ({name} {sec_id})", str(duration) + " days"))
            results.append((f"Wanted crime ({name} {sec_id})", crime))
            results.append((f"Wanted redemption ({name} {sec_id})", redemption))
        return results

    def on_page_generate(self, html_response, data, pages) -> List[HTMLComponent]:
        messages = []
        # sort by datetime to ensure we read events in chronological order
        # (umpires messing with event timings could affect the canon timeline!)
        events = EVENTS_DATABASE.events_chronologically()

        city_watch_ranks_enabled = GENERIC_STATE_DATABASE.plugin_map.get("CityWatchPlugin", False)

        wanted_manager = WantedManager()
        if city_watch_ranks_enabled:
            city_watch_rank_manager = CityWatchRankManager(
                auto_ranking=GENERIC_STATE_DATABASE.arb_state.get("CityWatchPlugin", {}).get(
                    "CityWatchPlugin_auto_rank", AUTO_RANK_DEFAULT),
                city_watch_kill_ranking=GENERIC_STATE_DATABASE.arb_state.get("CityWatchPlugin", {}).get(
                    "CityWatchPlugin_city_watch_kills_rankup", CITY_WATCH_KILLS_RANKUP_DEFAULT)
            )
            for e in events:
                city_watch_rank_manager.add_event(e)
            messages += city_watch_rank_manager.generate_new_ranks_if_necessary()

        for e in events:
            wanted_manager.add_event(e)

        wanted_players = wanted_manager.get_live_wanted_players(city_watch=False)
        wanted_city_watch = wanted_manager.get_live_wanted_players(city_watch=True)
        wanted_player_deaths = wanted_manager.get_wanted_player_deaths(city_watch=False)
        wanted_city_watch_deaths = wanted_manager.get_wanted_player_deaths(city_watch=True)

        data.setdefault(self.identifier, {})["wanted"] = wanted_players
        data[self.identifier]["corrupt"] = wanted_city_watch
        data[self.identifier]["wanted_deaths"] = wanted_player_deaths
        data[self.identifier]["corrupt_deaths"] = wanted_city_watch_deaths

        pages.append((WANTED_NAVBAR_ENTRY, "wanted.html"))

        messages.append(Label("[WANTED] Success!"))
        return messages

    def on_hook_respond(self, hook: str, html_response, data) -> List[HTMLComponent]:
        if hook == "SRCFPlugin_email":
            events = list(EVENTS_DATABASE.events.values())
            events.sort(key=lambda event: event.datetime)

            wanted_manager = WantedManager()
            for e in events:
                wanted_manager.add_event(e)

            wanted_data = wanted_manager.get_live_wanted_players(city_watch=False)
            corrupt_data = wanted_manager.get_live_wanted_players(city_watch=True)

            email_list: List[Email] = data
            for email in email_list:
                recipient = email.recipient.identifier
                crime_data = wanted_data.get(recipient, corrupt_data.get(recipient))
                last_emailed_crime = email.recipient.__last_emailed_crime
                content = ""
                require_send = False
                if crime_data:
                    content = (f"You are currently {'WANTED' if recipient in wanted_data else 'CORRUPT'}.\n" 
                               f"Reason: {crime_data['crime']}\n"
                               f"Redemption conditions: {crime_data['redemption']}")
                    require_send = crime_data != last_emailed_crime
                elif last_emailed_crime:
                    content = ("You have been REDEEMED and are no longer on the "
                              f"{'corrupt' if email.recipient.is_city_watch else 'wanted'} list.")
                    require_send = crime_data != last_emailed_crime

                if content:
                    email.add_content(
                        self.identifier,
                        content=content,
                        require_send=require_send,
                    )
                    # the component is named confusingly. here, True = *do* send emails!
                    if html_response.get("SRCFPlugin_dry_run", True):
                        email.recipient.__last_emailed_crime = crime_data
        return []
