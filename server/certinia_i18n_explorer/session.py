"""One exploration run: the tools, their budget accounting, the trajectory and the outputs.

Every tool call goes through Session.call, which serialises calls (the browser has one
page), counts them against the budget, records them in trajectory.jsonl, and appends
the budget line to the result.

Once a limit reaches 100% the run winds down: report_finding (up to GRACE_REPORTS more)
and finish are accepted, every other tool is refused with the exhausted message. The
server cannot stop the agent, so findings.json and report.md are rewritten after every
recorded finding: a run that ends without finish (turn limit, rate limit, interrupted)
keeps everything reported so far, with status "incomplete".
"""

import asyncio
import base64
import concurrent.futures
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio

from . import coverage, report_md, sf_rest
from .browser import BrowserSession, Refused, SetupError, Target, ToolError, origin_of, redact
from .budget import Budget, Limits
from .findings import (FINISH_LISTS, SCHEMA_VERSION, FindingStore, finish_lists, finish_schemas, report_schema,
                       validate_document, write_json)
from .passes import TOTAL_PASSES, Checkpoint, PassError, Passes, browser_locale, lang_matches
from .sf_auth import Role
from .texts import Texts
from .usecases import UseCase

READ_PAGE_CAP = 16000  # 12,000 cut the notes dialog over a filled grid (13,433), run 20261208-115134
# After a limit reaches 100%, unreported findings must not be lost: report_finding is
# still accepted this many more times, and finish once; every other tool is refused.
GRACE_REPORTS = 25
ADJUST_TIMEOUT_S = 180  # the page reload and settle, plus 60 s for each Approved timecard

TOOL_NAMES = ("navigate", "read_page", "screenshot", "click", "fill", "select", "press",
              "inspect", "page_info", "checkpoint", "next_pass", "report_finding", "finish")

_TARGET = {
    "type": "object",
    "properties": {
        "testid": {"type": "string"},
        "role": {"type": "string"},
        "name": {"type": "string"},
        "index": {"type": "integer", "minimum": 0},
        "row": {"type": "string"},
        "column": {"type": "string"},
    },
}


def _strip_descriptions(node: Any) -> Any:
    """The agent learns the fields from its instructions, not from schema descriptions."""
    if isinstance(node, dict):
        return {k: _strip_descriptions(v) for k, v in node.items() if k != "description"}
    if isinstance(node, list):
        return [_strip_descriptions(v) for v in node]
    return node


