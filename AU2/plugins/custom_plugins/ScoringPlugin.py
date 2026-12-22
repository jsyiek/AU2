import datetime
import os
import pathlib

from typing import List, Optional, Tuple, Any, Dict, Iterable
from urllib.error import URLError
from urllib.request import urlretrieve

from AU2 import ROOT_DIR
from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.database.EventsDatabase import EVENTS_DATABASE
from AU2.database.GenericStateDatabase import GENERIC_STATE_DATABASE
from AU2.database.model.Assassin import Assassin
from AU2.database.model.Event import Event
from AU2.html_components.DependentComponents.IfElse import IfElse, Literal, ComponentValue, Equal, Not
from AU2.html_components.HTMLComponent import HTMLComponent
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.html_components.SimpleComponents.Label import Label
from AU2.html_components.SimpleComponents.OptionalDatetimeEntry import OptionalDatetimeEntry
from AU2.html_components.SimpleComponents.DefaultNamedSmallTextbox import DefaultNamedSmallTextbox
from AU2.html_components.SimpleComponents.FloatEntry import FloatEntry
from AU2.html_components.SimpleComponents.HiddenTextbox import HiddenTextbox
from AU2.html_components.SimpleComponents.IntegerEntry import IntegerEntry
from AU2.html_components.SimpleComponents.SelectorList import SelectorList
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.InputWithDropDown import InputWithDropDown
from AU2.html_components.SimpleComponents.OptionalIntegerEntry import OptionalIntegerEntry
from AU2.plugins.AbstractPlugin import AbstractPlugin, Export, ConfigExport, NavbarEntry
from AU2.plugins.CorePlugin import registered_plugin
from AU2.plugins.constants import WEBPAGE_WRITE_LOCATION
from AU2.plugins.util.ScoreManager import ScoreManager
from AU2.plugins.util.CompetencyManager import CompetencyManager
from AU2.plugins.util.WantedManager import WantedManager
from AU2.plugins.util.date_utils import get_now_dt, timestamp_to_dt, dt_to_timestamp, DATETIME_FORMAT, PRETTY_DATETIME_FORMAT
from AU2.plugins.util.game import get_game_start, get_game_end
from AU2.plugins.util.render_utils import event_datetime_link, get_color, render_headline_and_reports

STANDINGS_TABLE_TEMPLATE = """
<table xmlns="" class="playerlist">
  <tr><th>Real Name</th><th>College</th><th>Points</th></tr>
  {ROWS}
</table>
"""

STANDINGS_ROW_TEMPLATE = """
<tr><td>{NAME}</td><td>{COLLEGE}</td><td>{POINTS:g}</tr>
"""

DUELLISTS_INTRO_TEXT_TEMPLATE = """
<p>Our {NUM_DUELLISTS} duellists:</p>
"""

UNDISPUTED_WINNER_TEXT = """
<p>Our undisputed victor:</p>
"""

EXLCUDED_INCOS_INTRO_TEXT = """
<p>Players excluded from the duel due to being inco:</p>
"""

OTHERS_INTRO_TEXT = """
<p>The other players who survived Open Season:</p>
"""

# note: although it uses a different template, the standings page is saved as openseason.html.
#       if we start using e.g. jinja for templates the conditional generation can be done in a single template...
STANDINGS_PAGE_TEMPLATE: str
STANDINGS_PAGE_TEMPLATE_PATH: pathlib.Path = ROOT_DIR / "plugins" / "custom_plugins" / "html_templates" / "standings.html"
with open(STANDINGS_PAGE_TEMPLATE_PATH, "r", encoding="utf-8", errors="ignore") as F:
    STANDINGS_PAGE_TEMPLATE = F.read()

OPENSEASON_TABLE_TEMPLATE = """
<table xmlns="" class="playerlist">
  <tr><th>Real Name</th><th>Address</th><th>College</th><th>Room Water Weapons Status</th><th>Notes</th><th>Points</th></tr>
  {ROWS}
</table>
"""

OPENSEASON_ROW_TEMPLATE = """
<tr><td>{NAME}</td><td>{ADDRESS}</td><td>{COLLEGE}</td><td>{WATER_STATUS}</td><td>{NOTES}</td><td>{POINTS:g}</tr>
"""

OPENSEASON_NAVBAR_ENTRY = NavbarEntry("openseason.html", "Open Season", 3)

OPENSEASON_PAGE_TEMPLATE: str
OPENSEASON_PAGE_TEMPLATE_PATH: pathlib.Path = ROOT_DIR / "plugins" / "custom_plugins" / "html_templates" / "openseason.html"
with open(OPENSEASON_PAGE_TEMPLATE_PATH, "r", encoding="utf-8", errors="ignore") as F:
    OPENSEASON_PAGE_TEMPLATE = F.read()

TABLE_SORT_JS_CDN = "https://cdn.jsdelivr.net/npm/table-sort-js/table-sort.js"
TABLE_SORT_JS_FILENAME = "table-sort.js"

# LHS is table header, RHS is template string for table cell values
# note the order here determines the order in which columns are displayed
STATS_COLUMN_TEMPLATES = {
    "Position": "<td>{RANK}</td>",
    "Real Name": "<td>{NAME}</td>",
    "Pseudonym": "<td>{PSEUDONYMS}</td>",
    "Died at": "<td data-sort='{DEATH_TS}'>{DEATHS}</td>",
    "Number of Attempts": "<td>{ATTEMPTS}</td>",
    "Number of Kills": "<td>{KILLS}</td>",
    "Conkers Score": "<td>{CONKERS}</td>",
    "Score": "<td>{SCORE}</td>"
}

