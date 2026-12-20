"""
Backend side of the GUI: runs AU2's plugins exactly as the CLI's main loop does, but driven by browser requests.

* Every call into the backend runs as a `Job` on a worker thread, one at a time (AU2's databases are global state).
  While a job runs, anything printed is captured into the job's log and streamed to the browser, and any synchronous
  prompt (see `AU2.plugins.util.prompts`) is forwarded to the browser and the job waits for the answer.
* A `Flow` is one run of an `Export`: its options steps, then its `ask` form, then its `answer`.
"""
import io
import itertools
import re
import sys
import threading
import traceback
from typing import Any, Callable, Dict, List, Optional, Sequence

from AU2.database import save_all_databases
from AU2.database.model.database_utils import refresh_databases
from AU2.html_components.component_utils import prepare_components
from AU2.html_components.SimpleComponents.InputWithDropDown import InputWithDropDown
from AU2.plugins.AbstractPlugin import Export
from AU2.plugins.util.prompts import set_prompt_handler
from AU2.frontends.gui.codec import FormCodec, FormErrors

OPTIONS_IDENTIFIER = "options"


class Cancelled(Exception):
    pass


class Job:
    _ids = itertools.count(1)

    def __init__(self, description: str):
        self.id = str(next(self._ids))
        self.description = description
        self.status = "running"  # running | prompt | done | error
        self.log: List[str] = []
        self._partial = ""
        self.prompt: Optional[dict] = None
        self.result: Any = None
        self.error: Optional[dict] = None
        self.cond = threading.Condition()
        self._prompt_answer: Any = None
        self._prompt_ids = itertools.count(1)

    # --- called from the worker thread
    def write(self, text: str):
        with self.cond:
            self._partial += text
            *lines, self._partial = self._partial.split("\n")
            self.log.extend(lines)
            if lines:
                self.cond.notify_all()

    def flush_partial(self):
        with self.cond:
            if self._partial:
                self.log.append(self._partial)
                self._partial = ""

    def ask(self, prompt: dict) -> Any:
        """Blocks the worker thread until the browser answers the prompt. Returns None if cancelled."""
        with self.cond:
            self.flush_partial()
            prompt = dict(prompt, id=str(next(self._prompt_ids)))
            self.prompt = prompt
            self.status = "prompt"
            self._prompt_answer = None
            self.cond.notify_all()
            while self.prompt is not None and self.prompt["id"] == prompt["id"]:
                self.cond.wait()
            return self._prompt_answer

    def finish(self, result: Any = None, error: Optional[dict] = None):
        with self.cond:
            self.flush_partial()
            self.result, self.error = result, error
            self.status = "error" if error else "done"
            self.cond.notify_all()

    # --- called from HTTP threads
    def answer(self, prompt_id: str, value: Any) -> bool:
        with self.cond:
            if self.prompt is None or self.prompt["id"] != prompt_id:
                return False
            self._prompt_answer = value
            self.prompt = None
            self.status = "running"
            self.cond.notify_all()
            return True

    def snapshot(self, since: int = 0, wait: float = 0.0) -> dict:
        with self.cond:
            if wait > 0 and self.status == "running" and len(self.log) <= since:
                self.cond.wait(timeout=wait)
            out = {"job": self.id, "status": self.status, "log": self.log[since:], "log_end": len(self.log)}
            if self.status == "prompt":
                out["prompt"] = self.prompt
            elif self.status == "done":
                out["result"] = self.result
            elif self.status == "error":
                out["error"] = self.error
            return out


class _CapturingStream(io.TextIOBase):
    """Replaces sys.stdout: forwards everything to the real stream and copies it into the running job's log."""

    def __init__(self, runner: "JobRunner", real):
        self.runner = runner
        self.real = real

    def writable(self):
        return True

    def write(self, text):
        try:
            self.real.write(text)
        except Exception:
            pass
        job = self.runner.current
        if job is not None and threading.current_thread() is self.runner.worker_thread:
            job.write(text)
        return len(text)

    def flush(self):
        try:
            self.real.flush()
        except Exception:
            pass


