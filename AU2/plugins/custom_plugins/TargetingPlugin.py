import dataclasses
import itertools
import random
from typing import Dict, List, Iterable, Sequence, Set, Tuple

from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.database.EventsDatabase import EVENTS_DATABASE
from AU2.database.GenericStateDatabase import GENERIC_STATE_DATABASE
from AU2.database.model import Assassin, Event
from AU2.html_components import HTMLComponent
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.HiddenTextbox import HiddenTextbox
from AU2.html_components.SimpleComponents.IntegerEntry import IntegerEntry
from AU2.html_components.SimpleComponents.Label import Label
from AU2.html_components.SimpleComponents.SelectorList import SelectorList
from AU2.html_components.SimpleComponents.Table import Table
from AU2.html_components.SpecialComponents.TeamsEditor import TeamsEditor
from AU2.plugins.AbstractPlugin import AbstractPlugin, AttributePairTableRow, DangerousExport, Export
from AU2.plugins.CorePlugin import registered_plugin
from AU2.plugins.custom_plugins.SRCFPlugin import Email

EMAIL_TARGETS_TEMPLATE = """\
Your targets are:

{TARGETS}
"""

EMAIL_SINGLE_TARGET_TEMPLATE = """\
Name: {NAME}
College: {COLLEGE}
Address: {ADDRESS}
Water Weapons Status: {WATER_STATUS}
Notes: {NOTES}"""


class FailedToCreateChainException(Exception):
    pass


def filter_to_targetable(idents: Iterable[str]) -> List[str]:
    """Filters an iterable of assassin identifiers to a list of only those that are involved in targeting,
    i.e. full players"""
    return [ident for ident in idents if not ASSASSINS_DATABASE.get(ident).is_city_watch]


@dataclasses.dataclass
class ChainGenerator:
    players: List[str]
    targeting_graph: Dict[str, Set[str]]
    player_teammate_mapping: Dict[str, Set[str]]

    broke_team_constraint: bool = False
    broke_triangle_constraint: bool = False
    broke_mutual_constraint: bool = False

    def check_constraints(self, next_p: str, curr_p: str, prev_p: str,
                          no_triangles=True, no_teammates=True, no_mutuals=True) -> bool:
        """
        Checks whether adding the targeting relation curr_p -> next_p would violate any targeting constraints.

        Args:
            next_p (str): Identifier of the next assassin we want to add to the current chain
            curr_p (str): Identifier of the most recent assassin added to the current chain
            prev_p (str): Identifier of the assassin added to the current chain before curr_p
            no_triangles (bool): Whether to enforce the constraint of no triangles in the targeting graph
            no_teammates (bool): Whether to enforce the constraint of teammates (including seeds) not targeting
                each other
            no_mutuals (bool): Whether to enforce the constraint of players not having each other as targets.

        Returns:
            bool: True if all constraints are satisfied, otherwise False.
        """
        has_duplicate = next_p in self.targeting_graph.get(curr_p, set())
        if has_duplicate:
            return False

        if no_mutuals:
            has_mutual_targets = curr_p in self.targeting_graph.get(next_p, set())
            if has_mutual_targets:
                return False

        if no_teammates:
            has_intra_team_target = next_p in self.player_teammate_mapping.get(curr_p, set())
            if has_intra_team_target:
                return False

        if no_triangles:
            # detect situations where
            # prev_p -> curr_p
            # and next_p -> prev_p
            # so adding the targeting relation curr_p -> next_p would create a triangle
            # this is separate to the following condition because the prev_p -> curr_p targeting relation
            # will not have been added to targeting_graph at this point!
            prev_p_is_target_of_next_p = prev_p in self.targeting_graph.get(next_p, set())
            if prev_p_is_target_of_next_p:
                return False

            # detects situations where one of the existing targets of next_p has curr_p as a target,
            # and so adding the targeting relation curr_p -> next_p would create a triangle
            curr_p_is_target_of_one_of_next_p_s_targets = any(
                curr_p in self.targeting_graph.get(next_p_targ, set())
                for next_p_targ in self.targeting_graph.get(next_p, set())
            )
            if curr_p_is_target_of_one_of_next_p_s_targets:
                return False

        # if none of the above conditions fail then the constraints are satisfied (for now)
        return True

    def lengthen_chain(self,
                       chain: List[str],
                       remaining_players: List[str],
                       no_triangles=True,
                       no_teammates=True,
                       no_mutuals=True) -> List[str]:
        """Extends the chain subject to specified constraints,
        returning players that weren't added due to failing a constraint."""
        unused_players = []
        for next_p in remaining_players:
            curr_p = chain[-1] if len(chain) > 0 else None
            prev_p = chain[-2] if len(chain) > 1 else None
            if self.check_constraints(next_p, curr_p, prev_p,
                                 no_triangles=no_triangles, no_teammates=no_teammates, no_mutuals=no_mutuals):
                chain.append(next_p)
            else:
                unused_players.append(next_p)
                # constraints are only relaxed to prevent an impasse
                # thus, once the chain is lengthened they should be enforced again
                no_teammates, no_mutuals, no_triangles = True, True, True

        # The chain is represented as a terminating list, but actually represents something cyclical.
        # If we extend the chain to use all the players then these constraints become relevant and need to be checked.
        if len(unused_players) == 0 and not (
                self.check_constraints(chain[0], chain[-1], chain[-2],
                                       no_triangles=no_triangles, no_teammates=no_teammates, no_mutuals=no_mutuals)
                and self.check_constraints(chain[1], chain[0], chain[-1],
                                           no_triangles=no_triangles, no_teammates=no_teammates, no_mutuals=no_mutuals)
        ):
            # if the chain is invalid, then adding the last player was invalid.
            unused_players = [chain.pop(-1)]  # this is fine because we only get here if there are no (other) unused players

        return unused_players

    def new_chain(self,
                  no_triangles: bool = True,
                  no_teammates: bool = True,
                  no_mutuals: bool = True) -> List[str]:
        """Generate chain that satisfies constraints"""

        # shuffle list of players
        remaining_players = list(self.players)
        random.shuffle(remaining_players)

        chain = []

        while remaining_players:
            remaining_before = len(remaining_players)
            remaining_players = self.lengthen_chain(chain, remaining_players)
            # gradually relax constraints if allowed and necessary
            # first we allow triangles in the targeting graph
            # then if this doesn't help, we allow teammates to target each other
            # finally if even that fails we allow mutual targeting
            if len(remaining_players) == remaining_before:
                if not no_teammates:
                    remaining_players = self.lengthen_chain(chain, remaining_players, no_teammates=False)
                    self.broke_team_constraint = True
                else:
                    raise FailedToCreateChainException()
                if len(remaining_players) == remaining_before:
                    if not no_triangles:
                        remaining_players = self.lengthen_chain(chain, remaining_players,
                                                                no_triangles=False, no_teammates=False)
                        self.broke_triangle_constraint = True
                    else:
                        raise FailedToCreateChainException()
                    if len(remaining_players) == remaining_before:
                        if not no_mutuals:
                            remaining_players = self.lengthen_chain(chain, remaining_players,
                                                                    no_triangles=False,
                                                                    no_teammates=False,
                                                                    no_mutuals=False)
                            self.broke_mutual_constraint = True
                        else:
                            raise FailedToCreateChainException()

        # save the new edges
        for (targeter, targetee) in zip(chain, itertools.chain(chain[1:], [chain[0]])):
            self.targeting_graph.setdefault(targeter, set()).add(targetee)

        return chain

    def reset(self):
        """Called when initial graph generation is re-attempted 'from scratch'"""
        self.targeting_graph.clear()
        self.broke_triangle_constraint = False
        self.broke_team_constraint = False
        self.broke_mutual_constraint = False