def input_schemas(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """JSON input schemas of the run tools. report_finding's fields come from the findings schema."""
    report = report_schema(schema)
    obj = lambda props, req=(): {"type": "object", "properties": props, "required": list(req)}  # noqa: E731
    return {
        "navigate": obj({"url": {"type": "string"}}, ["url"]),
        "read_page": obj({}),
        "screenshot": obj({"full_page": {"type": "boolean", "default": False}}),
        "click": obj({"target": _TARGET}, ["target"]),
        "fill": obj({"target": _TARGET, "value": {"type": "string"},
                     "values": {"type": "object", "additionalProperties": {"type": "string"}}}, ["target"]),
        "select": obj({"target": _TARGET, "value": {"type": "string"}}, ["target", "value"]),
        "press": obj({"key": {"type": "string"}, "target": _TARGET}, ["key"]),
        "inspect": obj({"target": _TARGET}, ["target"]),
        "page_info": obj({}),
        "checkpoint": obj({"name": {"type": "string"}}, ["name"]),
        "next_pass": obj({}),
        "report_finding": obj(_strip_descriptions(report["properties"]), report["required"]),
        "finish": obj({"summary": {"type": "string"}, **_strip_descriptions(finish_schemas(schema))},
                      ["summary", *FINISH_LISTS]),
    }


def _now() -> datetime:
    return datetime.now().astimezone()


def _text(s: str) -> dict[str, Any]:
    return {"type": "text", "text": s}


def _append_line(blocks: list[dict[str, Any]], line: str) -> None:
    for block in reversed(blocks):
        if block["type"] == "text":
            block["text"] += "\n\n" + line
            return
    blocks.append(_text(line))


@dataclass
class RunInfo:
    run_id: str
    base_url: str  # the org's home page
    plugin_version: str
    preset: str
    model_configured: str
    effort_configured: str
    run_dir: Path
    display_dir: str  # how the run folder is shown to the agent and the user
    role: str | None = None  # the role of the run config the run runs as
    usecase: UseCase | None = None  # the run's use case (start_run --usecase)


async def _in_thread(step):
    """A blocking sf step (a language write, the cleanup) in a thread that a cancellation never leaves running:
    a cancelled caller waits for the thread, then the cancellation goes on. Otherwise the restore that follows
    every way out of a run could run first and the thread's write land after it."""
    work = asyncio.ensure_future(asyncio.to_thread(step))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        with anyio.CancelScope(shield=True):
            await asyncio.wait([work])
        if not work.cancelled():
            work.exception()  # retrieved: the cancellation is what goes on
        raise


@dataclass
class Session:
    info: RunInfo
    texts: Texts
    limits: Limits
    browser: BrowserSession
    schema: dict[str, Any]
    events: list[dict[str, Any]] = field(default_factory=list)
    passes: Passes | None = None  # a Salesforce run with --lang: the EN pass, then the target language
    rest: sf_rest.Connector | None = None  # the run's REST connector: its tokens are redacted from every output
    prefetch_roles: tuple[Role, ...] = ()  # the roles whose tokens are fetched while the browser starts

    def __post_init__(self) -> None:
        self.browser.scrub = self._redact
        self.budget = Budget(self.limits)
        self.started_at = _now()
        self.lock = asyncio.Lock()
        self.grace_reports = 0
        self.finished = False
        self.finished_after_limit = False
        self.closed = False
        self.summary: str | None = None
        self.finish_lists: dict[str, Any] = {}  # skipped_steps and deleted_rows, each only if finish gave a valid one
        self.observed: dict[str, Any] | None = None  # set by record_agent, after the agent stops
        self.browser_info: dict[str, Any] | None = None  # set once the browser has started
        self.finished_at: datetime | None = None
        self.screenshots: list[dict[str, Any]] = []
        self.path_events: list[tuple[int, str, int | None]] = []  # (seq, page path, pass) after each browser call
        self.last_lang: str | None = None
        self.store = FindingStore(self.schema, self.texts, self._evidence_for, self._pass_context)
        self.run_dir = self.info.run_dir
        (self.run_dir / "screenshots").mkdir(parents=True, exist_ok=True)
        self.trajectory_file = self.run_dir / "trajectory.jsonl"
        self._impl = {
            "navigate": self._navigate, "read_page": self._read_page, "screenshot": self._screenshot,
            "click": self._click, "fill": self._fill, "select": self._select, "press": self._press,
            "inspect": self._inspect, "page_info": self._page_info,
            "checkpoint": self._checkpoint, "next_pass": self._next_pass,
            "report_finding": self._report_finding, "finish": self._finish,
        }
        assert tuple(self._impl) == TOOL_NAMES

    # -- lifecycle -------------------------------------------------------------
    async def start(self, arguments: str) -> str:
        """Open the browser on the org's home page, as the role. Returns start_run's result.
        Raises SetupError if the browser or the org does not open."""
        async with self.lock:
            started = time.monotonic()
            event: dict[str, Any] = {"seq": 0, "ts": _now().isoformat(), "tool": "start_run",
                                     "args": {"arguments": arguments}}
            timing: dict[str, Any] = {}
            await self._start_browser_and_tokens(timing)
            self.browser_info = self.browser.info()
            event["browser"] = self.browser_info
            event["browser_locale"] = self.browser.locale  # navigator.language and Accept-Language
            if self.passes is not None:  # pass 1: save the language, clean the week, set en_US:en_CA
                self._wire_adjust()
                began = time.monotonic()
                record = await self._pass_step(self.passes.begin)
                timing["cleanup_s"] = round(time.monotonic() - began, 3)
                record.browser_locale = self.browser.locale
                event["cleanup"] = self._cleanup_event(record)
                if getattr(self.browser, "adjust_requests", None):
                    event["adjust_requests"] = list(self.browser.adjust_requests)
            final, title = await self.browser.open_org()
            opened = self.texts.msg("opened_org", url=final, role=self.info.role, title=title)
            timing["language_check_s"] = None
            if self.passes is not None:
                timing["language_check_s"] = await self._check_language(self.passes.current.pair)
                opened += "\n" + self.texts.msg("pass_1_started", total=TOTAL_PASSES, lang=record.pair,
                                                **self._cleanup_counts(record))
            notes, extra = await self._browser_notes()
            if notes:
                opened += "\n" + "\n".join(notes)
            event.update(extra)
            event.update(self._pass_fields())
            timing["opens"] = self._take_open_timings()
            event["timing"] = {"browser_start_s": timing.get("browser_start_s"), "tokens_s": timing.get("tokens_s"),
                               "cleanup_s": timing.get("cleanup_s"), "opens": timing["opens"],
                               "language_check_s": timing["language_check_s"]}
            state = await self._record_state(0)
            lim = self.limits
            text = self.texts.msg("run_started", base_url=self.info.base_url, origin=self.browser.origin,
                                  output=self.info.display_dir, calls=lim.max_tool_calls, shots=lim.max_screenshots,
                                  minutes=f"{lim.max_minutes:g}", opened=opened)
            if self.info.usecase is not None:
                text += "\n\n" + self._usecase_text()
            text = self._redact(text)
            event.update({"result": text, "elapsed_s": round(time.monotonic() - started, 3),
                          "budget": self.budget.snapshot()})
            self._add_state(event, state)
            self._log(event)
            self.write_outputs()
            return text

    async def _start_browser_and_tokens(self, timing: dict[str, Any]) -> None:
        """Start the browser while the tokens of the run's roles are fetched (the sf CLI, in a thread). The
        thread is always joined; the browser's error is raised first, then the prefetch's. `timing` gets
        browser_start_s and tokens_s (they overlap: do not add them)."""
        async def timed(key: str, call):
            began = time.monotonic()
            try:
                return await call
            finally:
                timing[key] = round(time.monotonic() - began, 3)

        if self.rest is None or not self.prefetch_roles:
            await timed("browser_start_s", self.browser.start())
            return
        # a task, shielded below: cancelling this start must not let the thread (and its sf CLI calls) outlive it
        tokens = asyncio.ensure_future(timed("tokens_s", asyncio.to_thread(self.rest.prefetch, self.prefetch_roles)))
        try:
            browser_result, tokens_result = await asyncio.gather(
                timed("browser_start_s", self.browser.start()), asyncio.shield(tokens), return_exceptions=True)
        except BaseException:  # cancelled: wait for the thread, then let the cancellation through
            with anyio.CancelScope(shield=True):
                await asyncio.wait([tokens])
            if not tokens.cancelled():
                tokens.exception()  # retrieved: nobody else will look at it
            raise
        for outcome in (browser_result, tokens_result):
            if isinstance(outcome, BaseException):
                raise outcome

    def _take_open_timings(self) -> list[dict[str, float]]:
        """The frontdoor/load times of the org openings since the last call (the adjust's ones too)."""
        timings = getattr(self.browser, "open_timings", None)
        if not timings:
            return []
        taken = list(timings)
        timings.clear()
        return taken

    async def record_observed(self, observed: dict[str, Any]) -> None:
        async with self.lock:
            previous, self.observed = self.observed, observed
            try:
                self.write_outputs()
            except Exception:
                self.observed = previous
                raise

    async def close(self) -> None:
        """Close the browser and write the final outputs (status incomplete unless finished)."""
        if self.closed:
            return
        self.closed = True
        try:
            await self.browser.close()
        finally:
            await self._restore_language()  # every way out of a run ends here
            self.write_outputs()

    # -- the single entry point for every tool call -------------------------
    async def call(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        args = args or {}
        async with self.lock:
            started = time.monotonic()
            self.budget.check_exhausted()  # time runs out between calls too
            self.budget.tool_calls += 1
            seq = self.budget.tool_calls
            event: dict[str, Any] = {"seq": seq, "ts": _now().isoformat(), "tool": name, "args": args}
            page = self.browser.page
            if page is not None and page.url.startswith("http"):
                event["path_before"] = urlsplit(page.url).path
                event["lang_before"] = self.last_lang
            is_error = False
            extra: dict[str, Any] = {}
            # after a limit reached 100%: only report_finding (up to GRACE_REPORTS) and finish
            winding_down = self.budget.exhausted is not None
            accepted = not self.finished and (not winding_down or name == "finish" or (
                name == "report_finding" and self.grace_reports < GRACE_REPORTS))
            if not accepted:
                if self.finished:
                    blocks = [_text(self.texts.msg("finished"))]
                elif name == "report_finding":
                    blocks = [_text(self.texts.msg("reports_used_up"))]
                else:
                    blocks = []
                event["after_stop" if self.finished else "refused_after_limit"] = True
            else:
                if winding_down:
                    event["after_limit"] = True
                try:
                    blocks, extra = await self._impl[name](args, seq)
                except ToolError as exc:
                    blocks, is_error = [_text(str(exc))], not isinstance(exc, Refused)
                except Exception as exc:  # a tool must never crash the run
                    blocks, is_error = [_text(self.texts.msg("error", message=self._redact(str(exc))[:300]))], True
                if winding_down and name == "report_finding":
                    self.grace_reports += 1
            browser_call = accepted and name not in ("report_finding", "finish")
            if browser_call:
                notes, more = await self._browser_notes()
                if notes:
                    _append_line(blocks, "\n".join(notes))
                extra.update(more)
            state = await self._record_state(seq) if browser_call else {}

            exhausted = self.budget.check_exhausted()
            line = self._budget_line()
            if exhausted:
                line += "\n" + self.texts.msg("exhausted", limit=self._limit_name(exhausted))
            elif (wrap := self.budget.wrap_up_limit()):
                line += "\n" + self.texts.msg("wrap_up", limit=self._limit_name(wrap))
                self.budget.record_wrap_up(wrap)
            if not self.finished or name != "finish":
                _append_line(blocks, line)
            for block in blocks:
                if block["type"] == "text":
                    block["text"] = self._redact(block["text"])

            result_text = "\n".join(b["text"] for b in blocks if b["type"] == "text")
            event.update({
                "result_chars": len(result_text),
                "result": result_text,
                "is_error": is_error,
                "elapsed_s": round(time.monotonic() - started, 3),
                "budget": self.budget.snapshot(),
                **self._pass_fields(),
                **extra,
            })
            self._add_state(event, state)
            self._log(event)
            if accepted and (name == "finish" or extra.get("finding_event") == "recorded"):
                self.write_outputs()
        if accepted and name == "finish":
            await self.close()
        result: dict[str, Any] = {"content": blocks}
        if is_error:
            result["is_error"] = True
        return result

    # -- outputs -------------------------------------------------------------
    def status(self) -> str:
        if not self.finished:
            return "incomplete"
        return "budget_exhausted" if self.finished_after_limit else "completed"

    def document(self) -> dict[str, Any]:
        end = self.finished_at or _now()
        used = self.budget.snapshot()
        run = {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.info.run_id,
            "plugin_version": self.info.plugin_version,
            "preset": self.info.preset,
            "model_configured": self.info.model_configured,
            "effort_configured": self.info.effort_configured,
            "base_url": self.info.base_url,
            "typed_origin": origin_of(self.info.base_url),  # the org's My Domain
            "effective_origin": self.browser.origin,  # the Lightning app, where the run works
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_s": round((end - self.started_at).total_seconds(), 1),
            "status": self.status(),
            "limits": self.limits.as_dict(),
            "budget_used": {"tool_calls": used["tool_calls"], "screenshots": used["screenshots"],
                            "minutes": used["minutes"], "exhausted": used["exhausted"],
                            "wrap_up": self.budget.wrap_up},
            "finish_summary": self.summary,
            **self.finish_lists,
            "observed": self.observed,
            "browser": self.browser_info,
        }
        if self.info.usecase is not None:
            run["usecase"] = {"id": self.info.usecase.id, "title": self.info.usecase.title}
        if self.passes is not None:
            run.update(self.passes.document())
        return {"run": run, "findings": list(self.store.findings)}

    def write_outputs(self) -> None:
        """findings.json and report.md, with every login URL and known secret redacted (like the trajectory)."""
        document = self._redacted(self.document())
        validate_document(document, self.schema)
        write_json(self.run_dir / "findings.json", document)
        report = self._redact(report_md.render(document, coverage.build(self.events)))
        tmp = self.run_dir / "report.md.tmp"
        tmp.write_text(report, encoding="utf-8", newline="\n")
        tmp.replace(self.run_dir / "report.md")

    def _redact(self, text: str) -> str:
        """The browser's redaction (login URLs and their tokens), then every API token of the run."""
        known = {*(self.rest.secrets() if self.rest else ()), *(self.passes.secrets() if self.passes else ())}
        secrets = sorted(known, key=len, reverse=True)  # a token may prefix another
        return redact(self.browser.redact(text), tuple(secrets))

    def _redacted(self, node: Any) -> Any:
        """Every string in a JSON value, redacted, keys too (a transcript's model names are keys)."""
        if isinstance(node, str):
            return self._redact(node)
        if isinstance(node, dict):
            return {self._redact(k): self._redacted(v) for k, v in node.items()}
        if isinstance(node, list):
            return [self._redacted(v) for v in node]
        return node

    def _log(self, event: dict[str, Any]) -> None:
        line = self._redact(json.dumps(event, ensure_ascii=False))
        self.events.append(json.loads(line))
        with self.trajectory_file.open("a", encoding="utf-8", newline="\n") as out:
            out.write(line + "\n")

    def _usecase_text(self) -> str:
        u = self.info.usecase
        return self.texts.msg("usecase", id=u.id, title=u.title, role=u.role, body=u.body)

    # -- the passes (a Salesforce run with --lang) ----------------------------
    def _pass_fields(self) -> dict[str, Any]:
        record = self.passes.current if self.passes else None
        if record is None:
            return {}
        fields: dict[str, Any] = {"pass": record.number, "pass_lang": str(record.pair)}
        if record.browser_locale:
            fields["browser_locale"] = record.browser_locale
        return fields

    def _pass_number(self) -> int | None:
        record = self.passes.current if self.passes else None
        return record.number if record else None

    def _pass_context(self) -> dict[str, Any] | None:
        record = self.passes.current if self.passes else None
        if record is None:
            return None
        return {"pass": record.number, "pass_lang": str(record.pair), "checkpoints": list(record.checkpoints),
                "english_checkpoints": list(self.passes.records[0].checkpoints)}

    @staticmethod
    def _cleanup_event(record) -> dict[str, Any]:
        return {"pass": record.number, "deleted": record.deleted, "rejected": record.rejected,
                "adjusted": record.adjusted, "canceled": record.canceled}

    @staticmethod
    def _cleanup_counts(record) -> dict[str, int]:
        return {"deleted": len(record.deleted), "rejected": len(record.rejected),
                "adjusted": len(record.adjusted), "canceled": len(record.canceled)}

    def _wire_adjust(self) -> None:
        """Give the passes the browser's Adjust. It runs in the sf thread (`_pass_step`), so it hands the
        coroutine to the event loop and waits; the coroutine must not take `self.lock`, which the caller
        holds."""
        loop = asyncio.get_running_loop()
        browser = self.browser

        async def adjust_in_browser(ids: list[str]) -> list[str]:
            await browser.open_org()  # the home page on the current week; the Time Entry tab
            return await browser.adjust_approved(ids)

        def adjust(ids: list[str]) -> list[str]:
            future = asyncio.run_coroutine_threadsafe(adjust_in_browser(ids), loop)
            try:
                return future.result(timeout=ADJUST_TIMEOUT_S + 60 * len(ids))
            except concurrent.futures.TimeoutError:
                future.cancel()
                raise PassError("adjusting the Approved timecards in the browser took too long") from None
            except (ToolError, SetupError) as exc:
                raise PassError(str(exc)) from None

        if hasattr(browser, "adjust_requests"):
            browser.adjust_requests.clear()  # this pass's POSTs only
        self.passes.adjust = adjust

    async def _pass_step(self, step):
        """A blocking sf step (language, cleanup) in a thread. A PassError is a SetupError at the start."""
        try:
            return await _in_thread(step)
        except PassError as exc:
            raise SetupError(str(exc)) from None

    async def _check_language(self, pair) -> float:
        """The browser must show the pass's language: <html lang> of the page it opened. Returns the seconds it took."""
        began = time.monotonic()
        shown = (await self.browser.state()).get("lang")
        if not lang_matches(pair, shown):
            raise SetupError(self.texts.msg("language_not_shown", lang=pair, shown=shown or "none"))
        return round(time.monotonic() - began, 3)

    async def _restore_language(self) -> str:
        return await asyncio.to_thread(self.passes.restore) if self.passes else ""

    async def end_passes(self) -> None:
        """The agent stopped (finished, crashed, hit a turn limit): the language goes back now."""
        async with self.lock:
            await self._restore_language()
            self.write_outputs()

    # -- budget text ---------------------------------------------------------
    def _limit_name(self, key: str | None) -> str:
        return self.texts.messages["limit_names"].get(key or "", key or "")

    def _budget_line(self) -> str:
        b, lim = self.budget, self.limits
        return self.texts.msg(
            "budget_line", calls=b.tool_calls, max_calls=lim.max_tool_calls, shots=b.screenshots,
            max_shots=lim.max_screenshots, minutes=f"{b.minutes():.1f}", max_minutes=f"{lim.max_minutes:g}",
        )

    # -- what a Salesforce run adds to the result of each browser call -------
    async def _browser_notes(self) -> tuple[list[str], dict[str, Any]]:
        """The toasts the call raised, and a note if the page had not settled at the cap.
        Returns (lines for the result, fields for the trajectory)."""
        notes: list[str] = []
        extra: dict[str, Any] = {}
        for dialog in self.browser.native_dialogs:  # recorded in the trajectory by _add_state
            if dialog["type"] == "beforeunload":  # Chrome's own "Leave site?" text, never the application's
                notes.append(self.texts.msg("native_beforeunload"))
            else:
                notes.append(self.texts.msg("native_dialog", kind=dialog["type"],
                                            text=json.dumps(dialog["message"], ensure_ascii=False)))
        if toasts := await self.browser.take_toasts():
            extra["toasts"] = toasts
            for toast in toasts:
                text = " / ".join(json.dumps(t, ensure_ascii=False) for t in (toast["title"], toast["message"]) if t)
                notes.append(self.texts.msg("toast", kind=toast["kind"] or "toast", text=text))
        if settle := self.browser.take_settle():
            extra["settle"] = settle
            if not settle["settled"]:
                notes.append(self.texts.msg("not_settled", seconds=f"{self.browser.settle_cap_s:g}",
                                            waiting=", ".join(settle["waiting_for"])))
        return notes, extra

    # -- state recorded after each browser call ------------------------------
    async def _record_state(self, seq: int) -> dict[str, Any]:
        if self.browser.page is None:
            return {}
        state = await self.browser.state()
        path = state.get("path")
        if path:
            self.path_events.append((seq, path, self._pass_number()))
        self.last_lang = state.get("lang")
        return state

    def _add_state(self, event: dict[str, Any], state: dict[str, Any]) -> None:
        if state:
            event["url"] = state.get("url")
            event["path"] = state.get("path")
            event["lang"] = state.get("lang")
            event["dialog_open"] = state.get("dialog_open")
            event["dialogs"] = state.get("dialogs")
            event["dialog_titles"] = state.get("dialog_titles")
        if self.browser.blocked_navigations:
            event["blocked_navigations"] = list(self.browser.blocked_navigations)
            self.browser.blocked_navigations.clear()
        if self.browser.native_dialogs:
            event["native_dialogs"] = list(self.browser.native_dialogs)
            self.browser.native_dialogs.clear()

    def _evidence_for(self, seq: int, in_pass: int | None = None, checkpoint: str | None = None) -> list[str]:
        """The checkpoint's screenshot and trajectory entry, else the latest screenshot of the pass and the
        reporting call's own trajectory entry. In a run with passes, only those of `in_pass` (default: this pass).
        The page URL is no help here: Salesforce's pages share one, so it does not tell where a finding is."""
        current = in_pass if in_pass is not None else self._pass_number()
        if checkpoint is not None and current is not None:
            file = f"screenshots/checkpoint-p{current}-{checkpoint}.png"
            if shot := next((s for s in self.screenshots if s["file"] == file), None):
                return [shot["file"], f"trajectory.jsonl#seq={shot['seq']}"]
        evidence: list[str] = []
        if shot := next((s for s in reversed(self.screenshots) if s.get("pass") == current), None):
            evidence.append(shot["file"])
        evidence.append(f"trajectory.jsonl#seq={seq}")
        return evidence

    # -- tools -----------------------------------------------------------------
    def _action_text(self, template: str, result, **kw: Any) -> str:
        m = self.texts.messages
        text = self.texts.msg(template, url=result.url, nav=m["nav_navigated"] if result.navigated else m["nav_same"],
                              dialog=m["yes"] if result.dialog_open else m["no"], **kw)
        if result.redirected:
            text += "\n" + self.browser.redirected_text(result.redirected)
        if result.selection is not None:
            rows = ", ".join(json.dumps(r, ensure_ascii=False) for r in result.selection)
            text += "\n" + (self.texts.msg("selected_rows", count=len(result.selection), rows=rows)
                            if rows else self.texts.msg("selected_rows_none"))
        return text

    @staticmethod
    def _action_extra(result) -> dict[str, Any]:
        extra: dict[str, Any] = {"navigated": result.navigated}
        if result.submit:
            extra["submit"] = result.submit
        if result.popup:
            extra["popup"] = result.popup
        if result.redirected:
            extra["redirected"] = result.redirected
        if result.selection is not None:
            extra["selection"] = result.selection
        return extra

    async def _navigate(self, args, seq):
        final, status, title = await self.browser.navigate(str(args.get("url", "")))
        return [_text(self.texts.msg("navigated", url=final, status=status, title=title))], {}

    async def _read_page(self, args, seq):
        return [_text(await self.browser.read_page(READ_PAGE_CAP))], {}

    async def _screenshot(self, args, seq):
        full = bool(args.get("full_page", False))
        rel = f"screenshots/{seq:03d}.png"
        data, clipped = await self.browser.screenshot(full, self.run_dir / rel)
        self.budget.screenshots += 1
        path = (await self.browser.state()).get("path")
        self.screenshots.append({"seq": seq, "file": rel, "path": path, "full_page": full, "clipped": clipped,
                                 "pass": self._pass_number()})
        blocks = [
            {"type": "image", "data": base64.b64encode(data).decode("ascii"), "mimeType": "image/png"},
            _text(self.texts.msg("screenshot_saved", k=self.budget.screenshots, max=self.limits.max_screenshots)),
        ]
        return blocks, {"screenshot": rel, "full_page": full, "clipped": clipped, "image_bytes": len(data)}

    async def _click(self, args, seq):
        result = await self.browser.click(Target.from_args(args.get("target")))
        return [_text(self._action_text("clicked", result))], self._action_extra(result)

    async def _press(self, args, seq):
        key = str(args.get("key", ""))
        target = Target.from_args(args.get("target")) if args.get("target") else None
        result = await self.browser.press(key, target)
        return [_text(self._action_text("pressed", result, key=key))], self._action_extra(result)

    async def _fill(self, args, seq):
        raw = args.get("target")
        if "values" not in args and isinstance(raw, dict) and "values" in raw:
            # values put inside target (seen live): take it as the argument it was meant to be
            args = {**args, "values": raw["values"], "target": {k: v for k, v in raw.items() if k != "values"}}
        target = Target.from_args(args.get("target"))
        # by presence, so value: "" (clear a field) is still a value
        has_value, has_values = "value" in args, "values" in args
        if has_value == has_values:
            given = "both" if has_value else "neither"
            raise ToolError(self.texts.msg("fill_value_or_values", given=given))
        if has_values:
            return await self._fill_row(target, args["values"])
        if target.cell:
            asked = str(args.get("value", ""))
            done = await self.browser.fill_cell(target, asked)
            row = " · ".join(json.dumps(t, ensure_ascii=False) for t in done.row)
            # a number field can ignore what it does not accept (Bryntum kept 8.00 for "abc"): say so
            template = ("cell_not_accepted" if not done.accepted
                        else "filled_cell" if done.typed == asked else "filled_cell_other")
            text = self.texts.msg(template, target=target.describe(), asked=asked, typed=done.typed,
                                  value=done.cell, row=row)
            return [_text(text)], {"cell": {"asked": asked, "typed": done.typed, "accepted": done.accepted,
                                            "value": done.cell}}
        value = await self.browser.fill(target, str(args.get("value", "")))
        return [_text(self.texts.msg("filled", field=target.describe(), value=value))], {}

    async def _fill_row(self, target: Target, values: Any):
        """Several cells of one grid row in one call, in the given order. It stops after the first cell that is
        not accepted, that did not take the value as typed, or that raised a ToolError; the cells before it
        stay filled. A stop is a normal result, so the lines of the cells done are never lost."""
        if (not isinstance(values, dict) or not values or not all(isinstance(v, str) for v in values.values())
                or not target.row or target.column or target.testid or target.role):
            raise ToolError(self.texts.msg("fill_values_needs_row", target=target.describe()))
        quote = lambda t: json.dumps(t, ensure_ascii=False)  # noqa: E731
        lines: list[str] = []
        cells: list[dict[str, Any]] = []
        columns = list(values)
        row = ""
        stopped_at: str | None = None
        filled = 0
        for column in columns:
            asked = values[column]
            cell = Target(row=target.row, column=column, index=target.index)
            try:
                done = await self.browser.fill_cell(cell, asked)
            except ToolError as exc:
                lines.append(self.texts.msg("fill_row_cell_error", column=quote(column), message=exc))
                cells.append({"column": column, "asked": asked, "error": str(exc)})
                stopped_at = column
                break
            row = " · ".join(quote(t) for t in done.row)
            cells.append({"column": column, "asked": asked, "typed": done.typed, "accepted": done.accepted,
                          "value": done.cell})
            filled += done.accepted
            template = ("fill_row_cell_not_accepted" if not done.accepted
                        else "fill_row_cell_other" if done.typed != asked else "fill_row_cell")
            lines.append(self.texts.msg(template, column=quote(column), asked=quote(asked), typed=quote(done.typed),
                                        value=quote(done.cell)))
            if template != "fill_row_cell":
                stopped_at = column
                break
        head = self.texts.msg("fill_row_head", row=quote(target.row), done=filled, total=len(columns),
                              stopped=self.texts.msg("fill_row_stopped", column=quote(stopped_at)) if stopped_at else "")
        text = [head, *lines]
        extra: dict[str, Any] = {"cells": cells}
        if stopped_at is not None:
            rest = columns[columns.index(stopped_at) + 1:]
            if rest:
                text.append(self.texts.msg("fill_row_not_attempted", columns=", ".join(quote(c) for c in rest)))
            extra["stopped_at"] = stopped_at
        if row:
            text.append(self.texts.msg("fill_row_now", row=row))
        return [_text("\n".join(text))], extra

    async def _select(self, args, seq):
        label = await self.browser.select(Target.from_args(args.get("target")), str(args.get("value", "")))
        return [_text(self.texts.msg("selected", label=label))], {}

    async def _inspect(self, args, seq):
        return [_text(await self.browser.inspect(Target.from_args(args.get("target"))))], {}

    async def _page_info(self, args, seq):
        return [_text(await self.browser.page_info())], {}

    async def _checkpoint(self, args, seq):
        passes = self.passes
        if passes is None or passes.current is None:
            raise Refused(self.texts.msg("no_passes"))
        try:
            name = passes.check_name(args.get("name"))
        except PassError as exc:
            raise Refused(self.texts.msg("checkpoint_refused", message=exc)) from None
        record = passes.current
        # the file and pass 2's reference hold what the agent was shown: redacted
        text = self._redact(await self.browser.read_page(READ_PAGE_CAP))
        url = self._redact(self.browser.page.url)
        shot = f"screenshots/checkpoint-p{record.number}-{name}.png"
        # kept for the run's evidence; not returned to the agent, so not counted against its screenshots
        _, clipped = await self.browser.screenshot(False, self.run_dir / shot)
        self.screenshots.append({"seq": seq, "file": shot, "path": urlsplit(url).path, "full_page": False,
                                 "clipped": clipped, "pass": record.number})
        reference = passes.reference(name)  # pass 2: what the same state looked like in pass 1
        folder = self.run_dir / "checkpoints"
        folder.mkdir(exist_ok=True)
        (folder / f"p{record.number}-{name}.txt").write_text(f"{url}\n\n{text}\n", encoding="utf-8", newline="\n")
        record.checkpoints[name] = Checkpoint(name, url, text, shot)
        head = self.texts.msg("checkpoint_saved", name=name, n=record.number, total=TOTAL_PASSES,
                              lang=record.pair, url=url)
        # the current page first, exactly as read_page returns it (no second read); then pass 2's reference
        body = "\n" + text
        if record.number == 1:
            pass
        elif reference is None:
            body += "\n\n" + self.texts.msg("checkpoint_no_reference", name=name)
        else:
            body += "\n\n" + self.texts.msg("checkpoint_reference", name=name, lang=passes.records[0].pair,
                                             url=reference.url, text=reference.text)
        return [_text(head + body)], {"checkpoint": name}

    async def _next_pass(self, args, seq):
        passes = self.passes
        if passes is None or passes.current is None:
            raise Refused(self.texts.msg("no_passes"))
        previous = list(passes.current.checkpoints)
        self._wire_adjust()
        began = time.monotonic()
        try:
            record = await _in_thread(passes.next_pass)
        except PassError as exc:
            raise Refused(self.texts.msg("next_pass_refused", message=exc)) from None
        timing: dict[str, Any] = {"cleanup_s": round(time.monotonic() - began, 3)}
        # the browser's Lightning session follows the user's language through a fresh login
        began = time.monotonic()
        await self.browser.set_locale(browser_locale(record.pair))  # Accept-Language of the pass
        timing["context_s"] = round(time.monotonic() - began, 3)
        record.browser_locale = self.browser.locale
        final, title = await self.browser.open_org()
        timing["opens"] = self._take_open_timings()
        try:
            timing["language_check_s"] = await self._check_language(record.pair)
        except SetupError as exc:
            raise ToolError(str(exc)) from None
        text = self.texts.msg("pass_2_started", total=TOTAL_PASSES, lang=record.pair,
                              **self._cleanup_counts(record))
        text += "\n" + self.texts.msg("opened_org", url=final, role=self.info.role, title=title)
        text += "\n" + self.texts.msg("pass_checkpoints", names=", ".join(previous) or "none")
        if self.info.usecase is not None:
            text += "\n\n" + self._usecase_text()
        extra: dict[str, Any] = {"cleanup": self._cleanup_event(record), "timing": timing}
        if getattr(self.browser, "adjust_requests", None):
            extra["adjust_requests"] = list(self.browser.adjust_requests)
        return [_text(text)], extra

    async def _report_finding(self, args, seq):
        reply = self.store.report(args, seq)
        return [_text(reply)], {"finding_event": self.store.events[-1]["event"]}

    async def _finish(self, args, seq):
        self.finished = True
        self.finished_after_limit = self.budget.exhausted is not None
        self.budget.stop()
        self.finished_at = _now()
        self.summary = str(args.get("summary", ""))
        self.finish_lists, wrong = finish_lists(args, self.schema)
        findings = self.store.findings
        severities = ", ".join(f"{sum(1 for f in findings if f['severity'] == s)} {s}"
                               for s in ("high", "medium", "low"))
        text = self.texts.msg("finish_result", status=self.status(), count=len(findings),
                              severities=severities, report=f"{self.info.display_dir}/report.md")
        if self.finish_lists.get("skipped_steps"):
            text += "\n" + self.texts.msg("finish_skipped")
        for name, message in wrong.items():
            text += "\n" + self.texts.msg("finish_list_invalid", name=name, message=message)
        if self.passes is not None:  # before the result is built, so a failed restore reaches the agent
            text += "\n" + await self._restore_language()
        return [_text(text)], {}