class GuiPromptHandler:
    """Implements `AU2.plugins.util.prompts.PromptHandler` by asking the browser."""

    def __init__(self, runner: "JobRunner"):
        self.runner = runner

    def _ask(self, **prompt):
        job = self.runner.current
        if job is None or threading.current_thread() is not self.runner.worker_thread:
            raise RuntimeError("A prompt was requested outside of a GUI job.")
        return job.ask(prompt)

    def text(self, message, default=""):
        return self._ask(kind="text", message=message, default=default)

    def password(self, message):
        return self._ask(kind="password", message=message)

    def confirm(self, message, default=False):
        a = self._ask(kind="confirm", message=message, default=bool(default))
        return None if a is None else bool(a)

    def choose(self, message, choices, default=None):
        choices = [str(c) for c in choices]
        a = self._ask(kind="choose", message=message, choices=choices, default=default)
        return a if a in choices else None


class Busy(Exception):
    pass


class JobRunner:
    """Runs at most one backend job at a time, on its own thread."""

    def __init__(self, crash_reporter: Callable[[BaseException], Optional[str]] = None):
        self.current: Optional[Job] = None
        self.worker_thread: Optional[threading.Thread] = None
        self.jobs: Dict[str, Job] = {}
        self.lock = threading.Lock()
        self.crash_reporter = crash_reporter

    def install(self):
        """Hooks stdout and prompts into this runner. Call once at start-up."""
        sys.stdout = _CapturingStream(self, sys.stdout)
        set_prompt_handler(GuiPromptHandler(self))

    def start(self, description: str, fn: Callable[[], Any]) -> Job:
        with self.lock:
            if self.current is not None:
                raise Busy(f"AU2 is still busy with: {self.current.description}")
            job = Job(description)
            self.jobs = {k: j for k, j in self.jobs.items() if j.status in ("running", "prompt")}
            self.jobs[job.id] = job
            self.current = job

            def run():
                try:
                    result = fn()
                except BaseException as e:  # noqa -- report *everything* rather than silently killing the thread
                    error = {"message": f"{type(e).__name__}: {e}",
                             "traceback": "".join(traceback.format_exception(type(e), e, e.__traceback__))}
                    try:
                        # anything half-done in memory is discarded: the databases on disk are untouched
                        refresh_databases()
                    except Exception as refresh_error:
                        error["traceback"] += f"\nAlso failed to reload databases: {refresh_error!r}"
                    if self.crash_reporter is not None:
                        try:
                            error["crash_report"] = self.crash_reporter(e)
                        except Exception:
                            pass
                    with self.lock:
                        self.current = None
                    job.finish(error=error)
                else:
                    with self.lock:
                        self.current = None
                    job.finish(result=result)

            self.worker_thread = threading.Thread(target=run, name=f"au2-job-{job.id}", daemon=True)
            self.worker_thread.start()
            return job

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)