@dataclasses.dataclass
class TargetingParameter:
    name: str
    default_value: int
    description: str


@registered_plugin
class TargetingPlugin(AbstractPlugin):
    """
    Are YOU considering editing the TargetingPlugin in the middle of the game?
    Don't.
    Just don't.
    Do it between games.
    """

    def __init__(self):
        super().__init__("TargetingPlugin")
        self.exports = [
            Export(
                "targeting_debug_graph",
                "Targeting graph diagnostics",
                self.ask_debug_graph,
                self.answer_debug_graph,
                categories=("Debug", "Targeting"),
            ),
            # 'config' exports
            DangerousExport(
                "targeting_set_player_seeds",
                display_name="Set player seeds for targeting graph",
                ask=self.ask_set_seeds,
                answer=self.answer_set_seeds,
                danger_explanation=self.danger_explanation,
                categories=("Targeting",),
            ),
            DangerousExport(
                "targeting_set_teams",
                display_name="Set teams for targeting graph",
                ask=self.ask_set_teams,
                answer=self.answer_set_teams,
                danger_explanation=self.danger_explanation,
                categories=("Targeting",),
            ),
            DangerousExport(
                "targeting_set_random_seed",
                display_name="Set random seed for targeting graph",
                ask=self.ask_set_random_seed,
                answer=self.answer_set_random_seed,
                danger_explanation=self.danger_explanation,
                categories=("Targeting",),
            ),
            DangerousExport(
                "targeting_disable_initial_seeding",
                display_name="Seed targeting graph only for updates",
                ask=self.ask_set_initial_seeding,
                answer=self.answer_set_initial_seeding,
                danger_explanation=self.danger_explanation,
                categories=("Debug",),
            ),
            DangerousExport(
                "targeting_set_advanced_params",
                display_name="Advanced targeting graph parameters",
                ask=self.ask_set_targeting_params,
                answer=self.answer_set_targeting_params,
                danger_explanation=self.danger_explanation,
                categories=("Debug",),
            ),
        ]

        self.targeting_parameters = [
            TargetingParameter(
                name="targets_per_player",
                default_value=3,
                description="Number of targets per player (= number of players targeting each player also)",
            ),
            TargetingParameter(
                name="no_teams_threshold",
                default_value=10000,
                description="Number of consecutive failures to create a chain before allowing players to have a TEAMMATE"
                            " as a target or allowing a SEED to have another SEED as a target",
            ),
            TargetingParameter(
                name="no_triangles_threshold",
                default_value=20000,
                description="Number of consecutive failures to create a chain before allowing TRIANGLES in the targeting graph",
            ),
            TargetingParameter(
                name="no_mutuals_threshold",
                default_value=30000,
                description="Number of consecutive failures to create a chain before allowing two players to have EACH OTHER as targets",
            ),
            TargetingParameter(
                name="start_over_threshold",
                default_value=40000,
                description="Number of consecutive failures to create a chain before STARTING FROM SCRATCH",
            ),
            TargetingParameter(
                name="relaxation_threshold",
                default_value=100000,
                description="Number of attempts to create chains before relaxing ALL constraints EXCEPT each player "
                            "having the same number of targets as the number of people targeting them",
            ),
            TargetingParameter(
                name="max_tries",
                default_value=200000,
                description="Number of attempts to create chains before giving up"
            )
        ]

        self.tp_defaults = {param.name: param.default_value for param in self.targeting_parameters}

        self.html_ids = {
            "Seeds": self.identifier + "_seeds",
            "Random Seed": self.identifier + "_random_seed",
            "Initial Seeding": self.identifier + "_initial_seeding",
            "Teams": self.identifier + "_teams",
            "Skip Setup": self.identifier + "_skip_setup",
        }

        self.html_ids.update(
            {param.name: self.identifier + "_" + param.name.lower() for param in self.targeting_parameters})

        Assassin.__last_emailed_targets = self.assassin_property("last_emailed_targets", (), store_default=False)

    def set_targeting_param(self, name: str, val: int):
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {}).setdefault("targeting_params", {})[name] = val

    def get_targeting_param(self, name: str) -> int:
        return GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {}).setdefault("targeting_params", {})\
            .setdefault(name, self.tp_defaults[name])

    def on_request_setup_game(self, game_type: str) -> List[HTMLComponent]:
        if self.get_last_emailed_event() > -1:
            return [
                Label("[TARGETING] Skipping targeting config, as emails have already been sent out with targets."),
                HiddenTextbox(self.html_ids["Skip Setup"], ""),
            ]
        else:
            return [
                *self.ask_set_seeds(),
                # I have omitted setting the random seed since it's not strictly necessary,
                # but maybe we do want the umpire to set this?
            ]

    def on_setup_game(self, htmlResponse) -> List[HTMLComponent]:
        if self.html_ids["Skip Setup"] in htmlResponse:
            return []
        else:
            return [
                *self.answer_set_seeds(htmlResponse),
            ]

    def get_last_emailed_event(self) -> int:
        return int(GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {}).setdefault("last_emailed_event", -1))

    def on_hook_respond(self, hook: str, htmlResponse, data) -> List[HTMLComponent]:
        if hook == "SRCFPlugin_email":
            response = []
            current_graph = self.compute_targets(response)

            if not current_graph:
                return []

            email_list: List[Email] = data
            for email in email_list:
                assassin = email.recipient
                target_strs = []
                if assassin.identifier not in current_graph:
                    continue
                for target_identifier in current_graph[assassin.identifier]:
                    target_assassin = ASSASSINS_DATABASE.assassins[target_identifier]
                    target_strs.append(
                        EMAIL_SINGLE_TARGET_TEMPLATE.format(
                            NAME=target_assassin.real_name,
                            COLLEGE=target_assassin.college,
                            ADDRESS=target_assassin.address,
                            WATER_STATUS=target_assassin.water_status,
                            NOTES=target_assassin.notes
                        )
                    )

                email_content = EMAIL_TARGETS_TEMPLATE.format(
                    TARGETS="\n\n\n".join(target_strs)
                )

                # only send email if targets for this user have changed
                targets_changed = any(
                    a not in current_graph[assassin.identifier] for a in assassin.__last_emailed_targets)
                targets_changed |= len(current_graph[assassin.identifier]) != len(assassin.__last_emailed_targets)

                email.add_content(
                    plugin_name="TargetingPlugin",
                    content=email_content,
                    require_send=targets_changed
                )
                # record the emailed targets, if emails are actually being sent.
                # the component is named confusingly. Here, True means *do* send emails!
                if htmlResponse.get("SRCFPlugin_dry_run", True):
                    assassin.__last_emailed_targets = current_graph[assassin.identifier]

            # we still record the last emailed event because it's useful for detecting whether any emails have been sent
            # out
            if EVENTS_DATABASE.events and htmlResponse.get("SRCFPlugin_dry_run", True):
                max_event: Event = max((e for e in EVENTS_DATABASE.events.values()), key=lambda e: e.get_numerical_id())
                GENERIC_STATE_DATABASE.arb_state[self.identifier]["last_emailed_event"] = max_event.get_numerical_id()
            return response
        return []

    def on_data_hook(self, hook: str, data):
        if hook == "WantedPlugin_targeting_graph":
            # note: targeting graph is only requested when using Event -> Create
            graph = {
                assassin.identifier: assassin.__last_emailed_targets
                for assassin in ASSASSINS_DATABASE.get_filtered(include=lambda a: a.__last_emailed_targets,
                                                                include_hidden=True)
            }

            # backwards compatibility for a smoother transition during live game
            if not graph:
                graph = self.compute_targets([])

            data["targeting_graph"] = graph

    def danger_explanation(self) -> str:
        if int(GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("last_emailed_event", -1)) > -1:
            return ("Targets have already been sent out to players. "
                   "Changing targeting settings will change players' targets!")
        else:
            return ""

    def ask_set_seeds(self):
        return [
            Label("Seeding players will cause the targeting algorithm to avoid these players targeting each other if "
                  "possible."),
            SelectorList(
                identifier=self.html_ids["Seeds"],
                title="Choose which assassins should be seeded",
                options=sorted(filter_to_targetable(ASSASSINS_DATABASE.assassins)),
                defaults=GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("seeds", [])
            )
        ]

    def answer_set_seeds(self, htmlResponse):
        seeds = htmlResponse[self.html_ids["Seeds"]]
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {})["seeds"] = seeds
        return [Label("[TARGETING] Set seeded players")]

    def ask_set_teams(self):
        return [
            Label("The targeting algorithm will seek to avoid players within the same team targeting each other. "
                  "Note that seeding will take precedence over teams when the algorithm can only satisfy one of these "
                  "constraints."),
            TeamsEditor(self.html_ids["Teams"], "Teams to be respected by the targeting algorithm",
                        filter_to_targetable(sorted(ASSASSINS_DATABASE.assassins, key=lambda s: s.lower())),
                        GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("teams", []))
        ]

    def answer_set_teams(self, htmlResponse):
        teams = htmlResponse[self.html_ids["Teams"]]
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {})["teams"] = teams
        return [Label("[TARGETING] Successfully updated teams!")]

    def ask_set_random_seed(self):
        return [
            IntegerEntry(
                identifier=self.html_ids["Random Seed"],
                title="Enter new random seed",
                default=self.seed
            )
        ]

    def answer_set_random_seed(self, htmlResponse):
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {})["random_seed"] = htmlResponse[
            self.html_ids["Random Seed"]]
        return [Label(f"[TARGETING] Set random seed to: {self.seed}")]

    def ask_set_initial_seeding(self):
        return [
            Checkbox(
                identifier=self.html_ids["Initial Seeding"],
                title="Seed only for updates?",
                checked=GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("use_seeds_for_updates_only", False)
            )
        ]

    def answer_set_initial_seeding(self, htmlResponse):
        use_seeds_for_updates_only = htmlResponse[self.html_ids["Initial Seeding"]]
        GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {})["use_seeds_for_updates_only"] = use_seeds_for_updates_only
        answer = "won't" if use_seeds_for_updates_only else "will"
        return [Label(f"[TARGETING] We {answer} use seeds for the initial targeting graph.")]

    def ask_set_targeting_params(self) -> List[HTMLComponent]:
        return [
            IntegerEntry(
                title=param.description,
                default=self.get_targeting_param(param.name),
                identifier=self.html_ids[param.name]
            ) for param in self.targeting_parameters
        ]

    def answer_set_targeting_params(self, html_response) -> List[HTMLComponent]:
        for param in self.targeting_parameters:
            self.set_targeting_param(param.name, html_response[self.html_ids[param.name]])

        return [
            Label(title=f"Parameter {param.name} set to {html_response[self.html_ids[param.name]]}")
            for param in self.targeting_parameters
        ]

    def render_assassin_summary(self, assassin: Assassin) -> List[AttributePairTableRow]:
        graph = self.compute_targets([])  # we don't care about any issues that arise
        response: List[AttributePairTableRow] = []
        if assassin.identifier not in graph:
            return []
        old_targets = set(assassin.__last_emailed_targets)
        current_targets = set(graph[assassin.identifier])
        new_targets = set()
        i = 0
        for target in current_targets:
            if target in old_targets:
                i += 1
                response.append((f"Target {i}", target))
                old_targets.discard(target)
            else:
                new_targets.add(target)
        for target in new_targets:
            i += 1
            response.append((f"Target {i} (NEW)", target))
            if old_targets:
                response.append((f"Target {i} (OLD)", old_targets.pop()))

        num_attackers = 0
        for (attacker, targets) in graph.items():
            if assassin.identifier in targets:
                response.append((f"Attacker {num_attackers+1}", attacker))
                num_attackers += 1

        return response

    @property
    def seed(self):
        return GENERIC_STATE_DATABASE.arb_state.setdefault(self.identifier, {}).setdefault("random_seed", 28082024)

    def compute_targets(self, response: list, max_event=float("Inf")) -> Dict[str, List[str]]:
        """
        New graph algorithm that allows for team constraints.
        Rather than spacing seeds out within each chain, seeds/teammates are simply no longer allowed to have each other
        as targets.
        Imagine a nearly-complete graph of all the players where the edges missing are those that connect teammates with
        each other (where the seeds are counted as a "team"). What we want is three Hamiltonian cycles of this graph
        such that when put together into a targeting graph they also satisfy the constraints of
            - no duplicate targets (so that each player has 3 targets and 3 assassins)
            - no mutual targets (because some players having their targets also trying to kill them is an unfair disadvantage)
            - no triangles (because killing someone who might have killed someone targeting you is silly)
        The approach taken here is essentially to take a random walk through the graph subject to these constraints and
        start over if we hit a dead end. Finding Hamiltonian cycles is an NP problem but we expect the graph to be dense
        enough that in practice they'll be easy to find. Hence I didn't bother with backtracking, and instead allowed
        for constraints to be dropped if valid cycles can't be found.

        IMPORTANT: If you ever think about editing this function, don't.
                   If you still want to, make sure any change you make is
                   DETERMINISTIC with respect to the initial seed.

        UNDER NO CIRCUMSTANCES SHOULD YOU CHANGE THIS FUNCTION IN THE MIDDLE
        OF THE GAME WITHOUT RISK OF SEVERE CONSEQUENCES.
        """

        teams = [set(t) for t in GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("teams", [])]
        # if teams are not set, use old targeting algo instead
        if not teams:
            return self.old_compute_targets(response, max_event)

        # reset the seed for determinism
        random.seed(self.seed)

        players = filter_to_targetable(ASSASSINS_DATABASE.assassins)

        # Targeting graphs with 7 or fewer players are non-trivial to generate random graphs for, and don't
        # last long anyway.
        if len(players) <= 7:
            response.append(Label("[TARGETING] Refusing to generate a targeting graph (too few full players)."))
            return {}

        # and also seed constraints, when enabled
        # (note the seeds are essentially just another team!)
        player_seeds = {p for p in GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("seeds", [])}
        use_seeds_for_updates_only = GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get(
            "use_seeds_for_updates_only", False)
        if not use_seeds_for_updates_only:
            teams.append(player_seeds)

        # player -> teams mapping for checking seeding constraints
        player_teammate_mapping = {p: {teammate for t in teams for teammate in t if p in t} for p in players}


        TARGETS_PER_PLAYER = self.get_targeting_param("targets_per_player")

        # controls how quickly to give up on enforcing constraints (rather than restarting from scratch)
        RELAXATION_THRESHOLD = self.get_targeting_param("relaxation_threshold")

        # controls how many times to try to generate a new chain before restarting from scratch
        START_OVER_THRESHOLD = self.get_targeting_param("start_over_threshold")

        # controls how many times to try to enforce each constraint
        NO_TEAMS_THRESHOLD = self.get_targeting_param("no_teams_threshold")
        NO_TRIANGLES_THRESHOLD = self.get_targeting_param("no_triangles_threshold")
        NO_MUTALS_THRESHOLD = self.get_targeting_param("no_mutuals_threshold")

        # we generate the initial targeting graph by generating 3 'chains', which are lists of all targetable players
        # in different permutations each representating a Hamiltonian cycle that will be in the targeting graph.
        # the ChainGenerator object handles the logic to enforce the various constraints on the targeting graph and to
        # catch when constraints are relaxed, if allowed.
        chain_generator = ChainGenerator(
            players=players,
            targeting_graph={},
            player_teammate_mapping=player_teammate_mapping
        )

        MAX_TRIES = self.get_targeting_param("max_tries")

        consecutive_fails = 0
        chains = []
        for i in range(MAX_TRIES):
            # in certain cases (especially with the complexity of the teams constraint) it may be difficult to generate
            # a valid initial graph. If this is the case, we allow ChainGenerator to relax constraints, for the sake of
            # starting the game.
            try:
                enforce_constraints = i < RELAXATION_THRESHOLD
                chains.append(chain_generator.new_chain(
                                        no_teammates=enforce_constraints and (consecutive_fails < NO_TEAMS_THRESHOLD),
                                        no_triangles=enforce_constraints and (consecutive_fails < NO_TRIANGLES_THRESHOLD),
                                        no_mutuals=enforce_constraints and (consecutive_fails < NO_MUTALS_THRESHOLD)
                ))
                consecutive_fails = 0
                if len(chains) == TARGETS_PER_PLAYER:
                    break
            except FailedToCreateChainException:
                consecutive_fails += 1
                if consecutive_fails >= START_OVER_THRESHOLD:
                    chains = []
                    chain_generator.reset()
                    consecutive_fails = 0
        else:
            response.append(
                Label(f"[TARGETING] CRITICAL: Failed to generate a valid initial targeting graph after {MAX_TRIES} "
                      "tries. Aborting.")
            )
            return {}

        if chain_generator.broke_team_constraint:
            response.append(Label(
                "[TARGETING] WARNING: Could not enforce constraint of no intra-team targets in initial graph."
            ))
        if chain_generator.broke_triangle_constraint:
            response.append(Label(
                "[TARGETING] WARNING: Could not enforce constraint of no triangles in initial graph."
            ))
        if chain_generator.broke_mutual_constraint:
            response.append(Label(
                "[TARGETING] WARNING: Could not enforce constraint of no mutual targets in initial graph."
            ))

        # convert sets of targets into lists...
        targeting_graph = {
            p: list(targets) for p, targets in chain_generator.targeting_graph.items()
        }
        return self._process_graph_updates(targeting_graph, response, max_event, set(player_seeds), teams)

    def old_compute_targets(self, response, max_event=100000000000000000):
        """
        OLD TARGETING ALGO (refactored and with chunking of deaths when there are too many deaths per event)
        Still used when targeting teams aren't set, because it deals with seeds better.

        Deterministically computes the targeting graph given current events.

        IMPORTANT: If you ever think about editing this function, don't.
                   If you still want to, make sure any change you make is
                   DETERMINISTIC with respect to the initial seed.

        UNDER NO CIRCUMSTANCES SHOULD YOU CHANGE THIS FUNCTION IN THE MIDDLE
        OF THE GAME WITHOUT RISK OF SEVERE CONSEQUENCES.
        """

        # reset the seed for determinism
        random.seed(self.seed)

        # collect all targetable assassins
        players = filter_to_targetable(ASSASSINS_DATABASE.assassins)

        # Targeting graphs with 7 or less players are non-trivial to generate random graphs for, and don't
        # last long anyway.
        if len(players) <= 7:
            response.append(Label("[TARGETING] Refusing to generate a targeting graph (too few full players)."))
            return {}

        # FIRST STEP, get initial targets
        # we use a hash set to cache combinations disallowed in subsequent chains.
        # (i.e., a targets b in chain one means a cannot target b and b cannot target a in chain two)
        claimed_combos = set()

        # We must respect any seeding constraints.
        player_seeds = filter_to_targetable(GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get("seeds", []))

        use_seeds_for_updates_only = GENERIC_STATE_DATABASE.arb_state.get(self.identifier, {}).get(
            "use_seeds_for_updates_only", False)

        def seed_shuffle(chain):
            if not player_seeds or use_seeds_for_updates_only:
                random.shuffle(chain)
                return chain

            chain_no_seeds = [p for p in chain if p not in player_seeds]

            if not chain_no_seeds:
                random.shuffle(player_seeds)
                return player_seeds

            random.shuffle(chain_no_seeds)
            random.shuffle(player_seeds)

            output = []
            increase_factor = len(chain_no_seeds) / len(player_seeds)
            player_seeds_pointer = 0
            chain_no_seeds_pointer = 0
            balance = 0
            while chain_no_seeds_pointer < len(chain_no_seeds) and player_seeds_pointer < len(player_seeds):
                if balance > 0:
                    output.append(chain_no_seeds[chain_no_seeds_pointer])
                    chain_no_seeds_pointer += 1
                    balance -= 1
                elif balance <= 0:
                    output.append(player_seeds[player_seeds_pointer])
                    balance += increase_factor
                    player_seeds_pointer += 1
            return output + chain_no_seeds[chain_no_seeds_pointer:] + player_seeds[player_seeds_pointer:]

        def new_unique_chain(abort_after=1000):
            chain = [p for p in players]
            chain = seed_shuffle(chain)
            tries = 0
            last_chain = chain
            while any((a, b) in claimed_combos or (b, a) in claimed_combos
                      for (a, b) in zip(chain, chain[1:] + [chain[0]])):
                if tries >= abort_after:
                    raise FailedToCreateChainException()
                chain = seed_shuffle(chain)
                tries += 1

            for (a, b) in zip(chain, chain[1:] + [chain[0]]):
                claimed_combos.add((a, b))
                claimed_combos.add((b, a))

            return chain

        TARGETS_PER_PLAYER = self.get_targeting_param("targets_per_player")
        while True:
            try:
                chains = [new_unique_chain() for _ in range(TARGETS_PER_PLAYER)]
                break
            except FailedToCreateChainException:
                # edge case where chain one and two create an impossibility result for chain three to exist
                # occurs commonly at lower numbers
                claimed_combos = set()

        # who the player P is targeting
        targeting_graph = {P: [] for P in players}

        for c in chains:
            for (targeter, targetee) in zip(c, c[1:] + [c[0]]):
                targeting_graph[targeter].append(targetee)

        return self._process_graph_updates(targeting_graph, response, max_event, set(player_seeds))

    def _process_graph_updates(
            self,
            targeting_graph: Dict[str, List[str]],
            response: list,
            max_event = float("Inf"),
            player_seeds_set: Set[str] = set(),
            player_teams: Sequence[Set[str]] = ()
    ) -> Dict[str, List[str]]:

        # 'inverse' of targeting graph: i.e. maps from players to those who have them as a target
        targeters_graph = {}
        for p, targets in targeting_graph.items():
            for t in targets:
                targeters_graph.setdefault(t, []).append(p)

        # counter to what might seem intuitive, events must be sorted by secret ID and not when they occurred in game
        # secret ID is monotonically increasing in order of events being added and can't be changed by the user
        # (but event datetime isn't)
        # using secret ID means users can't screw with the determinacy
        events = [e_model for e_model in EVENTS_DATABASE.events.values()]
        events.sort(key=lambda e: e.get_numerical_id())

        for e in events:
            if e.get_numerical_id() > max_event:
                break

            deaths = filter_to_targetable((victim for (_, victim) in e.kills))

            if not deaths:
                continue

            # the retargeting algo is factorial in the number of deaths per update
            # so limit to 3 deaths per update
            CHUNK_SIZE = 3
            chunked_deaths = [deaths[i:i+CHUNK_SIZE] for i in range(0, len(deaths), CHUNK_SIZE)]

            for deaths in chunked_deaths:
                # try to fix with triangle elimination
                # this function has side effects
                success = self.update_graph(response, targeting_graph, targeters_graph, deaths, player_seeds_set, player_teams)
                if success:
                    continue

                success = self.update_graph(
                    response,
                    targeting_graph,
                    targeters_graph,
                    deaths,
                    player_seeds_set,
                    player_teams,
                    allow_mutual_team_targets=True
                )

                if success:
                    response.append(
                        Label("[TARGETING] WARNING: Teams have been violated due to an unavoidable graph collapse."))
                    continue

                success = self.update_graph(
                    response,
                    targeting_graph,
                    targeters_graph,
                    deaths,
                    player_seeds_set,
                    player_teams,
                    allow_mutual_team_targets=True,
                    allow_mutual_seed_targets=True
                )

                if success:
                    response.append(
                        Label("[TARGETING] WARNING: Seeding has been violated due to an unavoidable graph collapse."))
                    continue

                success = self.update_graph(
                    response,
                    targeting_graph,
                    targeters_graph,
                    deaths,
                    player_seeds_set,
                    player_teams,
                    allow_mutual_team_targets=True,
                    allow_mutual_seed_targets=True,
                    allow_triangles=True
                )

                if success:
                    response.append(
                        Label("[TARGETING] WARNING: The targeting graph contains a triangle due to an unavoidable graph collapse."))
                    continue

                success = self.update_graph(
                    response,
                    targeting_graph,
                    targeters_graph,
                    deaths,
                    player_seeds_set,
                    player_teams,
                    allow_mutual_team_targets=True,
                    allow_mutual_seed_targets=True,
                    allow_triangles=True,
                    allow_mutual_targets=True
                )

                if success:
                    response.append(
                        Label("[TARGETING] WARNING: Two assassins target each other due to an unavoidable graph collapse."))
                    continue

                response.append(
                    Label("[TARGETING] CRITICAL: The targeting graph 3-targets 3-targeting invariant cannot be maintained."
                          " Targeting has been ABORTED. IT IS TIME TO BEGIN OPEN SEASON."))
                return {}

        return targeting_graph

    def update_graph(
            self,
            response: List[Label],
            targeting_graph: Dict[str, List[str]],
            targeters_graph: Dict[str, List[str]],
            deaths: List[str],
            player_seeds: Set[str],
            player_teams: Sequence[Set[str]] = (),
            allow_mutual_team_targets: bool = False,
            allow_mutual_seed_targets: bool = False,
            allow_triangles: bool = False,
            allow_mutual_targets: bool = False,
            limit_checks=1000000
    ) -> bool:
        """
        Updates the targeting graph given a list of deaths.

        The problem is constraint satisfaction so a Prolog-style "generate-and-test" is sufficient.
        """

        # remove duplicated deaths
        # note that we can't just convert to set because this is non-deterministic!!
        processable_deaths = []
        visited = set()
        for d in deaths:
            if d in visited or d not in targeting_graph:
                response.append(
                    Label(f"WARNING: {d} has been killed more than once. Skipping this player when updating graph...")
                )
            else:
                processable_deaths.append(d)
                visited.add(d)

        deaths = processable_deaths

        # collect a list of [non-unique] players who need new targets
        targeters = sum((targeters_graph[d] for d in deaths), start=[])
        targeters = [t for t in targeters if t not in deaths]

        # collect a list of [non-unique]
        targeting = sum((targeting_graph[d] for d in deaths), start=[])
        targeting = [t for t in targeting if t not in deaths]

        # we assume as a precondition the "3-targeters, 3-targeting" invariant.
        # this guarantees len(targeters) == len(targeting)
        assert (len(targeters) == len(targeting))

        # to generate-and-test all matchings, we can permute one list and zip it with the second
        new_targets: List[Tuple[str, str]]
        checks = 0
        for targeters_permutation in itertools.permutations(targeters):
            # events with a huge number of deaths can be spiral badly in extremely rare edge cases
            # thanks to the factorial function, so I've put in a check to abort instead of stalling
            if checks > limit_checks:
                response.append(Label(
                    "[TARGETING] WARNING: Aborted search check due to excessive depth. This can happen if you added "
                    "many deaths in one event, and only exists as a safety check to avoid the app stalling."))
                return False
            checks += 1

            # list of [(targeter, targeted), (a, b), ...]
            new_targets = list(zip(targeters_permutation, targeting))

            # Constraint 0: no one can get a target they already have
            if any(b in targeting_graph[a] for (a, b) in new_targets):
                continue

            # Constraint 1: no one targets themselves
            if any(a == b for (a, b) in new_targets):
                continue

            # Constraint 2: no one targets anyone who ALREADY targets them
            # Ignore conditions: allow_mutual_targets=True
            if not allow_mutual_targets and any(b in targeters_graph[a] for (a, b) in new_targets):
                continue

            # Constraint 3: no mutual targets are being created
            # Ignore conditions: allow_mutual_targets=True
            if not allow_mutual_targets:
                observed_target_pairs = set()
                any_clashes = False
                for (a, b) in new_targets:
                    if (b, a) in observed_target_pairs:
                        any_clashes = True
                        break
                    observed_target_pairs.add((a, b))
                if any_clashes:
                    continue

            # Constraint 4: no triangles are formed
            # (a triangle is any targeting of players (eg) Vendetta, OHare, and O-Ren Ishii such that
            # Vendetta targets OHare targets O-Ren Ishii targets Vendetta
            # V -> OH -> OR -> V)
            # Ignore conditions: allow_triangles=True
            if not allow_triangles:
                # precondition: assume triangle elimination has been performed up to this point.
                # While triangle elimination originated with the previous AU, Peter has a good description of it:
                # "only check the targets of the newly assigned targets' targets,
                # and check for matches with their respective targetters"
                # Which is a mouthful but makes sense if you draw yourself a diagram like this:
                #          ____> p3
                # A --> B |----> p2
                #         |____> p1
                # To eliminate triangles, we require that p1, p2, and p3 don't target A
                any_clashes = False
                for (a, b) in new_targets:
                    if any(a in targeting_graph[p] for p in targeting_graph[b]):
                        any_clashes = True
                        break
                if any_clashes:
                    continue

            # Constraint 5: limit mutual seed targeting
            # ideally, we try to avoid two seeds targeting each other
            if not allow_mutual_seed_targets:
                any_clashes = False
                for (a, b) in new_targets:
                    if a in player_seeds and b in player_seeds:
                        any_clashes = True
                        break
                if any_clashes:
                    continue

            # Constraint 6: limit targeting within teams
            # This is a separate constraint, because seeds take precedence over teams when relaxing constraints
            if not allow_mutual_team_targets and any(
                    a in team and b in team for team in player_teams for a, b in new_targets
            ):
                continue

            # If we reach here without being forced to `continue`, update the graph and return True
            for t in targeters:
                targeting_graph[t] = [targ for targ in targeting_graph[t] if targ not in deaths]

            for d in deaths:
                for targ in targeting_graph[d]:
                    if targ in deaths:
                        continue
                    targeters_graph[targ].remove(d)
                del targeters_graph[d]
                del targeting_graph[d]

            for (new_targeter, new_target) in new_targets:
                targeting_graph[new_targeter].append(new_target)
                targeters_graph[new_target].append(new_targeter)

            return True
        return False

    def ask_debug_graph(self) -> List[HTMLComponent]:
        return []

    def answer_debug_graph(self, _) -> List[HTMLComponent]:
        """Export to help with debugging the targeting graph.
        Lists changes since the last emailed targets, and triangles and mutual targets in both the cached and computed
        graphs"""
        computed_targ_graph = self.compute_targets([])
        cached_targ_graph = {a.identifier: a.__last_emailed_targets for a in ASSASSINS_DATABASE.get_filtered(include_hidden=True)}
        BLANK = ((),)
        components = []

        # differences
        differences = []
        for ident, targs in computed_targ_graph.items():
            cached_targs = cached_targ_graph.get(ident, ())
            new_targs = [t for t in targs if t not in cached_targs]
            old_targs = [t for t in cached_targs if t not in targs]
            differences.extend(zip((ident for _ in new_targs), old_targs, new_targs))

        components.extend((
            Label("Target changes between cached and computed targets:"),
            Table(differences or BLANK, headings=("Player".ljust(40), "Old Target".ljust(40), "New Target".ljust(40)))
        ))

        # constraints
        for targ_graph, name in ((computed_targ_graph, "Computed Targets:"), (cached_targ_graph, "Cached Targets:")):
            mutuals = []
            triangles = []
            for a1, targs1 in targ_graph.items():
                for a2 in targs1:
                    for a3 in targ_graph[a2]:
                        if a3 == a1 and (a2, a1) not in mutuals:
                            mutuals.append((a1, a2))
                        if a1 in targ_graph[a3] and (a2, a3, a1) not in triangles and (a3, a1, a2) not in triangles:
                            triangles.append((a1, a2, a3))
            components.extend((
                Label(name),
                Label(f"{len(triangles)} Triangles"),
                Table(triangles or BLANK),
                Label(f"{len(mutuals)} Mutual targets"),
                Table(mutuals or BLANK),
            ))

        return components
