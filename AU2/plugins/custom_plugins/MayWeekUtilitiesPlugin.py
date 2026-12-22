from collections import defaultdict
import dataclasses
import datetime
import functools
from typing import DefaultDict, Dict, List, Optional, Sequence, Set

from AU2 import ROOT_DIR
from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.database.EventsDatabase import EVENTS_DATABASE
from AU2.database.GenericStateDatabase import GENERIC_STATE_DATABASE
from AU2.database.model import Event, Assassin
from AU2.html_components import HTMLComponent
from AU2.html_components.DependentComponents.AssassinDependentFloatEntry import AssassinDependentFloatEntry
from AU2.html_components.DependentComponents.AssassinDependentTransferEntry import AssassinDependentTransferEntry
from AU2.html_components.DependentComponents.KillDependentSelector import KillDependentSelector
from AU2.html_components.DependentComponents.AssassinDependentInputWithDropdown import AssassinDependentInputWithDropDown
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.DefaultNamedSmallTextbox import DefaultNamedSmallTextbox
from AU2.html_components.SimpleComponents.FloatEntry import FloatEntry
from AU2.html_components.SimpleComponents.IntegerEntry import IntegerEntry
from AU2.html_components.SimpleComponents.Label import Label
from AU2.html_components.SimpleComponents.LargeTextEntry import LargeTextEntry
from AU2.html_components.SimpleComponents.InputWithDropDown import InputWithDropDown
from AU2.html_components.SimpleComponents.SelectorList import SelectorList
from AU2.html_components.SimpleComponents.Table import Table
from AU2.plugins.AbstractPlugin import AbstractPlugin, AttributePairTableRow, ConfigExport, Export, NavbarEntry
from AU2.plugins.CorePlugin import registered_plugin
from AU2.plugins.constants import WEBPAGE_WRITE_LOCATION
from AU2.plugins.util.date_utils import get_now_dt
from AU2.plugins.util.render_utils import Chapter, generate_news_pages, get_color, Manager
from AU2.plugins.util.WantedManager import WantedManager


HEX_COLS = [
    '#00A6A3', '#26CCC8', '#008B8A', '#B69C1F',
    '#D1B135', '#5B836E', '#7A9E83', '#00822b',
    '#00A563', '#FFA44D', '#CC6C1E', '#37b717',
    '#27B91E', '#1F9E1A', '#3DC74E', '#00c6c3',
    '#b7a020', '#637777', '#f28110'
]

CREW_COLOR_TEMPLATE = 'style="background-color:{HEX}"'
ENTRY_TEMPLATE = "<td {CREW_COLOR}>{VALUE}</td>"
HDR_TEMPLATE = "<th>{HEADING}</th>"
PLAYER_ROW_TEMPLATE = "<tr><td>{REAL_NAME}</td><td>{PLAYER_TYPE}</td><td>{ADDRESS}</td><td>{COLLEGE}</td><td>{WATER_STATUS}</td><td>{NOTES}</td></tr>"
PSEUDONYM_ROW_TEMPLATE = ("<tr><td {CREW_COLOR}>{PSEUDONYM}</td>"
                         "{POINTS_ENTRY}"
                         "{MULTIPLIER_ENTRY}"
                         "{TEAM_ENTRY}</tr>")

MAYWEEK_PLAYERS_NAVBAR_ENTRY = NavbarEntry("mw-players.html", "Players", -2)

MAYWEEK_PLAYERS_TEMPLATE_PATH = ROOT_DIR / "plugins" / "custom_plugins" / "html_templates" / "may_week_utils_players.html"
with open(MAYWEEK_PLAYERS_TEMPLATE_PATH, "r", encoding="utf-8", errors="ignore") as F:
    MAYWEEK_PLAYERS_TEMPLATE = F.read()

MAYWEEK_NEWS_TEMPLATE_PATH = ROOT_DIR / "plugins" / "custom_plugins" / "html_templates" / "may_week_utils_news.html"
with open(MAYWEEK_NEWS_TEMPLATE_PATH, "r", encoding="utf-8", errors="ignore") as F:
    MAYWEEK_NEWS_TEMPLATE = F.read()

@dataclasses.dataclass
class ScoringParameter:
    name: str
    default_value: int
    description: str

    def identifier(self) -> str:
        return f"may_week_scoring_{self.name}"