class Flow:
    """
    One run of an Export, mirroring `inquirer_cli.main`:
    each options function in turn (a list -> pick one, a component -> fill it in), then the `ask` form, then `answer`.
    """
    _ids = itertools.count(1)

    def __init__(self, export: Export):
        self.id = str(next(self._ids))
        self.export = export
        self.params: List[Any] = []
        self.kwargs: Dict[str, Any] = {}
        self.history: List[tuple] = []  # (params, kwargs) before each completed options step
        self.step = 0
        self.stage = "options"
        self.fallback = False
        self.codec: Optional[FormCodec] = None
        self.finished = False

    def _screen(self, stage: str, fields: List[dict], **extra) -> dict:
        total = len(self.export.options_functions)
        return {"flow": self.id, "title": self.export.display_name, "stage": stage, "fields": fields,
                "step": self.step, "steps": total + 1, "can_back": self.step > 0 and stage != "result", **extra}

    def current_screen(self) -> dict:
        functions = self.export.options_functions
        if self.step < len(functions):
            self.stage = "options"
            options = functions[self.step](*self.params)
            self.fallback = isinstance(options, list)
            if self.fallback:
                component = InputWithDropDown(identifier=OPTIONS_IDENTIFIER, title="Choose an option",
                                              options=options)
            else:
                component = options
            self.codec = FormCodec([component])
            return self._screen("options", self.codec.specs(), submit="Next", empty=self.fallback and not options)
        self.stage = "form"
        components = prepare_components(self.export.ask(*self.params, **self.kwargs))
        self.codec = FormCodec(components)
        return self._screen("form", self.codec.specs(), submit="Submit")

    def submit(self, values: Dict[str, Any]) -> dict:
        if self.finished:
            raise RuntimeError("This action has already been completed. Start it again from the menu.")
        try:
            response = self.codec.decode(values)
        except FormErrors as e:
            return {"flow": self.id, "errors": e.as_dict()}

        if self.stage == "options":
            self.history.append((list(self.params), dict(self.kwargs)))
            if self.fallback:
                self.params.append(response[OPTIONS_IDENTIFIER])
            else:
                self.kwargs.update(response)
            self.step += 1
            return self.current_screen()

        results = self.export.answer(response) or []
        print("Saving databases...")
        save_all_databases()
        self.finished = True
        result_specs = FormCodec(prepare_components(list(results))).specs()
        return self._screen("result", result_specs, submit="Done")

    def back(self) -> dict:
        if self.step == 0 or self.finished:
            return self.current_screen()
        self.params, self.kwargs = self.history.pop()
        self.step -= 1
        return self.current_screen()


class GuiSession:
    """All state for the (single-user) GUI: the menu, open flows and the job runner."""

    def __init__(self, runner: JobRunner):
        self.runner = runner
        self.flows: Dict[str, Flow] = {}
        self.exports: List[Export] = []

    # each public method below returns a Job; its work runs on the worker thread

    def menu(self) -> Job:
        return self.runner.start("Loading menu", self._menu)

    def _menu(self) -> dict:
        from AU2.plugins.CorePlugin import PLUGINS
        core = PLUGINS["CorePlugin"]
        self.exports = core.get_all_exports()
        owner: Dict[int, str] = {}
        for p in PLUGINS:
            try:
                for e in p.exports:
                    owner.setdefault(id(e), p.identifier)
            except Exception:
                continue
        items = []
        for i, e in enumerate(self.exports):
            plugin = owner.get(id(e), "CorePlugin").removesuffix("Plugin")
            group = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", plugin)  # "CityWatch" -> "City Watch"
            items.append({"index": i, "name": e.display_name, "identifier": e.identifier, "plugin": group})
        return {"items": items}

    def open(self, index: int, name: str) -> Job:
        def run():
            if not 0 <= index < len(self.exports) or self.exports[index].display_name != name:
                raise RuntimeError("The menu is out of date. It has been reloaded; please choose again.")
            flow = Flow(self.exports[index])
            self.flows = {k: f for k, f in self.flows.items() if not f.finished}
            self.flows[flow.id] = flow
            return flow.current_screen()
        return self.runner.start(f"Opening {name}", run)

    def _flow(self, flow_id: str) -> Flow:
        flow = self.flows.get(flow_id)
        if flow is None:
            raise KeyError("This action is no longer open. Start it again from the menu.")
        return flow

    def submit(self, flow_id: str, values: Dict[str, Any]) -> Job:
        flow = self._flow(flow_id)
        return self.runner.start(flow.export.display_name, lambda: flow.submit(values))

    def back(self, flow_id: str) -> Job:
        flow = self._flow(flow_id)
        return self.runner.start(flow.export.display_name, flow.back)

    def close(self, flow_id: str):
        self.flows.pop(flow_id, None)