STATS_HEADER_TEMPLATES = {
    "Died at": "<th class='data-sort'>Died at</th>",
    "Score": "<th class='numeric-sort'>Score</td>"
}


def stats_row_template(columns: Iterable[str]) -> str:
    """Generate a row template for the stats page from the given columns"""
    return "<tr>" + "".join(STATS_COLUMN_TEMPLATES[col] for col in columns) + "</tr>"


def stats_table_template(columns: Iterable[str]) -> str:
    """Generate a table template for the stats page from the given columns"""
    return (
            '<table xmlns="" class="playerlist table-sort table-arrows no-class-infer"><tr>'
            + ''.join(STATS_HEADER_TEMPLATES.get(header, f'<th>{header}</th>') for header in columns)
            + '</tr> {ROWS} </table>'
    )

STATS_NAVBAR_ENTRY = NavbarEntry("stats.html", "Player Stats", 4)
STATS_PAGE_TEMPLATE: str
STATS_PAGE_TEMPLATE_PATH: pathlib.Path = ROOT_DIR / "plugins" / "custom_plugins" / "html_templates" / "stats.html"
with open(STATS_PAGE_TEMPLATE_PATH, "r", encoding="utf-8", errors="ignore") as F:
    STATS_PAGE_TEMPLATE = F.read()

KILLTREE_PATH = "killtree.html"
KILLTREE_EMBED = """
<h2>Kill tree</h2>
<script type="text/javascript">
  function iframeLoaded() {
      var iFrameID = document.getElementById('idIframe');
      if(iFrameID) {
            iFrameID.height = iFrameID.contentWindow.document.body.scrollHeight + "px";
      }   
  }
</script>   
""" + f"""
<iframe src="{KILLTREE_PATH}" width="100%" style="border: none; aspect-ratio: 4 / 3" scrolling="no" id="idIframe" onload="iframeLoaded()"></iframe>
"""
KILLTREE_LINK = f"""
<p>View a visualisation of the kill graph <a href={KILLTREE_PATH}>here</a>.</p>
"""

def generate_killtree_visualiser(events: List[Event],
                                 score_manager: ScoreManager,
                                 node_shape: str = "box",
                                 include_hidden: bool = False,
                                 graph_seed: Optional[int] = None,
                                 include_gigabolt: bool = False) -> str:
    # local import because importing pyvis every time impacts performance significantly
    try:
        from pyvis.network import Network
        import lxml.html
    except ModuleNotFoundError:
        return "Skipping killtree visualisation due to missing modules -- check `requirements.txt`."

    have_seed = isinstance(graph_seed, int)
    net = Network(directed=True, cdn_resources="in_line", height="calc(100vh - 90px)", select_menu=True, layout=have_seed)
    # to have deterministic graph placement need to set layout=True,
    # but this defaults to hierarchical layout, so need to explicitly disable this.
    # if a random seed *isn't* set here, pyvis seems to choose one at random and still make the layout deterministic
    if have_seed:
        net.options.layout.hierarchical.enabled = False
        net.options.layout.randomSeed = graph_seed

    added_nodes = set()
    # first add nodes for players that died,
    # colouring based on their status upon death
    competency_manager = CompetencyManager(get_game_start())
    wanted_manager = WantedManager()
    for e in events:
        competency_manager.add_event(e)
        wanted_manager.add_event(e)
        # ignore hidden events if so configured
        if e.pluginState.get("PageGeneratorPlugin", {}).get("hidden_event", False) and not include_hidden:
            continue
        # ignore gigabolt kills if so configured
        if e.pluginState.get("CompetencyPlugin", {}).get("is_gigabolt", False) and not include_gigabolt:
            continue
        for (_, victim) in e.kills:
            if victim not in added_nodes:
                victim_model = ASSASSINS_DATABASE.get(victim)
                victim_searchable = f"{victim_model.all_pseudonyms(fn=lambda x: x)} ({victim_model.real_name})"
                net.add_node(
                    victim_searchable,
                    label=victim_model.real_name + (" (City Watch)" if victim_model.is_city_watch else ""),
                    shape=node_shape,
                    color=get_color(
                             victim_model.get_pseudonym(e.assassins.get(victim, 0)),
                             is_city_watch=victim_model.is_city_watch,
                             incompetent=competency_manager.is_inco_at(victim_model, e.datetime),
                             is_wanted=wanted_manager.is_player_wanted(victim, e.datetime)
                         ),
                    title=victim_searchable,
                    value=1 + score_manager.get_conkers(victim_model)
                )
                added_nodes.add(victim)

    # now add edges for the kills, and nodes for the remaining assassins
    # edges are coloured according to the *killer*'s status during the event
    # nodes for assassins that didn't die are coloured based on their initial pseudonym (as an arbitrary choice...)
    competency_manager = CompetencyManager(get_game_start())
    wanted_manager = WantedManager()
    for e in events:
        competency_manager.add_event(e)
        wanted_manager.add_event(e)
        # ignore hidden events if so configured
        if e.pluginState.get("PageGeneratorPlugin", {}).get("hidden_event", False) and not include_hidden:
            continue
        # ignore gigabolt kills if so configured
        if e.pluginState.get("CompetencyPlugin", {}).get("is_gigabolt", False) and not include_gigabolt:
            continue
        for (killer, victim) in e.kills:
            killer_model = ASSASSINS_DATABASE.get(killer)
            killer_searchable = f"{killer_model.all_pseudonyms(fn=lambda x: x)} ({killer_model.real_name})"
            victim_model = ASSASSINS_DATABASE.get(victim)
            victim_searchable = f"{victim_model.all_pseudonyms(fn=lambda x: x)} ({victim_model.real_name})"
            if killer not in added_nodes:
                net.add_node(
                    killer_searchable,
                    label=killer_model.real_name + (" (City Watch)" if killer_model.is_city_watch else ""),
                    shape=node_shape,
                    color=get_color(
                        killer_model.get_pseudonym(0),
                        is_city_watch=killer_model.is_city_watch,
                    ),
                    title=killer_searchable,
                    value=1 + score_manager.get_conkers(killer_model)
                )
                added_nodes.add(victim)
            headline, _ = render_headline_and_reports(e, plugin_managers=(competency_manager, wanted_manager))
            plaintext_headline = lxml.html.fromstring(f"<html>{headline}</html>").text_content()
            net.add_edge(killer_searchable, victim_searchable,
                         label=e.datetime.strftime("%d %b"),
                         color=get_color(
                             killer_model.get_pseudonym(e.assassins.get(killer, 0)),
                             is_city_watch=killer_model.is_city_watch,
                             incompetent=competency_manager.is_inco_at(killer_model, e.datetime),
                             is_wanted=wanted_manager.is_player_wanted(killer, e.datetime)
                         ),
                         title=f"[{e.datetime.strftime(DATETIME_FORMAT)}] {plaintext_headline}"
            )

    with open(os.path.join(WEBPAGE_WRITE_LOCATION, KILLTREE_PATH), "w+", encoding="utf-8") as F:
        F.write(net.generate_html())
    return "" # empty string indicates success