@registered_plugin
class MayWeekUtilitiesPlugin(AbstractPlugin):
    """
    This is a generic May Week plugin to support common May Week game features.

    **Casual players**: This is a cosmetic change; there is no City Watch in May Week,
              so this plugin reinterprets members of the city watch as 'casual' players.

    **Teams**: Any number of players can be part of a team. Kills can be made as part
               of a team and points will be shared across all players (and bonus points
               added)

    **Multipliers**: Players can earn point multipliers (e.g., Capodecina, compasses)
                     at the umpire's discretion. These award bonus points for kills.

    **Scoring**: May Week scoring is bespoke and is a fixed function of the above.
    """
    def __init__(self):
        super().__init__(type(self).__name__)

        self.gimmick_names = {
            "teams": "Teams",
            "multipliers": "Multipliers",
            "investment": "Temporary/Permanent Points",
        }

        self.point_type_names = {
            "temp_points": "Temporary Points",
            "perm_points": "Permanent Points",
            "total_points": "Total Points",
        }

        self.html_ids = {
            "Team Names": self.identifier + "_team_names",
            "Gimmicks": self.identifier + "_gimmicks",
            "Share Multipliers?": self.identifier + "_share_multipliers",
            "Investment %": self.identifier + "_investment_pct",
            "Deplete Permanent Points?": self.identifier + "_deplete_perm_pts",
            "Perm Points Floor": self.identifier + "_perm_pts_floor",
            "Visible Points": self.identifier + "_visible_points",
            "Assassins": self.identifier + "_assassins",
            "Team ID": self.identifier + "_team_id",
            "Team Changes": self.identifier + "_team_changes",
            "Multiplier Transfer": self.identifier + "_multiplier_transfer",
            "Kills as Team": self.identifier + "_kills_as_team",
            "BS Points": self.identifier + "_bs_points",
            "Event Secret ID": self.identifier + "_event_secret_id",
            "Event": self.identifier + "_event_id",
        }

        self.plugin_state = {
            "Team Names": "team_names",
            "Gimmick Map": "gimmick_map",
            "Share Multipliers?": "share_multipliers",
            "Investment %": "investment_pct",
            "Invest first?": "invest_first",
            "Deplete Permanent Points?": "deplete_perm_pts",
            "Perm Points Floor": "perm_pts_floor",
            "Visible Points": "visible_points",
            "Team Members": "team_members",
            "Team Changes": "team_changes",
            "Multiplier Transfers": "multiplier_transfers",
            "Kills as Team": "kills_as_team",
            "BS Points": "bs_points",
        }

        self.ps_defaults = {
            "Team Names": ["Team 1", "Team 2", "Team 3"],
            "Gimmick Map": {},
            "Share Multipliers?": False,
            "Investment %": 0,
            "Invest first?": True,
            "Deplete Permanent Points?": True,
            "Perm Points Floor": None,
            "Visible Points": list(self.point_type_names)
        }

        self.cosmetics = [
            "Multiplier",
            "Teams",
            "Points",
            "Temporary Points",
            "Permanent Points",
            "Total Points",
        ]
        self.html_ids.update({k: self.identifier + "_" + k.lower() for k in self.cosmetics})
        self.plugin_state.update({k: k.lower() for k in self.cosmetics})

        self.scoring_parameters = [
            ScoringParameter(
                name="starting_score_casual",
                default_value=0,
                description="Sc = starting score of casual players"
            ),
            ScoringParameter(
                name="starting_score_full",
                default_value=10,
                description="Sf = starting score of full players"
            ),
            ScoringParameter(
                name="death_penalty_pct",
                default_value=35,
                description="d = % of points lost by a player when they die"
            ),
            ScoringParameter(
                name="death_penalty_fixed",
                default_value=1,
                description="D = Fixed number of points lost by player when they die"
            ),
            ScoringParameter(
                name="wanted_penalty_pct",
                default_value=0,
                description="wd = % of points additionally lost by a Wanted player when they die"
            ),
            ScoringParameter(
                name="wanted_penalty_fixed",
                default_value=0,
                description="Wd = Fixed number of additional penalty points lost by a Wanted player when they die"
            ),
            ScoringParameter(
                name="kill_bonus_pct",
                default_value=35,
                description="b = % of victim's points gained by the killer"
            ),
            ScoringParameter(
                name="kill_bonus_fixed",
                default_value=1,
                description="B = Fixed points awarded for each kill"
            ),
            ScoringParameter(
                name="wanted_bonus_pct",
                default_value=0,
                description="wb = % of a Wanted victim's points additionally gained by the killer"
            ),
            ScoringParameter(
                name="wanted_bonus_fixed",
                default_value=0,
                description="Wb = Fixed bonus points awarded for each kill of a Wanted player"
            ),
            ScoringParameter(
                name="team_bonus_pct",
                default_value=15,
                description="t = % of victim's points additionally gained by the killer when the kill is made with a team"
            ),
            ScoringParameter(
                name="team_bonus_fixed",
                default_value=1,
                description="T = Fixed bonus points awarded when kills are made with a team"
            ),
            ScoringParameter(
                name="multiplier_bonus_pct",
                default_value=25,
                description="m = % of victim's points additionally gained by the killer when they kill with a multiplier"
            ),
            ScoringParameter(
                name="multiplier_bonus_fixed",
                default_value=1,
                description="M = Fixed bonus points awarded when kills are made with a multiplier"
            ),
            ScoringParameter(
                name="multiple_kill_penalty_pct",
                default_value=100,
                description="pk = % multiplier to apply to the points awarded to the killer (after bonuses) for each "
                            "time the killer has killed the victim previously"
            ),
            ScoringParameter(
                name="multiple_death_mitigation_pct",
                default_value=100,
                description="pv = % multiplier to apply to the points lost by the victim (after bonuses) for each "
                            "time the killer has killed them previously"
            ),
        ]
        self.html_ids.update({param.name: self.identifier + "_" + param.name.lower() for param in self.scoring_parameters})
        self.plugin_state.update({param.name: param.identifier() for param in self.scoring_parameters})

        for p in self.scoring_parameters:
            self.ps_defaults[p.name] = p.default_value

        self.formula_explanation = (
            "The scoring formula for each kill is defined as follows:",
            "Let V be the victim's (temporary) points prior to the kill."
            "Let I_w = 1 if the victim is Wanted, 0 otherwise.",
            "Let I_t = 1 if the kill was made as a team kill, 0 otherwise.",
            "Let I_m = 1 if the killer was benefiting from a Multiplier, 0 otherwise.",
            "Let n be the number of times the killer has previously killed this victim.",
            "Then (temporary) points GAINED by the killer = ((b*V + B) + I_w * (wb*V + Wb) + I_t * (t*V + T) + I_m * (m*V + M)) * (pk ** n)",
            "And (temporary) points LOST by the victim = ((d*V + D) + I_w * (wd * V + Wd)) * (pv ** n)",
            "(where ** denotes exponentiation).",
        )

        self.exports = [
            Export(
                "may_week_crews_summary",
                "May Week -> Teams Summary",
                self.ask_teams_summary,
                self.answer_teams_summary
            )
        ]

        self.config_exports = [
            ConfigExport(
                identifier="may_week_set_gimmicks",
                display_name="May Week -> Enable/disable MW gimmicks",
                ask=self.ask_set_gimmicks,
                answer=self.answer_set_gimmicks
            ),
            ConfigExport(
                identifier="may_week_set_team_names",
                display_name="May Week -> Rename Teams",
                ask=self.ask_name_teams,
                answer=self.answer_name_teams
            ),
            ConfigExport(
                identifier="may_week_enable_multiplier_team_sharing",
                display_name="May Week -> Enable/disable multiplier team sharing",
                ask=self.ask_enable_multiplier_team_sharing,
                answer=self.answer_enable_multiplier_team_sharing
            ),
            ConfigExport(
                identifier="may_week_config_perm_points",
                display_name="May Week -> Configure Permanent Points",
                ask=self.ask_config_perm_points,
                answer=self.answer_config_perm_points,
            ),
            ConfigExport(
                identifier="may_week_cosmetics",
                display_name="May Week -> Tweak Cosmetics",
                ask=self.ask_tweak_cosmetics,
                answer=self.answer_tweak_cosmetics
            ),
            ConfigExport(
                identifier="may_week_scoring_parameters",
                display_name="May Week -> Set Scoring Parameters",
                ask=self.ask_set_scoring_params,
                answer=self.answer_set_scoring_params
            )
        ]

        class TeamManager:
            """Helps keep track of teams"""
            def __init__(self):
                self.member_to_team: DefaultDict[str, Optional[int]] = defaultdict(lambda: None)

            def add_event(TeamManager_self, e: Event):
                nonlocal self
                team_memb_changes = self.eps_get(e, "Team Changes", {})
                TeamManager_self.member_to_team.update(team_memb_changes)
                TeamManager_self.team_to_member_map.cache_clear()

            def process_events_until(self, last: Optional[Event] = None) -> "TeamManager":
                for e in EVENTS_DATABASE.events_chronologically(last=last):
                    self.add_event(e)
                return self

            @functools.cache
            def team_to_member_map(self) -> DefaultDict[Optional[int], Set[str]]:
                """Produces the 'inverse' of member_to_team, i.e. a map from teams to sets of assassin identifiers"""
                memb_map = defaultdict(lambda: set())
                for a, c in self.member_to_team.items():
                    if c is not None:  # stop individuals being grouped into a team
                        memb_map[c].add(a)
                return memb_map
        self.TeamManager = TeamManager

    def gsdb_get(self, plugin_state_id, default = None):
        return GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get(
            self.plugin_state[plugin_state_id],
            self.ps_defaults.get(plugin_state_id, default)
        )

    def gsdb_set(self, plugin_state_id, data):
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {})[self.plugin_state[plugin_state_id]] = data

    def eps_get(self, e: Event, plugin_state_id, default):
        return e.pluginState.get(self.identifier, {}).get(self.plugin_state[plugin_state_id], default)

    def eps_set(self, e: Event, plugin_state_id, data):
        e.pluginState.setdefault(self.identifier, {})[self.plugin_state[plugin_state_id]] = data

    def ask_set_gimmicks(self) -> List[HTMLComponent]:
        return [
            SelectorList(
                identifier=self.html_ids["Gimmicks"],
                title="Which May Week features should be enabled?",
                options=[(v, k) for k, v in self.gimmick_names.items()],
                defaults=[k for k, v in self.gsdb_get("Gimmick Map", {}).items() if v]
            )
        ]

    def answer_set_gimmicks(self, html_response) -> List[HTMLComponent]:
        gimmicks = html_response[self.html_ids["Gimmicks"]]
        self.gsdb_set("Gimmick Map", {ident: True for ident in gimmicks})
        return [
            Label("[MAY WEEK] Enabled: " + ', '.join(self.gimmick_names[ident] for ident in gimmicks))
        ]

    def ask_enable_multiplier_team_sharing(self):
        return [
            Checkbox(
                title="Should multipliers be shared within teams?",
                identifier=self.html_ids["Share Multipliers?"],
                checked=self.gsdb_get("Share Multipliers?", self.ps_defaults["Share Multipliers?"])
            )
        ]

    def answer_enable_multiplier_team_sharing(self, html_response):
        enabled = html_response[self.html_ids["Share Multipliers?"]]
        self.gsdb_set("Share Multipliers?", enabled)
        return [
            Label("Team multiplier sharing is now: " + "enabled" if enabled else "disabled")
        ]

    def ask_config_perm_points(self):
        return [
            FloatEntry(
                title="% of Temporary Points to convert into Permanent Points when investing",
                identifier=self.html_ids["Investment %"],
                default=self.gsdb_get("Investment %"),
            ),
            Checkbox(
                title="Transfer Permanent Points back to Temporary Points if the latter falls below 0?",
                identifier=self.html_ids["Deplete Permanent Points?"],
                checked=self.gsdb_get("Deplete Permanent Points?"),
            ),
            FloatEntry(
                title="Floor for Permanent Points (Permanent Points will not be allowed to decrease below this value; "
                      "leave blank for no floor)",
                identifier=self.html_ids["Perm Points Floor"],
                default=self.gsdb_get("Perm Points Floor"),
                optional=True,
            ),
            SelectorList(
                title="Which types of points should be shown in the player list?",
                identifier=self.html_ids["Visible Points"],
                options=[(v, k) for k, v in self.point_type_names.items()],
                defaults=self.gsdb_get("Visible Points"),
            )
        ]

    def answer_config_perm_points(self, html_response):
        investment_pct = html_response[self.html_ids["Investment %"]]

        if investment_pct < 0 or investment_pct > 100:
            return [Label(f"[ERROR] Cannot invest {investment_pct}% of temporary points!")]

        deplete_perm_pts = html_response[self.html_ids["Deplete Permanent Points?"]]
        perm_pts_floor = html_response[self.html_ids["Perm Points Floor"]]
        visible_point_types = html_response[self.html_ids["Visible Points"]]

        self.gsdb_set("Investment %", investment_pct)
        self.gsdb_set("Deplete Permanent Points?", deplete_perm_pts)
        self.gsdb_set("Perm Points Floor", perm_pts_floor)
        self.gsdb_set("Visible Points", visible_point_types)

        # TODO: more informative message
        return [Label("[MAY WEEK] Configured permanent points.")]

    def ask_name_teams(self):
        existing_ranks: List[str] = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
        default_text = ("# Enter team names each on a new line.\n"
                        "# Lines starting with hashtags will be ignored.\n"
                        "# Note that each team is identified by its position in this list, so if editing team names "
                        "during a game, only add new teams to the *end* of this list.\n")
        return [
            LargeTextEntry(
                title="Rename teams",
                identifier=self.html_ids["Team Names"],
                default=default_text + "\n".join(existing_ranks)
            )
        ]

    def answer_name_teams(self, html_response):
        team_list = list(
            filter(lambda t: t.strip() and not t.strip().startswith("#") ,
                html_response[self.html_ids["Team Names"]].split("\n")))
        if not team_list:
            return [Label("ERROR! You must specify at least one team. (They can't start with #.)")]
        self.gsdb_set("Team Names", team_list)
        return [Label(f"SUCCESS! New teams: {team_list}")]

    def ask_tweak_cosmetics(self):
        return [
            DefaultNamedSmallTextbox(
                identifier=self.html_ids[cosmetic],
                title=f"What do you want to call {cosmetic}?",
                default=self.gsdb_get(cosmetic, cosmetic)
            ) for cosmetic in self.cosmetics
        ]

    def answer_tweak_cosmetics(self, html_response):
        for cosmetic in self.cosmetics:
            self.gsdb_set(cosmetic, html_response[self.html_ids[cosmetic]])

        return [
            Label(f"{cosmetic} will now be displayed as {html_response[self.html_ids[cosmetic]]}! (in generated pages)")
            for cosmetic in self.cosmetics
        ]

    def ask_set_scoring_params(self):
        return [
            *(Label(t) for t in self.formula_explanation),  # need separate label for each line
            *(IntegerEntry(
                title=param.description,
                default=self.gsdb_get(param.name, param.default_value),
                identifier=self.html_ids[param.name]
            ) for param in self.scoring_parameters),
        ]

    def answer_set_scoring_params(self, html_response):
        for param in self.scoring_parameters:
            self.gsdb_set(param.name, html_response[self.html_ids[param.name]])

        return [
            Label(title=f"Parameter {param.name} set to {html_response[self.html_ids[param.name]]}")
            for param in self.scoring_parameters
        ]

    def ask_teams_summary(self) -> List[HTMLComponent]:
        return [
            InputWithDropDown(identifier=self.html_ids["Event"],
                              title="Select the event AFTER which to view team status",
                              options=[
                                  (e.text_display(),
                                   e.identifier)
                                  for e in reversed(EVENTS_DATABASE.events_chronologically())
                              ])
        ]

    def answer_teams_summary(self, html_response) -> List[HTMLComponent]:
        teams_str = self.get_cosmetic_name("Teams").capitalize()
        multiplier_str = self.get_cosmetic_name("Multiplier").capitalize()

        event = EVENTS_DATABASE.get(html_response[self.html_ids["Event"]])

        team_manager = self.TeamManager().process_events_until(event)
        team_to_members = team_manager.team_to_member_map()
        team_names = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
        multiplier_owners = self.get_multiplier_owners(after=event)
        rows = []
        for team_id, team_name in sorted(enumerate(team_names), key=lambda x: x[1]):
            members = team_to_members[team_id]
            for member in members:
                rows.append([team_name, member, "Y" if member in multiplier_owners else ""])
                # "merge" rows in the team name
                team_name = ""
        return [
            Table(
                rows or [[]],
                headings=[teams_str.ljust(50), "Members".ljust(50), multiplier_str]
            )
        ]

    def render_assassin_summary(self, assassin: Assassin) -> List[AttributePairTableRow]:
        gimmick_map = self.gsdb_get("Gimmick Map")
        teams_enabled = gimmick_map.get("teams", False)
        split_scores = gimmick_map.get("investment", False)
        multipliers_enabled = gimmick_map.get("multipliers", False)
        team_manager = self.TeamManager()
        temp_scores, perm_scores = self.calculate_scores(team_manager=team_manager)

        score_str = self.get_cosmetic_name("Points")
        score = temp_scores[assassin.identifier] + perm_scores[assassin.identifier]
        response = [(score_str, score)]
        if split_scores:
            temp_score_str = self.get_cosmetic_name("Temporary Points")
            perm_score_str = self.get_cosmetic_name("Permanent Points")
            response.extend((
                (temp_score_str, temp_scores[assassin.identifier]),
                (perm_score_str, perm_scores[assassin.identifier]),
            ))

        if teams_enabled:
            team_str = self.get_cosmetic_name("Teams").capitalize()
            team_names = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
            team = team_manager.member_to_team[assassin.identifier]
            team_name = team_names[team] if team is not None else "(Individual)"
            response.extend(((team_str, team_name),))

        if multipliers_enabled:
            multiplier_str = self.get_cosmetic_name("Multiplier").lower()
            multiplier_owners = self.get_multiplier_owners()
            multiplier_beneficiaries = self.get_multiplier_beneficiaries(multiplier_owners, team_manager)
            response.extend((
                (f"Has {multiplier_str}", "Y" if assassin.identifier in multiplier_owners else "N"),
                (f"Benefits from {multiplier_str}", "Y" if assassin.identifier in multiplier_beneficiaries else "N"),
            ))
        return response

    def render_event_summary(self, event: Event) -> List[AttributePairTableRow]:
        response = []

        team_names = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
        team_str = self.get_cosmetic_name("Teams").capitalize()
        for i, (a_id, t_id) in enumerate(self.eps_get(event, "Team Changes", {}).items()):
            a = ASSASSINS_DATABASE.get(a_id)
            change_str = f"{a.snapshot()} " + (
                f"joins {team_names[t_id]}" if t_id is not None
                else "goes it alone"
            )
            response.append((f"{team_str} Change {i+1}", change_str))
        for i, (killer_id, victim_id) in enumerate(self.eps_get(event, "Kills as Team", [])):
            killer = ASSASSINS_DATABASE.get(killer_id)
            victim = ASSASSINS_DATABASE.get(victim_id)
            response.append((f"{team_str} Kill {i+1} ", f"{killer.snapshot()} kills {victim.snapshot()}"))

        multiplier_str = self.get_cosmetic_name("Multiplier").capitalize()
        for i, (old_owner, receiver) in enumerate(self.eps_get(event, "Multiplier Transfers", [])):
            a1 = ASSASSINS_DATABASE.get(old_owner).snapshot() if old_owner is not None else "None"
            a2 = ASSASSINS_DATABASE.get(receiver).snapshot() if receiver is not None else "None"
            response.append((f"{multiplier_str} Transfer {i+1}", f"{a1} -> {a2}"))

        for i, (a_id, points) in enumerate(self.eps_get(event, "BS Points", {}).items()):
            a = ASSASSINS_DATABASE.get(a_id)
            response.append((f"BS Points for {a.snapshot()}", f"{points}"))

        return response

    def get_cosmetic_name(self, name: str) -> str:
        return self.gsdb_get(name, name)

    def get_multiplier_owners(self, after: Optional[Event] = None) -> List[str]:
        owners = set()
        for event in EVENTS_DATABASE.events_chronologically(last=after):
            key = self.plugin_state["Multiplier Transfers"]
            for (loser, gainer) in event.pluginState.get(self.identifier, {}).get(key, []):
                if loser is not None and loser in owners:
                    owners.remove(loser)
                if gainer is not None:
                    owners.add(gainer)
        return list(owners)

    def get_multiplier_beneficiaries(self, multiplier_owners: List[str], team_manager) -> List[str]:
        gimmick_map = self.gsdb_get("Gimmick Map")
        if not gimmick_map.get("multipliers", False):
            return []
        teams_enabled = gimmick_map.get("teams", False)
        if teams_enabled:
            member_to_team = team_manager.member_to_team
            team_to_members = team_manager.team_to_member_map()

        multiplier_beneficiaries = multiplier_owners
        # gives all players on a team with a holder of a multiplier,
        # for the case of shared multipliers
        sharing_multipliers = teams_enabled and self.gsdb_get("Share Multipliers?", self.ps_defaults["Share Multipliers?"])
        if sharing_multipliers:
            multiplier_beneficiaries = [
                member for owner in multiplier_owners for member in team_to_members[member_to_team[owner]]
            ]
        return multiplier_beneficiaries

    def on_event_request_create(self) -> List[HTMLComponent]:
        gimmick_map = self.gsdb_get("Gimmick Map")
        multiplier_str = self.get_cosmetic_name("Multiplier").lower()
        multipliers_enabled = gimmick_map.get("multipliers", False)
        teams_str = self.get_cosmetic_name("Teams").lower()
        teams_enabled = gimmick_map.get("teams", False)
        team_names = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
        return [
            Dependency(
                dependentOn="CorePlugin_assassin_pseudonym",
                htmlComponents=[
                    AssassinDependentFloatEntry(
                        pseudonym_list_identifier="CorePlugin_assassin_pseudonym",
                        identifier=self.html_ids["BS Points"],
                        title="[MAY WEEK] Want to award any BS points?",
                    ),
                    *(
                        (
                            Label(f"[MAY WEEK] WARNING! Changing this will not play nicely if the {multiplier_str} has "
                                  f"already transferred again after this!"),
                            AssassinDependentTransferEntry(
                                assassins_list_identifier="CorePlugin_assassin_pseudonym",
                                identifier=self.html_ids["Multiplier Transfer"],
                                owners=[],  # cannot determine for now...
                                title=f"[MAY WEEK] Any {multiplier_str} transfers?",
                                transfer_item_name=multiplier_str,
                            ),
                        ) if multipliers_enabled else ()
                    ),

                    *(AssassinDependentInputWithDropDown(
                        pseudonym_list_identifier="CorePlugin_assassin_pseudonym",
                        identifier=self.html_ids["Team Changes"],
                        title=f"[MAY WEEK] Select players who changed {teams_str} "
                              f"(note: this will be considered to have happened *before* any kills)",
                        options=[("(Individual)", None), *((name, i) for i, name in enumerate(team_names))],
                    ) for _ in range(teams_enabled)),
                    *(Dependency(
                        dependentOn="CorePlugin_kills",
                        htmlComponents=[
                            KillDependentSelector(
                                identifier=self.html_ids["Kills as Team"],
                                kills_identifier="CorePlugin_kills",
                                title=f"[MAY WEEK] Which kills were made in a {teams_str}, for the purposes of scoring?",
                            )
                        ]
                    ) for _ in range(teams_enabled))
                ]
            ),
        ]

    def on_event_create(self, e: Event, html_response) -> List[HTMLComponent]:
        if self.html_ids["Multiplier Transfer"] in html_response:
            self.eps_set(e, "Multiplier Transfers", html_response[self.html_ids["Multiplier Transfer"]])
        self.eps_set(e, "BS Points",  html_response[self.html_ids["BS Points"]])
        if self.html_ids["Kills as Team"] in html_response:
            self.eps_set(e, "Kills as Team", html_response[self.html_ids["Kills as Team"]])
        if self.html_ids["Team Changes"] in html_response:
            self.eps_set(e, "Team Changes", html_response[self.html_ids["Team Changes"]])
        return [Label("[MAY WEEK] Success!")]

    def on_event_request_update(self, e: Event) -> List[HTMLComponent]:
        gimmick_map = self.gsdb_get("Gimmick Map")
        multiplier_str = self.get_cosmetic_name("Multiplier").lower()
        multipliers_enabled = gimmick_map.get("multipliers", False)
        teams_str = self.get_cosmetic_name("Teams").lower()
        teams_enabled = gimmick_map.get("teams", False)
        team_names = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
        return [
            Dependency(
                dependentOn="CorePlugin_assassin_pseudonym",
                htmlComponents=[
                    AssassinDependentFloatEntry(
                        pseudonym_list_identifier="CorePlugin_assassin_pseudonym",
                        identifier=self.html_ids["BS Points"],
                        title="Want to award any BS points?",
                        default=self.eps_get(e, "BS Points", {})
                    ),
                    *(
                        (
                            Label(f"[MAY WEEK] WARNING! Changing this will not play nicely if the {multiplier_str} has "
                                  f"already transferred again after this!"),
                            AssassinDependentTransferEntry(
                                assassins_list_identifier="CorePlugin_assassin_pseudonym",
                                identifier=self.html_ids["Multiplier Transfer"],
                                owners=[], # cannot determine for now...
                                title=f"[MAY WEEK] Any {multiplier_str} transfers?",
                                default=self.eps_get(e, "Multiplier Transfers", []),
                                transfer_item_name=multiplier_str,
                            ),
                        ) if multipliers_enabled else ()
                    ),
                    *(AssassinDependentInputWithDropDown(
                        pseudonym_list_identifier="CorePlugin_assassin_pseudonym",
                        identifier=self.html_ids["Team Changes"],
                        title=f"[MAY WEEK] Select players who changed {teams_str}",
                        options=[("(Individual)", None), *((name, i) for i, name in enumerate(team_names))],
                        default=self.eps_get(e, "Team Changes", {})
                    ) for _ in range(teams_enabled)),
                    *(Dependency(
                        dependentOn="CorePlugin_kills",
                        htmlComponents=[
                            KillDependentSelector(
                                identifier=self.html_ids["Kills as Team"],
                                kills_identifier="CorePlugin_kills",
                                title=f"[MAY WEEK] Which kills were made in a {teams_str}, for the purposes of scoring?",
                                default=self.eps_get(e, "Kills as Team", [])
                            )
                        ]
                    ) for _ in range(teams_enabled))
                ]
            ),
        ]

    def on_event_update(self, e: Event, html_response) -> List[HTMLComponent]:
        if self.html_ids["Multiplier Transfer"] in html_response:
            self.eps_set(e, "Multiplier Transfers", html_response[self.html_ids["Multiplier Transfer"]])
        self.eps_set(e, "BS Points",  html_response[self.html_ids["BS Points"]])
        if self.html_ids["Kills as Team"] in html_response:
            self.eps_set(e, "Kills as Team", html_response[self.html_ids["Kills as Team"]])
        if self.html_ids["Team Changes"] in html_response:
            self.eps_set(e, "Team Changes", html_response[self.html_ids["Team Changes"]])
        return [Label("[MAY WEEK] Success!")]

    def calculate_scores(self, team_manager = None) -> (Dict[str, float], Dict[str, float]):
        """
        Returns:
            (temporary points, permanent points)
        """
        d = self.gsdb_get("death_penalty_pct", 0) / 100
        D = self.gsdb_get("death_penalty_fixed", 0)
        wd = self.gsdb_get("wanted_penalty_pct", 0) / 100
        Wd = self.gsdb_get("wanted_penalty_fixed", 0)
        b = self.gsdb_get("kill_bonus_pct", 0) / 100
        B = self.gsdb_get("kill_bonus_fixed", 0)
        wb = self.gsdb_get("wanted_bonus_pct", 0) / 100
        Wb = self.gsdb_get("wanted_bonus_fixed", 0)
        t = self.gsdb_get("team_bonus_pct", 0) / 100
        T = self.gsdb_get("team_bonus_fixed", 0)
        m = self.gsdb_get("multiplier_bonus_pct", 0) / 100
        M = self.gsdb_get("multiplier_bonus_fixed", 0)
        Sc = self.gsdb_get("starting_score_casual", 0)
        Sf = self.gsdb_get("starting_score_full", 0)

        invest_prop = self.gsdb_get("Investment %") / 100

        pk = self.gsdb_get("multiple_kill_penalty_pct", 100) / 100
        pv = self.gsdb_get("multiple_death_mitigation_pct", 100) / 100

        wanted_manager = WantedManager()
        wanted_manager.activated = True
        # passing a team manager allows us to extract team information after this function runs
        team_manager = team_manager or self.TeamManager()


        temp_scores: Dict[str, float] = {a.identifier: Sf if not a.is_city_watch else Sc for a in ASSASSINS_DATABASE.get_filtered(
            include_hidden = lambda _: True  # probably not necessary in May Week (since no resurrection as city watch),
                                             # but just in case...
        )}

        perm_scores: Dict[str, float] = defaultdict(lambda: 0)

        previous_kills: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(lambda: 0))  # map { identifier: {victim: times killed}}
        day_investers: Dict[datetime.date, Set[str]] = defaultdict(set) # map { day: set of players who invested}

        multiplier_owners = set()
        gimmick_map = self.gsdb_get("Gimmick Map")
        teams_enabled = gimmick_map.get("teams", False)
        multipliers_enabled = gimmick_map.get("multipliers", False)
        team_multiplier_sharing_enabled = (
                teams_enabled and multipliers_enabled
                and self.gsdb_get("Share Multipliers?", self.ps_defaults["Share Multipliers?"])
        )
        split_scores = gimmick_map.get("investment", False)
        deplete_perm_pts = split_scores and self.gsdb_get("Deplete Permanent Points?")
        perm_pts_floor = self.gsdb_get("Perm Points Floor")

        for e in EVENTS_DATABASE.events_chronologically():
            kills_made_as_team = self.eps_get(e, "Kills as Team", [])
            bs_points = self.eps_get(e, "BS Points", {}).items()

            # update team memberships
            team_manager.add_event(e)
            member_to_team = team_manager.member_to_team
            team_to_members = team_manager.team_to_member_map()

            if split_scores:
                date = e.datetime.date()
                for (killer, victim) in e.kills:
                    if not killer: # ignore thunderbolts
                        continue
                    if killer not in day_investers[date] and previous_kills[killer][victim] == 0:
                        to_invest = temp_scores[killer] * invest_prop
                        temp_scores[killer] -= to_invest
                        perm_scores[killer] += to_invest
                        day_investers[date].add(killer)

            # updates happen atomically, so we calculate them as a batch and then add them back in
            point_deltas = {player: bs_allotment for (player, bs_allotment) in bs_points}

            for (killer, victim) in e.kills:
                is_wanted = int(wanted_manager.is_player_wanted(victim, e.datetime))
                V = temp_scores[victim]

                if killer:
                    is_as_team = int(teams_enabled and (killer, victim) in kills_made_as_team)
                    is_with_multiplier = multipliers_enabled and killer in multiplier_owners
                    if team_multiplier_sharing_enabled and not is_with_multiplier:
                        # check whether the killer is in the same team as someone with a multiplier
                        is_with_multiplier = any(
                            memb in multiplier_owners for memb in team_to_members[member_to_team[killer]])
                    is_with_multiplier = int(is_with_multiplier)
                    point_deltas[killer] = point_deltas.get(killer, 0) + (
                        V * b + B
                        + is_wanted * (V * wb + Wb)
                        + is_as_team * (V * t + T)
                        + is_with_multiplier * (V * m + M)
                    ) * (pk ** previous_kills[killer][victim])

                # we treat thunderbolts as any other kill from the perspective of the victim
                # however, it is better to use BS points to apply penalties to players...
                point_deltas[victim] = point_deltas.get(victim, 0) - (
                    V * d + D
                    + is_wanted * (V * wd + Wd)
                ) * (pv ** previous_kills[killer][victim])

                previous_kills[killer][victim] += 1

            # resolve deltas once all worked out
            for player in point_deltas:
                # keep temp points >= 0, as killing a player with negative points would lose you points!
                new_score = temp_scores[player] + point_deltas[player]
                if new_score < 0:
                    if deplete_perm_pts:
                        new_perm_score = perm_scores[player] + new_score
                        if perm_pts_floor is not None:
                            new_perm_score = max(new_perm_score, perm_pts_floor)
                        perm_scores[player] = new_perm_score
                    new_score = 0
                temp_scores[player] = new_score

            # work out any multiplier transfers
            for (loser, gainer) in e.pluginState.get(self.identifier, {}).get(self.plugin_state["Multiplier Transfers"], []):
                if loser is not None and loser in multiplier_owners:
                    multiplier_owners.remove(loser)
                if gainer is not None:
                    multiplier_owners.add(gainer)

            # update wantedness; we do this *after* calculating scores so that if a victim somehow goes wanted in the
            # same event they died, the killers don't get a bonus from that
            wanted_manager.add_event(e)

        return temp_scores, perm_scores

    def on_page_generate(self, htmlResponse, navbar_entries) -> List[HTMLComponent]:
        """
        Generates player info page and may week news page.

        The player info page displays two lists, one giving player pseudonyms, scores, teams (if applicable) and
        multipliers, the other giving the real names and other targeting information for all the players.

        The may week news page collates all the events onto a single page (rather than paginating like
        PageGeneratorPlugin) and applies May Week name colouring (i.e. crews share a colour, don't colour city watch
        (casual players) differently, don't colour dead players differently outside the event in which they died, don't
        colour incos).
        """

        # player info page

        gimmick_map = self.gsdb_get("Gimmick Map")
        teams_enabled = gimmick_map.get("teams", False)
        multipliers_enabled = gimmick_map.get("multipliers", False)
        split_scores = gimmick_map.get("investment", False)
        visible_point_types = self.gsdb_get("Visible Points")

        team_manager = self.TeamManager()
        temp_scores, perm_scores = self.calculate_scores(team_manager=team_manager)
        multiplier_owners = set(self.get_multiplier_owners())
        member_to_team = team_manager.member_to_team
        team_to_members = team_manager.team_to_member_map()
        team_names = self.gsdb_get("Team Names", self.ps_defaults["Team Names"])
        multiplier_beneficiaries = self.get_multiplier_beneficiaries(multiplier_owners, team_manager)

        team_to_hex_col = {}
        for (i, team) in enumerate(team_to_members):
            team_to_hex_col[team] = HEX_COLS[i % len(HEX_COLS)]

        # total score is sum of temp and perm scores
        scores = {
            identifier: temp_scores[identifier] + perm_scores[identifier]
            for identifier in ASSASSINS_DATABASE.get_identifiers(include_hidden = False)
        }

        pseudonym_rows = []
        for (score, a_id) in sorted(((v, k) for (k, v) in scores.items()), reverse=True):
            team_id = member_to_team[a_id]
            crew_color = (CREW_COLOR_TEMPLATE.format(HEX=team_to_hex_col[team_id]) if team_id is not None else "")
            team_entry = ENTRY_TEMPLATE.format(
                VALUE=team_names[team_id] if team_id is not None else "",
                CREW_COLOR=crew_color
            ) if teams_enabled else ""
            multiplier_entry = ENTRY_TEMPLATE.format(
                VALUE="Y" if a_id in multiplier_beneficiaries else "",
                CREW_COLOR=crew_color
            ) if multipliers_enabled else ""

            # if using temporary/permanent points, user can configure which of the three headings they want rendered in
            # the player list.  e.g. in MW2024, only total + permanent points were shown, and not temporary points on
            # their own
            score_values = {
                "temp_points": temp_scores[a_id],
                "perm_points": perm_scores[a_id],
                "total_points": score
            }
            points_entry = "".join(
                ENTRY_TEMPLATE.format(CREW_COLOR=crew_color, VALUE=score_values[score_type])
                for score_type in visible_point_types
            ) if split_scores else ENTRY_TEMPLATE.format(CREW_COLOR=crew_color, VALUE=score)

            assassin = ASSASSINS_DATABASE.get(a_id)
            pseudonym_rows.append(
                PSEUDONYM_ROW_TEMPLATE.format(
                    CREW_COLOR=crew_color,
                    PSEUDONYM=assassin.all_pseudonyms(),
                    POINTS_ENTRY=points_entry,
                    MULTIPLIER_ENTRY=multiplier_entry,
                    TEAM_ENTRY=team_entry,
                )
            )

        player_rows = []
        for player in sorted(ASSASSINS_DATABASE.get_filtered(), key=lambda a: a.real_name.lower()):
            player_rows.append(
                PLAYER_ROW_TEMPLATE.format(
                    REAL_NAME = player.real_name,
                    PLAYER_TYPE = "Casual" if player.is_city_watch else "Full",
                    ADDRESS = player.address,
                    COLLEGE = player.college,
                    WATER_STATUS = player.water_status,
                    NOTES = player.notes
                )
            )

        if player_rows or pseudonym_rows:
            navbar_entries.append(MAYWEEK_PLAYERS_NAVBAR_ENTRY)

        with open(WEBPAGE_WRITE_LOCATION / MAYWEEK_PLAYERS_NAVBAR_ENTRY.url, "w+", encoding="utf-8") as F:
            F.write(MAYWEEK_PLAYERS_TEMPLATE.format(
                PSEUDONYM_ROWS = "\n".join(pseudonym_rows),
                PLAYER_ROWS = "\n".join(player_rows),
                YEAR = get_now_dt().year,
                MULTIPLIER_COLUMN_HDR = HDR_TEMPLATE.format(
                    HEADING = self.get_cosmetic_name("Multiplier"),
                ) if multipliers_enabled else "",
                TEAM_COLUMN_HDR = HDR_TEMPLATE.format(
                    HEADING = self.get_cosmetic_name("Teams")
                ) if teams_enabled else "",
                POINTS_HDR = "".join(
                    HDR_TEMPLATE.format(HEADING = self.get_cosmetic_name(self.point_type_names[point_type]))
                    for point_type in visible_point_types
                ) if split_scores else HDR_TEMPLATE.format(HEADING = self.get_cosmetic_name("Points"))
            ))

        # may week news page

        # colour players by crew and don't do city watch, or inco colouring
        def mw_color_fn(pseudonym: str, assassin_model: Assassin, e: Event, managers: Sequence[Manager]) -> str:
            # render dead colour -- but only if died *in this event*
            if any(victim_id == assassin_model.identifier for (_, victim_id) in e.kills):
                return get_color(pseudonym, dead=True)

            # but otherwise use team colours,
            # getting the team from TeamManager
            team = None
            for manager in managers:
                if isinstance(manager, self.TeamManager):
                    team = manager.member_to_team[assassin_model.identifier]
                    break
            if team is not None:
                return team_to_hex_col[team]

            # fallback for individual
            return get_color(pseudonym)

        MAYWEEK_CHAPTER = Chapter("May Week News", NavbarEntry("mw-news.html", "Reports", 0))

        generate_news_pages(
            headlines_path="mw-head.html",
            page_allocator=lambda e: MAYWEEK_CHAPTER if not e.pluginState.get("PageGeneratorPlugin", {}).get("hidden_event", False) else None,
            color_fn=mw_color_fn,
            plugin_managers=(self.TeamManager() for _ in range(teams_enabled)),
            news_list_path="mw-news-list.html",
        )

        return [Label("[MAY WEEK] Success!")]

    def on_request_setup_game(self, _) -> List[HTMLComponent]:
        return [
            *self.ask_set_gimmicks(),
            Label("[IMPORTANT] Below you will be asked to set various parameters for May Week features. "
                  "Due to technical limitations this may include parameters for some of the features that you did not "
                  "enable above. Such parameters may be safely ignored."),
            *self.ask_set_scoring_params(),
            Label("[MAY WEEK] Below you can set team names. Players are assigned to teams in Events, as teams may "
                  "change over the course of the game."),
            *self.ask_name_teams(),
            *self.ask_enable_multiplier_team_sharing(),
            *self.ask_config_perm_points(),
            *self.ask_tweak_cosmetics(),
        ]

    def on_setup_game(self, html_response) -> List[HTMLComponent]:
        return [
            *self.answer_set_gimmicks(html_response),
            *self.answer_set_scoring_params(html_response),
            *self.answer_name_teams(html_response),
            *self.answer_enable_multiplier_team_sharing(html_response),
            *self.answer_config_perm_points(html_response),
            *self.answer_tweak_cosmetics(html_response),
        ]
