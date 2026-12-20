"""Tests for the GUI frontend (AU2/frontends/gui): the component codec, the flow engine, prompts, and the server."""
import datetime
import http.client
import json
import threading

import pytest

from AU2 import TIMEZONE
from AU2.database.AssassinsDatabase import ASSASSINS_DATABASE
from AU2.database.EventsDatabase import EVENTS_DATABASE
from AU2.frontends.gui.codec import FormCodec, FormErrors
from AU2.frontends.gui.server import GuiServer
from AU2.frontends.gui.session import Flow, GuiPromptHandler, GuiSession, JobRunner
from AU2.html_components.component_utils import prepare_components
from AU2.html_components.DependentComponents.AssassinDependentIntegerEntry import AssassinDependentIntegerEntry
from AU2.html_components.DependentComponents.AssassinPseudonymPair import AssassinPseudonymPair
from AU2.html_components.MetaComponents.Dependency import Dependency
from AU2.html_components.SimpleComponents.Checkbox import Checkbox
from AU2.html_components.SimpleComponents.DatetimeEntry import DatetimeEntry
from AU2.html_components.SimpleComponents.HiddenTextbox import HiddenTextbox
from AU2.html_components.SimpleComponents.HtmlEntry import HtmlEntry
from AU2.html_components.SimpleComponents.InputWithDropDown import InputWithDropDown
from AU2.html_components.SimpleComponents.IntegerEntry import IntegerEntry
from AU2.html_components.SimpleComponents.Label import Label
from AU2.html_components.SimpleComponents.OptionalIntegerEntry import OptionalIntegerEntry
from AU2.html_components.SimpleComponents.SelectorList import SelectorList
from AU2.html_components.SpecialComponents.DigitsChallenge import DigitsChallenge
from AU2.html_components.SpecialComponents.EditablePseudonymList import EditablePseudonymList, PseudonymData
from AU2.plugins.CorePlugin import AVAILABLE_PLUGINS, PLUGINS
from AU2.plugins.util import prompts
from AU2.test.test_utils import MockGame, plugin_test, some_players


def default_values(specs):
    """What the browser sends if the user changes nothing (mirrors each kind's init/value in app.js)."""
    out = {}
    for s in specs:
        k = s["kind"]
        if k in ("label", "table", "hidden"):
            continue
        if k in ("checkbox", "text", "textarea", "number", "datetime"):
            out[s["key"]] = s["value"]
        elif k == "select":
            out[s["key"]] = s["selected"] if s["selected"] >= 0 else (0 if s["options"] else None)
        elif k == "multiselect":
            out[s["key"]] = s["selected"]
        elif k == "pseudonym_pair":
            out[s["key"]] = s["selected"]
        elif k == "reports":
            out[s["key"]] = s["reports"]
        elif k in ("kills", "kill_select", "assassin_select"):
            out[s["key"]] = s["selected"]
        elif k == "per_assassin":
            out[s["key"]] = s["values"]
        elif k == "pseudonyms":
            out[s["key"]] = {"existing": s["entries"], "new": []}
        elif k == "teams":
            out[s["key"]] = s["teams"]
        elif k == "email":
            out[s["key"]] = {"mode": "UPDATES ONLY", "manual": []}
        elif k == "crimes":
            out[s["key"]] = s["values"]
        elif k == "transfer":
            out[s["key"]] = {"gainers": s["gainers"], "losers": s["losers"]}
        else:
            out[s["key"]] = None
    return out


def spec_for(specs, identifier):
    return next(s for s in specs if s["id"] == identifier)