@registered_plugin
class ScoringPlugin(AbstractPlugin):
    def __init__(self):
        super().__init__("ScoringPlugin")

        self.html_ids = {
            "Start": self.identifier + "_openseason_start",
            "Formula": self.identifier + "_formula",
            "Bonus": self.identifier + "_bonus",
            "Assassin": self.identifier + "_assassin",
            "Stats Columns": self.identifier + "_stats_cols",
            "Visualise Kills?": self.identifier + "_visualise_kills",
            "Stats Order": self.identifier + "_stats_order",
            "Generate Stats Page?": self.identifier + "_stats_page",
            "Download table-sort.js?": self.identifier + "_download_table_sort_js",
            "Max Duellists": self.identifier + "_max_duellists",
            "Allow Inco Duellists?": self.identifier + "_inco_duellists",
            "Points Requirement Type": self.identifier + "_duel_pts_req_type",
            "% Points Requirement": self.identifier + "_pct_duel_points_req",
            "Soft-force Duel?": self.identifier + "_ignore_pts_req_for_2nd_duellist",
        }

        self.plugin_state = {
            "Start": {'id': self.identifier + "_openseason_start", 'default': None},
            "Formula": {'id': self.identifier + "_score_formula", 'default': ''},
            "Stats Columns": {'id': self.identifier + "_stats_cols", 'default': [
                "Real Name", "Pseudonym", "Number of Kills", "Conkers Score"
            ]},
            "Visualise Kills?": {'id': self.identifier + "_visualise_kills", 'default': True},
            "Stats Order": {'id': self.identifier + "_stats_order", 'default': 'By Kills (London style)'},
            "Graph Seed": {'id': self.identifier + "_killtree_seed", 'default': 156},
            "Include Hidden?": {'id': self.identifier + "_include_hidden_kills_in_graph", 'default': False},
            "Include Gigabolt?": {'id': self.identifier + "_include_gigabolt_in_graph", 'default': False},
            "Node Shape": {'id': self.identifier + "_node_shape", 'default': "box"},
            "Max Duellists": {'id': self.identifier + "_max_duellists", 'default': 6},
            "Allow Inco Duellists?": {'id': self.identifier + "_inco_duellists", 'default': False},
            "Points Requirement Type": {'id': self.identifier + "_duel_pts_req_type", 'default': "lowest_qualifier"},
            "% Points Requirement": {'id': self.identifier + "_pct_duel_points_requirement", 'default': 50},
            "Soft-force Duel?": {'id': self.identifier + "_ignore_pts_req_for_2nd_duellist", 'default': True},
        }

        self.assassin_plugin_state = {
            "Bonus": {'id': self.identifier + "_bonus", 'default': 0}
        }

        self.exports = [
            Export(
                "scoring_set_bonuses",
                "Scoring -> Set bonuses",
                self.ask_set_bonuses,
                self.answer_set_bonuses,
                (self.gather_assassins_and_bonuses,)
            ),
        ]

        self.config_exports = [
            ConfigExport(
                "scoring_start_open_season",
                "Scoring -> Set Open Season start",
                self.ask_start_open_season,
                self.answer_start_open_season
            ),
            ConfigExport(
                "scoring_set_formula",
                "Scoring -> Set formula",
                self.ask_set_formula,
                self.answer_set_formula
            ),
            ConfigExport(
                "scoring_kill_graph_config",
                "Scoring -> Configure kill graph visualiser",
                self.ask_set_killtree_config,
                self.answer_set_killtree_config,
            ),
            ConfigExport(
                "scoring_duel_conditions",
                "Scoring -> Set duel eligibility conditions",
                self.ask_set_duel_conditions,
                self.answer_set_duel_conditions,
            ),
            # TODO: move this to debug exports if that is implemented (as per https://github.com/jsyiek/AU2/issues/36)
            ConfigExport(
                "scoring_download_table_sort_js",
                f"Download {TABLE_SORT_JS_FILENAME}",
                self.ask_download_table_sort_js,
                self.answer_download_table_sort_js
            ),
        ]

    # plugin state management is copied from CityWatchPlugin
    def gsdb_get(self, plugin_state_id: str):
        return GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get(self.plugin_state[plugin_state_id]['id'],
                                                                             self.plugin_state[plugin_state_id][
                                                                                 'default'])

    def gsdb_set(self, plugin_state_id: str, data: Any):
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {})[
            self.plugin_state[plugin_state_id]['id']] = data

    def gsdb_remove(self, plugin_state_id: str):
        """Removes a plugin state key from the gsdb, i.e. reverts to default"""
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {}).pop(self.plugin_state[plugin_state_id]['id'],
                                                                             None)

    # does similar to above but for Assassin.plugin_state
    def aps_get(self, assassin_id: str, plugin_state_id: str) -> Any:
        assassin = ASSASSINS_DATABASE.get(assassin_id)
        return assassin.plugin_state.get(self.identifier, {}).get(self.assassin_plugin_state[plugin_state_id]['id'],
                                                                  self.assassin_plugin_state[plugin_state_id][
                                                                      'default'])

    def aps_set(self, assassin_id: str, plugin_state_id: str, data: Any):
        assassin = ASSASSINS_DATABASE.get(assassin_id)
        assassin.plugin_state.setdefault(self.identifier, {})[self.assassin_plugin_state[plugin_state_id]['id']] = data

    def gather_assassins_and_bonuses(self) -> List[Tuple[str, str]]:
        """Lists assassins with their bonuses"""
        return [(f"{ident} -- {self.aps_get(ident, 'Bonus')}", ident)
                for ident in ASSASSINS_DATABASE.get_identifiers()]

    def ask_set_bonuses(self, ident: str) -> List[HTMLComponent]:
        current_bonus = self.aps_get(ident, "Bonus")
        components = [
            HiddenTextbox(
                identifier=self.html_ids["Assassin"],
                default=ident
            ),
            FloatEntry(
                identifier=self.html_ids["Bonus"],
                title="Bonus points",
                default=current_bonus
            )
        ]
        return components

    def answer_set_bonuses(self, html_response: Dict[str, Any]) -> List[HTMLComponent]:
        new_bonus = html_response[self.html_ids["Bonus"]]
        ident = html_response[self.html_ids["Assassin"]]
        self.aps_set(ident, "Bonus", new_bonus)
        return [Label("[SCORING] Set bonus.")]

    def ask_set_killtree_config(self) -> List[HTMLComponent]:
        return [
            Label("For examples of the different node shapes, see "
                  "https://visjs.github.io/vis-network/examples/network/nodeStyles/shapes.html"),
            InputWithDropDown(
                self.identifier + "_node_shape",
                "Select node shape",
                [
                    "box", "circle", "database", "ellipse", "text",  # these have text *inside*
                    "diamond", "dot", "square", "star", "triangle", "triangleDown",  # these have text *outside*
                ],
                self.gsdb_get("Node Shape")
            ),
            Checkbox(
                self.identifier + "_include_gigabolt",
                "Include kills from the gigabolt?",
                self.gsdb_get("Include Gigabolt?")
            ),
            Checkbox(
                self.identifier + "_include_hidden",
                "Include kills from hidden events?",
                self.gsdb_get("Include Hidden?")
            ),
            OptionalIntegerEntry(
                self.identifier + "_graph_seed",
                "Seed for node placement (blank for non-deterministic placement)",
                self.gsdb_get("Graph Seed")
            ),
        ]

    def answer_set_killtree_config(self, html_response) -> List[HTMLComponent]:
        self.gsdb_set("Node Shape", html_response[self.identifier + "_node_shape"])
        self.gsdb_set("Include Gigabolt?", html_response[self.identifier + "_include_gigabolt"])
        self.gsdb_set("Include Hidden?", html_response[self.identifier + "_include_hidden"])
        self.gsdb_set("Graph Seed", html_response[self.identifier + "_graph_seed"])
        return [Label("[SCORING] Set kill graph config.")]

    def ask_download_table_sort_js(self) -> List[HTMLComponent]:
        return [
            Label(f"{TABLE_SORT_JS_FILENAME} is the JavaScript library required to make the table on the stats page sortable."),
            Label("This should already be present on SRCF, but if it is not you can download it using this tool."),
            Checkbox(self.html_ids["Download table-sort.js?"], "Download table-sort.js?", checked=True),
        ]

    def answer_download_table_sort_js(self, html_response) -> List[HTMLComponent]:
        if html_response[self.html_ids["Download table-sort.js?"]]:
            try:
                path, response = urlretrieve(TABLE_SORT_JS_CDN, WEBPAGE_WRITE_LOCATION / TABLE_SORT_JS_FILENAME)
                return [Label(f"Successfully downloaded {TABLE_SORT_JS_CDN} to {path}")]
            except URLError:
                return [Label(f"ERROR: unable to download {TABLE_SORT_JS_CDN}")]
        else:
            return [Label("Aborted download.")]

    def _generate_stats_page(self,
                             columns: List[str],
                             generate_killtree: bool,
                             navbar_entries: List[NavbarEntry]) -> List[HTMLComponent]:
        components = []
        openseason_end = get_game_end()
        # use a score manager to count kills, conkers, and attempts
        # don't need to set the formula because we aren't going to fetch scores
        full_players = ASSASSINS_DATABASE.get_filtered(include=lambda a: not a.is_city_watch,
                                                       include_hidden=lambda a: not a.is_city_watch)
        formula = self.gsdb_get("Formula")
        score_manager = ScoreManager({a.identifier for a in full_players}, formula=formula, game_end=openseason_end)
        events = EVENTS_DATABASE.events_chronologically()
        for e in events:
            score_manager.add_event(e)
        rows = []

        def player_rating(a):
            """
            The values used to 'rank' players.
            Players are sorted by 'rating' which is time of death for those that died before the end of open season
            and game end + score for those that survived open season. If this is a tie then ties are broken by score.
            """
            return -score_manager.get_rating(a), -score_manager.get_score(a)

        full_players.sort(key=player_rating)
        tied_rank = -1
        for rank, p in enumerate(full_players):
            # list of datetimes at which the player died, if applicable,
            # each with a link to the corresponding event on the news pages
            # note: the link may be broken for may week games... (see https://github.com/jsyiek/AU2/issues/161)
            deaths = [event_datetime_link(e)
                      if openseason_end is None or e.datetime < openseason_end
                      else "Duel"
                      for e in score_manager.get_death_events(p)]

            # players that are tied should be given the same rank
            if (rank == 0 or player_rating(full_players[rank - 1])
                    != player_rating(p)):
                tied_rank = rank + 1
            rows.append(stats_row_template(columns).format(
                NAME=p.real_name,
                PSEUDONYMS=p.all_pseudonyms(),
                KILLS=score_manager.get_kills(p),
                CONKERS=score_manager.get_conkers(p),
                ATTEMPTS=score_manager.get_attempts(p),
                DEATHS='<br />'.join(deaths) if deaths else "&mdash;",
                DEATH_TS=score_manager.get_rating(p),
                RANK=tied_rank,
                SCORE=score_manager.get_score(p)
            ))
        table_str = stats_table_template(columns).format(ROWS="".join(rows))

        # kill tree visualiser
        killtree_embed = ""
        killtree_link = ""
        if generate_killtree:
            msg = generate_killtree_visualiser(
                events,
                score_manager,
                node_shape=self.gsdb_get("Node Shape"),
                include_hidden=self.gsdb_get("Include Hidden?"),
                graph_seed=self.gsdb_get("Graph Seed"),
                include_gigabolt=self.gsdb_get("Include Gigabolt?"),
            )
            if msg:
                components.append(Label(f"[WARNING] [SCORING] {msg}"))
            else:
                killtree_link = KILLTREE_LINK
                killtree_embed = KILLTREE_EMBED
                components.append(Label("[SCORING] Generated killtree page."))

        navbar_entries.append(STATS_NAVBAR_ENTRY)

        with open(WEBPAGE_WRITE_LOCATION / STATS_NAVBAR_ENTRY.url, "w+", encoding="utf-8") as F:
            F.write(
                STATS_PAGE_TEMPLATE.format(
                    YEAR=get_now_dt().year,
                    TABLE=table_str,
                    KILLTREE_EMBED=killtree_embed,
                    KILLTREE_LINK=killtree_link,
                    TABLE_SORT_JS_URL=TABLE_SORT_JS_FILENAME,
                )
            )

        components.append(Label("[SCORING] Generated stats page."))
        return components

    def ask_start_open_season(self):
        ts = self.gsdb_get("Start")
        return [
            OptionalDatetimeEntry(identifier=self.html_ids["Start"],
                          title="Enter when Open Season should start (blank for \"never\")",
                          default=timestamp_to_dt(ts) if ts else get_now_dt())
        ]

    def answer_start_open_season(self, html_response):
        start = html_response[self.html_ids["Start"]]
        if start:
            self.gsdb_set("Start", dt_to_timestamp(start))
        else:
            self.gsdb_remove("Start")
        return [Label("[SCORING] Set open season start.")]

    def ask_set_duel_conditions(self) -> List[HTMLComponent]:
        pts_reqs_settings = (
        )
        return [
            Dependency(dependentOn=self.html_ids["Points Requirement Type"],
                       htmlComponents=[
                           InputWithDropDown(self.html_ids["Points Requirement Type"],
                                             title="Type of points requirement to use",
                                             options=[
                                                 ("% of lowest-qualifying duellist's points", "lowest_qualifier"),
                                                 ("% of highest-qualifying duellist's points", "highest_qualifier"),
                                                 ("No points requirement", "none")
                                             ],
                                             selected=self.gsdb_get("Points Requirement Type")
                           ),
                           # explanation for 'lowest-qualifying duellist' mode
                           IfElse(Equal(
                               ComponentValue[str](self.html_ids["Points Requirement Type"]),
                               Literal("lowest_qualifier")
                           ), then=[Label(line) for line in (
"Below you can set a minimum points requirement for the duel, as a percentage of the score of the lowest-scoring "
"duellist.",
"Specifically, players qualify for the duel in descending order of points, and this stops either when"
" the number of duellists reaches the maximum (set below), or when a player has fewer than this "
"percentage of the points of the lowest-scoring duellist so far.",
"For example, the default value is 50, which corresponds to the current rules requiring duellists to "
"have at least HALF the points of the lowest scoring duellist above them. Then suppose at the end of "
"open season we have the following standings:",
"    Player A: 100 points, competent",
"    Player B: 80 points, inco",
"    Player C: 40 points, competent",
"    Player D: 30 points, competent",
"    Player E: 20 points, inco",
"    Player F: 10 points, competent",
"    ...",
"If AU2 has the default config of ignoring the points requirement for the second duellist, disallowing inco duellists,"
" and a maximum of 6 duellists, then the duellists are players A, C, D, because:",
"   - Player B is disqualified for being inco.",
"   - Players A and C qualify as the two highest-scoring non-inco players.",
"   - Player D qualifies because 30 points >= half of 40 points (Player C's score)",
"   - Player E is disqualified for being inco.",
"   - Player F and any lower-scoring players does not qualify as Player F's score 10 < half of 30 (Player D's score).",
"If Player E were not inco, however, then both Players E and F would additionally qualify as duellists.",
"If AU2 is set to *not* ignore the points requirement for the second duellist, then A wins without a duel because:",
"   - Player B is disqualified for being inco.",
"   - Player C and below do not qualify because Player C's score 40 < half of 100 (Player A's score).",
"If Player B were not inco however, the duelists would be Players A, B, C, D because:",
"   - Player B has score 80 >= half of 100 (Player A's score).",
"   - Player C has score 40 >= half of 80 (Player B's score).",
"   - The subsequent players' eligibilities are identical to the first scenario.",
                           )]),
                           # explanation for 'highest-qualifying duellist' mode
                           # this is much easier to explain.
                           IfElse(Equal(
                               ComponentValue[str](self.html_ids["Points Requirement Type"]),
                               Literal("highest_qualifier")
                           ), then=(Label(
                                   "Below you can set a minimum points requirement for the duel, as a percentage"
                                   " of the score of the top-scoring duellist."
                           ),)),
                           # only show qualification % and soft-forcing configs if we're using a mode that uses them!
                           # currently that's everything except 'No points requirement'.
                           IfElse(Not(Equal(
                               ComponentValue(self.html_ids["Points Requirement Type"]),
                               Literal("none")
                           )), then=(
                               FloatEntry(
                                   self.html_ids["% Points Requirement"],
                                   "Minimum qualification %",
                                   self.gsdb_get("% Points Requirement"),
                               ),
                               Checkbox(
                                   self.html_ids["Soft-force Duel?"],
                                   "Ignore points requirement for second duellist?",
                                   self.gsdb_get("Soft-force Duel?"),
                               ),
                           ))
                        ]
            ),
            IntegerEntry(
                self.html_ids["Max Duellists"],
                "Maximum number of duellists",
                self.gsdb_get("Max Duellists"),
            ),
            Checkbox(
                self.html_ids["Allow Inco Duellists?"],
                "Allow inco duellists?",
                self.gsdb_get("Allow Inco Duellists?"),
            ),
        ]

    def answer_set_duel_conditions(self, html_response) -> List[HTMLComponent]:
        max_duellists = html_response[self.html_ids["Max Duellists"]]
        allow_inco = html_response[self.html_ids["Allow Inco Duellists?"]]
        pts_req_type = html_response[self.html_ids["Points Requirement Type"]]
        self.gsdb_set("Max Duellists", max_duellists)
        self.gsdb_set("Allow Inco Duellists?", allow_inco)
        self.gsdb_set("Points Requirement Type", pts_req_type)

        soft_force_duel = False  # if not set don't mention in explanation below
        # note: we use this condition, rather than whether the respective responses are in html_response, because the
        # way that inquirer_cli works means that if a user selects something other than None, enter a value for these,
        # then ctrl-C backwards an select None, the values they entered will still be in html_response!
        if pts_req_type != "none":
            pct_pts_req = html_response[self.html_ids["% Points Requirement"]]
            self.gsdb_set("% Points Requirement", pct_pts_req)
            soft_force_duel = html_response[self.html_ids["Soft-force Duel?"]]
            self.gsdb_set("Soft-force Duel?", soft_force_duel)

        pts_req_explanation = (
            f" with score >={pct_pts_req}% of the lowest scoring duellist above them" if pts_req_type == "lowest_qualifier"
            else f" with score >={pct_pts_req}% of the top-scoring duellist" if pts_req_type == "highest_qualifier"
            else ""
        )

        soft_force_duel_explanation = (
            f", or the the two top-scoring {'' if allow_inco else 'non-inco '}players if no-one satisfies the points "
            "requirement" if soft_force_duel
            else ""
        )

        return [
            Label(f"[SCORING] Set duel eligibility conditions: {max_duellists} "
                  f"top-scoring {'' if allow_inco else 'non-inco '}players{pts_req_explanation}"
                  f"{soft_force_duel_explanation}.")
        ]

    def ask_set_formula(self):
        # TODO: have a Formula component that validates the formula,
        #       and give detail on formula syntax
        return [
            Label("""Scoring formula instructions:
Parameters:
    a: attempts
    b: bonus points -- awarded manually using Scoring -> Set bonuses
    k: kills -- excludes kills of the city watch, and of players who had already died when the kill was made
    c: conkers -- a player's conkers score is the number of kills made by the player, plus the sum of \
the conkers of all players killed by the player, ignoring any kills that do not count towards the kill score \
as defined above

Syntax:
    Currently the scoring formula is passed directly to the Python eval() function.
    This means the syntax is that of a Python expression.
    For reference, the arithmetic symbols are
        + addition
        - subtraction
        * multiplication
        / division
        ** exponentiation
    If you want to be fancy, `import math` is run right before the formula is evaluated,
    so you can use functions from this module too.
"""),
            DefaultNamedSmallTextbox(identifier=self.html_ids["Formula"],
                                     title="Scoring formula",
                                     default=self.gsdb_get("Formula"))
        ]

    def answer_set_formula(self, html_response):
        self.gsdb_set("Formula", html_response[self.html_ids["Formula"]])
        return [Label("[SCORING] Set scoring formula.")]

    def formula_is_valid(self, formula: Optional[str] = None) -> bool:
        """
        Checks whether the scoring formula is valid.

        Parameters:
            formula: the scoring formula in string form. Defaults to the value from the plugin.

        Returns:
            True if formula is valid, False otherwise
        """
        if formula is None:
            formula = self.gsdb_get("Formula")
        # since we don't have the formula parser yet,
        # we crudely use a try-except evaluating the expression
        a = 0
        b = 0
        c = 0
        k = 0
        import math
        try:
            eval(formula)
            return True
        except Exception:
            return False

    def get_standings(self, live_assassins: List[Assassin],
                      score_manager: ScoreManager, competency_manager: CompetencyManager,
                      openseason_end: datetime.datetime) -> (List[Assassin], List[Assassin], List[Assassin]):
        """
        Method to sort players into duellists, those ineligible for the duel due to incompetency, and others, for the
        final standings. (This is standalone for the purpose of unit testing).

        Args:
            live_assassins (List[Assassin]): assassins to be sorted, assumed to all be live.
            score_manager (ScoreManager): ScoreManager to use to determine players' scores
            competency_manager (CompetencyManager): CompetencyManager to use to determine players' competency
            openseason_end (datetime.datetime): end of open season, for determining competency

        """
        max_duellists = self.gsdb_get("Max Duellists")
        allow_inco = self.gsdb_get("Allow Inco Duellists?")
        points_requirement_type = self.gsdb_get("Points Requirement Type")
        minimum_qualification_proportion = self.gsdb_get("% Points Requirement") / 100
        soft_force_duel = self.gsdb_get("Soft-force Duel?")

        duellists = []
        excluded_incos = []
        others = []
        points_req = None
        for a in live_assassins:
            # with 'soft forcing' enabled we don't enforce the points requirement until we have two duellists
            ignore_points_req = points_req is None or (soft_force_duel and len(duellists) < 2)
            if len(duellists) < max_duellists and (ignore_points_req or score_manager.get_score(a) >= points_req):
                if allow_inco or not competency_manager.is_inco_at(a, openseason_end):
                    duellists.append(a)
                    if (
                            points_requirement_type == "lowest_qualifier"
                            or (points_requirement_type == "highest_qualifier" and len(duellists) == 1)
                    ):
                        points_req = score_manager.get_score(a) * minimum_qualification_proportion
                else:
                    # list of players that would qualify but for their incompetency
                    excluded_incos.append(a)
            else:
                # list of players who didn't qualify due to points (whether because too many others scored higher or
                # they failed a minimum points requirement)
                others.append(a)

        return duellists, excluded_incos, others

    def _generate_openseason_page(self, navbar_entries: List[NavbarEntry]):
        # don't generate open season page if open season hasn't started!
        open_season_start = timestamp_to_dt(self.gsdb_get("Start"))
        open_season_end = get_game_end()
        is_postgame = open_season_end and get_now_dt() >= open_season_end
        if not open_season_start or open_season_start >= get_now_dt():
            return []
        # also don't generate if formula is invalid
        formula = self.gsdb_get("Formula")
        if not self.formula_is_valid(formula):
            return [Label("[WARNING] [SCORING] Invalid scoring formula -- skipping openseason page!")]

        # need to include hidden assassins so that resurrecting as part of the city watch doesn't stop kills counting
        score_manager = ScoreManager(ASSASSINS_DATABASE.get_identifiers(include=lambda a: not a.is_city_watch,
                                                                        include_hidden=True),
                                     formula=formula,
                                     bonuses={
                                         ident: self.aps_get(ident, "Bonus")
                                         for ident in ASSASSINS_DATABASE.get_identifiers(include_hidden=True)
                                     })
        # needed for duel eligibility
        competency_manager = CompetencyManager(get_game_start())
        openseason_end = get_game_end() or get_now_dt()
        for e in EVENTS_DATABASE.events_chronologically():
            # stops the duel changing the openseason page
            if e.datetime > openseason_end:
                break
            score_manager.add_event(e)
            competency_manager.add_event(e)

        page_content = "Something went wrong..."
        if score_manager.live_assassins:
            # score_manager caches score, so calling twice is fine!
            # *negative* of score is used for sorting so that high scorers end up at the top of the page
            live_assassins = sorted((ASSASSINS_DATABASE.get(ident) for ident in score_manager.live_assassins
                                     if not ASSASSINS_DATABASE.get(ident).hidden),
                                    key=lambda a: (-score_manager.get_score(a), a.college.lower(), a.real_name.lower()))

            if is_postgame:
                # generate final standings
                duellists, excluded_incos, others = self.get_standings(
                    live_assassins, score_manager, competency_manager, openseason_end
                )

                duellist_table_str = (
                    (
                        UNDISPUTED_WINNER_TEXT if len(duellists) == 1
                        else DUELLISTS_INTRO_TEXT_TEMPLATE.format(NUM_DUELLISTS=len(duellists))
                    ) + STANDINGS_TABLE_TEMPLATE.format(
                        ROWS="\n".join(
                            STANDINGS_ROW_TEMPLATE.format(
                                NAME=a.real_name,
                                COLLEGE=a.college,
                                POINTS=score_manager.get_score(a),
                            )
                            for a in duellists
                        )
                    )
                )
                excluded_incos_str = ""
                if excluded_incos:
                    excluded_incos_str = EXLCUDED_INCOS_INTRO_TEXT + STANDINGS_TABLE_TEMPLATE.format(
                        ROWS="\n".join(
                            STANDINGS_ROW_TEMPLATE.format(
                                NAME=a.real_name,
                                COLLEGE=a.college,
                                POINTS=score_manager.get_score(a),
                            )
                            for a in excluded_incos
                        )
                    )
                others_table_str = ""
                if others:
                    others_table_str = OTHERS_INTRO_TEXT + STANDINGS_TABLE_TEMPLATE.format(
                        ROWS="\n".join(
                            STANDINGS_ROW_TEMPLATE.format(
                                NAME=a.real_name,
                                COLLEGE=a.college,
                                POINTS=score_manager.get_score(a),
                            )
                            for a in others
                        )
                    )
                page_content = STANDINGS_PAGE_TEMPLATE.format(
                    YEAR=get_now_dt().year,
                    NUM_DUELLISTS=len(duellists),
                    DUELLISTS_TABLE=duellist_table_str,
                    EXCLUDED_INCOS=excluded_incos_str,
                    OTHERS_TABLE=others_table_str,
                )

            else:
                # generate live open season page
                rows = []
                for a in live_assassins:
                    rows.append(
                        OPENSEASON_ROW_TEMPLATE.format(
                            NAME=a.real_name,
                            ADDRESS=a.address,
                            COLLEGE=a.college,
                            WATER_STATUS=a.water_status,
                            NOTES=a.notes,
                            POINTS=score_manager.get_score(a)
                        )
                    )
                table_str = OPENSEASON_TABLE_TEMPLATE.format(ROWS="".join(rows))
                page_content = OPENSEASON_PAGE_TEMPLATE.format(
                    YEAR=get_now_dt().year,
                    TABLE=table_str,
                )

        navbar_entries.append(OPENSEASON_NAVBAR_ENTRY)

        with open(WEBPAGE_WRITE_LOCATION / OPENSEASON_NAVBAR_ENTRY.url, "w+", encoding="utf-8") as F:
            F.write(page_content)

        return [Label("[SCORING] Generated openseason page.")]

    def _should_generate_stats_page(self) -> bool:
        game_end = get_game_end()
        return (game_end < get_now_dt()) if game_end else False

    def on_page_request_generate(self) -> List[HTMLComponent]:
        components = []
        # stats page generation
        if self._should_generate_stats_page():
            selected_cols: List[str] = self.gsdb_get("Stats Columns")
            all_cols = list(STATS_COLUMN_TEMPLATES.keys())
            generate_killtree: bool = self.gsdb_get("Visualise Kills?")
            components.extend([
                SelectorList(identifier=self.html_ids["Stats Columns"],
                                           title="Which columns should be included in the player stats table?",
                                           options=all_cols,
                                           defaults=selected_cols),
                Checkbox(identifier=self.html_ids["Visualise Kills?"],
                                       title="Generate visualisation of kill graph?",
                                       checked=generate_killtree),
                HiddenTextbox(identifier=self.html_ids["Generate Stats Page?"], default="True")
            ])
        return components

    def on_page_generate(self, htmlResponse, navbar_entries) -> List[HTMLComponent]:
        components = []
        components.extend(self._generate_openseason_page(navbar_entries))
        if htmlResponse.get(self.html_ids["Generate Stats Page?"], "False") == "True":
            # this is silly but needed to fix a bug where columns end up in the wrong order
            columns: List[str] = [c for c in STATS_COLUMN_TEMPLATES if
                                  c in htmlResponse[self.html_ids["Stats Columns"]]]
            self.gsdb_set("Stats Columns", columns)
            generate_killtree: bool = htmlResponse[self.html_ids["Visualise Kills?"]]
            self.gsdb_set("Visualise Kills?", generate_killtree)
            components.extend(self._generate_stats_page(columns, generate_killtree, navbar_entries))

        return components