class TestCodec:
    def test_simple_components_round_trip(self):
        dt = datetime.datetime(2025, 1, 2, 3, 4, tzinfo=TIMEZONE)
        codec = FormCodec([
            Label("hello"),
            HiddenTextbox("hidden", "secret"),
            Checkbox("check", "Check?", checked=True),
            IntegerEntry("int", "Int", 3),
            OptionalIntegerEntry("optint", "Opt", None),
            DatetimeEntry("dt", "When", dt),
            HtmlEntry("html", "Html", "<b>hi</b>"),
            InputWithDropDown("drop", "Pick", [("First", {"a": 1}), ("Second", ("tuple", 2))], selected=("tuple", 2)),
            SelectorList("sel", "Many", ["x", "y", "z"], defaults=["z"]),
        ])
        specs = codec.specs()
        json.dumps(specs)  # must be serialisable
        assert [s["kind"] for s in specs] == ["label", "hidden", "checkbox", "number", "number", "datetime", "text"
                                              if False else "textarea", "select", "multiselect"]
        assert spec_for(specs, "drop")["selected"] == 1
        assert spec_for(specs, "sel")["selected"] == [2]
        assert spec_for(specs, "dt")["value"] == "2025-01-02 03:04"

        response = codec.decode(default_values(specs))
        assert response["hidden"] == "secret"
        assert response["check"] is True
        assert response["int"] == 3
        assert response["optint"] is None
        assert response["html"] == "<b>hi</b>"
        assert response["drop"] == ("tuple", 2)
        assert response["sel"] == ["z"]
        assert response["dt"].strftime("%Y-%m-%d %H:%M") == "2025-01-02 03:04"

    def test_invalid_input_reports_errors_per_field(self):
        codec = FormCodec([IntegerEntry("int", "Int", 3), HtmlEntry("html", "Html"),
                           DatetimeEntry("dt", "When")])
        keys = {s["id"]: s["key"] for s in codec.specs()}
        with pytest.raises(FormErrors) as e:
            codec.decode({keys["int"]: "three", keys["html"]: "<p><b>bad</p></b>", keys["dt"]: "yesterday"})
        assert set(e.value.as_dict()) == set(keys.values())

    def test_digits_challenge_is_checked_server_side(self):
        codec = FormCodec([DigitsChallenge("c", "Type {digits}")])
        spec = codec.specs()[0]
        digits = spec["title"].split()[-1]
        with pytest.raises(FormErrors):
            codec.decode({spec["key"]: "wrong"})
        assert codec.decode({spec["key"]: digits}) == {"c": True}

    def test_dependent_components_use_values_from_the_form(self):
        pair = AssassinPseudonymPair("pair", "Who", [("A", ["a0", "a1"]), ("B", ["b0"]), ("C", ["c0"])])
        points = AssassinDependentIntegerEntry("pair", "points", "Points", global_default=1)
        codec = FormCodec(prepare_components([Dependency("pair", [points, pair])]))
        specs = codec.specs()
        assert [s["kind"] for s in specs] == ["pseudonym_pair", "per_assassin"]
        a = spec_for(specs, "pair")["assassins"][0]
        assert a["default"] == 1  # latest pseudonym by default, as in the CLI
        values = {specs[0]["key"]: {"A": 0, "B": 0}, specs[1]["key"]: {"A": "5", "C": "7"}}
        # C isn't in the event any more, so its stale value is dropped
        assert codec.decode(values) == {"pair": {"A": 0, "B": 0}, "points": {"A": 5}}

    def test_pseudonym_list_only_reports_real_changes(self):
        dt = datetime.datetime(2025, 1, 2, 3, 4, tzinfo=TIMEZONE)
        codec = FormCodec([EditablePseudonymList("p", "Pseudonyms", [
            PseudonymData("First", None), PseudonymData("Second", dt), PseudonymData("", None),
            PseudonymData("Third", None)])])
        spec = codec.specs()[0]
        assert [e["index"] for e in spec["entries"]] == [0, 1, 3]  # deleted pseudonyms are hidden
        existing = [dict(e) for e in spec["entries"]]
        existing[2]["text"] = "Third edited"
        existing[1]["deleted"] = True
        updates = codec.decode({spec["key"]: {"existing": existing,
                                              "new": [{"text": "Fourth", "valid_from": ""}, {"text": " "}]}})["p"]
        assert list(updates.edited) == [3] and updates.edited[3].text == "Third edited"
        assert updates.deleted_indices == {1}
        assert [v.text for v in updates.new_values] == ["Fourth"]


class TestFlows:
    @plugin_test
    def test_every_export_can_be_displayed(self):
        """Opens every export of every plugin (bar SRCF, which needs a network login) and serialises its screens."""
        players = some_players(6)
        game = MockGame().having_assassins(players)
        game.assassin(players[0]).kills(players[1])
        enabled = {p: PLUGINS[p].enabled for p in AVAILABLE_PLUGINS}
        try:
            for p in AVAILABLE_PLUGINS:
                PLUGINS[p].enabled = p != "SRCFPlugin"
            exports = PLUGINS["CorePlugin"].get_all_exports()
            assert len(exports) > 20
            for export in exports:
                flow = Flow(export)
                screen = flow.current_screen()
                # walk through list-of-options steps by picking the first option
                while screen["stage"] == "options" and flow.fallback and not screen.get("empty"):
                    screen = flow.submit({"c0": 0})
                    assert "errors" not in screen, (export.display_name, screen)
                json.dumps(screen)
        finally:
            for p, on in enabled.items():
                PLUGINS[p].enabled = on

    @plugin_test
    def test_create_event_end_to_end(self):
        players = some_players(3)
        MockGame().having_assassins(players)
        exports = {e.display_name: e for e in PLUGINS["CorePlugin"].get_all_exports()}
        flow = Flow(exports["Event -> Create"])
        screen = flow.current_screen()
        specs = screen["fields"]
        assert specs[0]["kind"] == "pseudonym_pair" and {s["kind"] for s in specs[1:3]} == {"reports", "kills"}

        values = default_values(specs)
        killer, victim = (a["id"] for a in spec_for(specs, "CorePlugin_assassin_pseudonym")["assassins"][:2])
        values[spec_for(specs, "CorePlugin_assassin_pseudonym")["key"]] = {killer: 0, victim: 0}
        values[spec_for(specs, "CorePlugin_kills")["key"]] = [[killer, victim]]
        values[spec_for(specs, "CorePlugin_reports")["key"]] = [{"author": killer, "pseudonym": None,
                                                                 "text": "I won"}]
        values[spec_for(specs, "CorePlugin_headline")["key"]] = "[P0] kills someone"

        result = flow.submit(values)
        assert result["stage"] == "result", result
        assert any("Success" in f.get("text", "") for f in result["fields"])
        event = list(EVENTS_DATABASE.events.values())[-1]
        assert event.kills == [(killer, victim)] or list(map(tuple, event.kills)) == [(killer, victim)]
        assert event.reports[0][0] == killer and event.reports[0][1] == 0 and event.reports[0][2] == "I won"
        assert event.assassins == {killer: 0, victim: 0}

    @plugin_test
    def test_back_returns_to_previous_options_step(self):
        players = some_players(2)
        MockGame().having_assassins(players)
        exports = {e.display_name: e for e in PLUGINS["CorePlugin"].get_all_exports()}
        flow = Flow(exports["Assassin -> Update"])
        first = flow.current_screen()
        assert first["stage"] == "options" and not first["can_back"]
        second = flow.submit({"c0": 0})
        assert second["stage"] == "form" and second["can_back"]
        assert flow.back()["stage"] == "options"
        assert flow.params == []


class TestPromptsAndJobs:
    def test_prompts_are_forwarded_to_the_browser(self):
        runner = JobRunner()
        old = prompts.get_prompt_handler()
        prompts.set_prompt_handler(GuiPromptHandler(runner))
        try:
            job = runner.start("test", lambda: (prompts.prompt_text("Name?"), prompts.prompt_confirm("Sure?")))
            snap = job.snapshot(wait=5)
            for _ in range(50):
                if snap["status"] == "prompt":
                    break
                snap = job.snapshot(wait=0.1)
            assert snap["prompt"]["kind"] == "text" and snap["prompt"]["message"] == "Name?"
            assert job.answer(snap["prompt"]["id"], "Ben")
            for _ in range(50):
                snap = job.snapshot(wait=0.1)
                if snap["status"] == "prompt":
                    break
            assert snap["prompt"]["kind"] == "confirm"
            job.answer(snap["prompt"]["id"], None)  # cancelled
            runner.worker_thread.join(5)
            assert tuple(job.snapshot()["result"]) == ("Ben", None)
        finally:
            prompts.set_prompt_handler(old)

    def test_errors_are_reported_not_raised(self):
        runner = JobRunner()
        job = runner.start("boom", lambda: 1 / 0)
        runner.worker_thread.join(5)
        snap = job.snapshot()
        assert snap["status"] == "error" and "ZeroDivisionError" in snap["error"]["message"]
        assert runner.current is None  # ready for the next job


class TestServer:
    @pytest.fixture
    def server(self):
        server = GuiServer(("127.0.0.1", 0), GuiSession(JobRunner()), "secret-token")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield server
        server.shutdown()
        server.server_close()

    @staticmethod
    def request(server, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers or {})
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, data

    def test_serves_the_page(self, server):
        status, body = self.request(server, "GET", "/")
        assert status == 200 and b"app.js" in body
        assert self.request(server, "GET", "/static/app.js")[0] == 200
        assert self.request(server, "GET", "/static/../codec.py")[0] == 404

    def test_api_requires_token_and_local_host(self, server):
        assert self.request(server, "POST", "/api/info", {})[0] == 403
        status, body = self.request(server, "POST", "/api/info", {}, {"X-AU2-Token": "secret-token"})
        assert status == 200 and "database" in json.loads(body)
        assert self.request(server, "POST", "/api/info", {},
                            {"X-AU2-Token": "secret-token", "Host": "evil.example:80"})[0] == 403


class ScriptedPrompts:
    """A prompt handler that replays canned answers, recording the questions asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def _next(self, kind, message):
        self.asked.append((kind, message))
        return self.answers.pop(0)

    def text(self, message, default=""):
        return self._next("text", message)

    def password(self, message):
        return self._next("password", message)

    def confirm(self, message, default=False):
        return self._next("confirm", message)

    def choose(self, message, choices, default=None):
        return self._next("choose", message)


class TestSRCFLogin:
    """SRCFPlugin asks for its login through AU2.plugins.util.prompts, so it works in any frontend."""

    @pytest.fixture
    def srcf(self, monkeypatch):
        plugin = AVAILABLE_PLUGINS["SRCFPlugin"]
        was_enabled, was_logged_in = plugin.enabled, plugin.logged_in
        plugin.enabled, plugin.logged_in = True, False
        attempts = []
        monkeypatch.setattr(plugin, "_execute_login",
                            lambda user, pw: attempts.append((user, pw)) or pw == "right")
        old = prompts.get_prompt_handler()
        yield plugin, attempts
        prompts.set_prompt_handler(old)
        plugin.enabled, plugin.logged_in = was_enabled, was_logged_in

    def test_retry_then_success(self, srcf):
        plugin, attempts = srcf
        prompts.set_prompt_handler(ScriptedPrompts("me", "wrong", True, "me", "right"))
        assert plugin.exports  # logged in: real exports returned
        assert attempts == [("me", "wrong"), ("me", "right")]
        assert plugin.logged_in and plugin.enabled

    def test_cancelling_password_goes_back_to_username(self, srcf):
        plugin, attempts = srcf
        prompts.set_prompt_handler(ScriptedPrompts("me", None, "me2", "right"))
        assert plugin.exports
        assert attempts == [("me2", "right")]

    def test_cancelling_username_disables_plugin(self, srcf):
        plugin, attempts = srcf
        prompts.set_prompt_handler(ScriptedPrompts(None))
        assert plugin.exports == []
        assert not plugin.enabled and attempts == []

    def test_declining_retry_disables_plugin(self, srcf):
        plugin, attempts = srcf
        prompts.set_prompt_handler(ScriptedPrompts("me", "wrong", False))
        assert plugin.exports == []
        assert not plugin.enabled
