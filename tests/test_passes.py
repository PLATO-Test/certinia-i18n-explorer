"""The two passes of a Salesforce run: --lang, the cleanup, next_pass, checkpoint and the restore.

The sf CLI is a mock (a User with a language, a Contact, timecard headers); the browser is a stub.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import Org, SetupError
from certinia_i18n_explorer.findings import load_schema
from certinia_i18n_explorer.options import OptionsError, parse
from certinia_i18n_explorer.passes import PassError, Passes, lang_matches
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.session import RunInfo, Session
from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.texts import load_texts
from test_sf_lang import ROLE, USER_ID, FakeOrg

CONTACT_ID = "003FAKE0000001"


def timecard(record_id, status="Saved"):
    return {"Id": record_id, "pse__Status__c": status}


class PsaOrg(FakeOrg):
    """FakeOrg plus the resource Contact, the week's timecard headers and the delete."""

    def __init__(self, timecards=(), contacts=1, fail_delete=None, **kw):
        super().__init__(**kw)
        self.timecards = list(timecards)
        self.contacts = contacts
        self.fail_delete = fail_delete
        self.deleted = []

    def __call__(self, args):
        if args[:2] == ["data", "query"]:
            soql = args[args.index("--query") + 1]
            if "FROM Contact" in soql:
                assert f"pse__Salesforce_User__c = '{USER_ID}'" in soql
                self.calls.append(args)
                return 0, {"result": {"records": [{"Id": CONTACT_ID}] * self.contacts}}
            if "FROM pse__Timecard_Header__c" in soql:
                assert f"pse__Resource__c = '{CONTACT_ID}'" in soql
                assert "pse__Start_Date__c <= TODAY AND pse__End_Date__c >= TODAY" in soql
                self.calls.append(args)
                return 0, {"result": {"records": list(self.timecards)}}
        if args[:3] == ["data", "delete", "record"]:
            self.calls.append(args)
            assert args[args.index("--sobject") + 1] == "pse__Timecard_Header__c"
            record_id = args[args.index("--record-id") + 1]
            if self.fail_delete == record_id:
                return 1, {"name": "SfError", "message": "ENTITY_IS_LOCKED"}
            self.deleted.append(record_id)
            self.timecards = [t for t in self.timecards if t["Id"] != record_id]
            return 0, {"result": {"id": record_id, "success": True}}
        return super().__call__(args)

    @property
    def writes(self):
        return [c for c in self.calls if c[:2] in (["data", "update"], ["data", "delete"])]


def passes(org, target="fr:fr_CA"):
    return Passes(ROLE, org, "https://example.my.salesforce.com", target)


# --- --lang ---------------------------------------------------------------------------------

def test_the_lang_option():
    assert parse("--role staff --lang fr:fr_CA").lang == "fr:fr_CA"
    assert parse("--role staff --lang fr").lang == "fr:fr_CA"  # the default locale of languages.yaml
    assert parse("--role staff").lang is None


@pytest.mark.parametrize("arguments, message", [
    ("https://site.example --lang fr:fr_CA", "--lang needs --role"),
    ("--role staff --lang xx:xx_XX", "not in languages.yaml"),
    ("--role staff --lang en_US", "baseline"),
    ("--role staff --lang :fr_CA", "expected <language>"),
])
def test_invalid_lang_options(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


@pytest.mark.parametrize("html, ok", [("fr", True), ("fr-CA", True), ("en-US", False), (None, False), ("", False)])
def test_the_browser_language_check(html, ok):
    assert lang_matches(Pair("fr", "fr_CA"), html) is ok


# --- the cleanup ----------------------------------------------------------------------------

def test_the_cleanup_deletes_only_saved_timecards_of_the_week_by_id():
    org = PsaOrg([timecard("a0X000000000001"), timecard("a0X000000000002")])
    assert passes(org).scan() == ["a0X000000000001", "a0X000000000002"]
    assert org.writes == []  # a scan writes nothing
    assert passes(org).clean() == ["a0X000000000001", "a0X000000000002"]
    assert org.deleted == ["a0X000000000001", "a0X000000000002"]


def test_nothing_to_delete():
    org = PsaOrg()
    assert passes(org).clean() == []
    assert org.writes == []


def test_another_status_stops_the_pass_and_deletes_nothing():
    org = PsaOrg([timecard("a0X000000000001"), timecard("a0X000000000002", "Submitted")])
    with pytest.raises(PassError, match=r"a0X000000000002 \(Submitted\).*nothing was deleted"):
        passes(org).clean()
    assert org.deleted == [] and org.writes == []


def test_no_unique_resource_contact_stops_the_cleanup():
    org = PsaOrg([timecard("a0X000000000001")], contacts=2)
    with pytest.raises(PassError, match="expected one resource Contact"):
        passes(org).clean()
    assert org.writes == []


def test_a_failed_delete_names_what_was_deleted_before():
    org = PsaOrg([timecard("a0X000000000001"), timecard("a0X000000000002")], fail_delete="a0X000000000002")
    with pytest.raises(PassError, match=r"ENTITY_IS_LOCKED.*deleted before the failure: a0X000000000001"):
        passes(org).clean()


def test_a_value_that_is_not_a_record_id_is_never_deleted():
    org = PsaOrg()
    with pytest.raises(PassError, match="not a record Id"):
        passes(org)._delete(["a0X0' OR Id != '"])
    assert org.writes == []


# --- the pass state machine ---------------------------------------------------------------------

def test_begin_saves_the_original_cleans_and_sets_en_us():
    org = PsaOrg([timecard("a0X000000000001")], language="de", locale="de_DE")
    p = passes(org)
    record = p.begin()
    assert (record.number, str(record.pair), record.deleted) == (1, "en_US:en_CA", ["a0X000000000001"])
    assert p.original == Pair("de", "de_DE") and org.pair == Pair("en_US", "en_CA")
    # every read of the scan comes before the first write
    first_write = next(i for i, c in enumerate(org.calls) if c[:2] in (["data", "update"], ["data", "delete"]))
    assert not any("FROM pse__Timecard_Header__c" in " ".join(c) for c in org.calls[first_write:])


def test_a_blocked_week_stops_begin_before_any_write():
    org = PsaOrg([timecard("a0X000000000001", "Approved")])
    p = passes(org)
    with pytest.raises(PassError, match="not Saved"):
        p.begin()
    assert org.writes == [] and org.pair == Pair("en_US", "en_CA")
    assert p.restore() and org.writes == []  # nothing to put back


def test_next_pass_switches_to_the_target_once():
    org = PsaOrg()
    p = passes(org)
    p.begin()
    record = p.next_pass()
    assert (record.number, str(record.pair)) == (2, "fr:fr_CA") and org.pair == Pair("fr", "fr_CA")
    with pytest.raises(PassError, match="already called"):
        p.next_pass()
    assert len(p.records) == 2


def test_next_pass_before_begin_is_refused():
    with pytest.raises(PassError, match="not begun"):
        passes(PsaOrg()).next_pass()


def test_a_blocked_week_in_pass_two_keeps_pass_one_and_allows_a_retry():
    org = PsaOrg()
    p = passes(org)
    p.begin()
    org.timecards = [timecard("a0X000000000009", "Submitted")]
    with pytest.raises(PassError, match="not Saved"):
        p.next_pass()
    assert org.pair == Pair("en_US", "en_CA") and len(p.records) == 1
    org.timecards = []
    assert p.next_pass().number == 2


def test_a_target_the_org_does_not_have_is_refused_before_any_write():
    org = PsaOrg(timecards=[timecard("a0X000000000001")])
    with pytest.raises(PassError, match="not an active"):
        passes(org, "fr:xx_XX").begin()
    assert org.writes == []


def test_restore_puts_the_original_back_and_can_be_repeated():
    org = PsaOrg(language="de", locale="de_DE")
    p = passes(org)
    p.begin()
    p.next_pass()
    assert p.restore() == "language restored to de:de_DE"
    assert org.pair == Pair("de", "de_DE") and p.restored is True
    writes = len(org.writes)
    assert p.restore() == "language restored to de:de_DE" and len(org.writes) == writes


def test_a_failed_restore_is_reported_and_retried():
    org = PsaOrg(language="de", locale="de_DE")  # differs from the baseline, so restore writes
    p = passes(org)
    p.begin()
    org.fail_update = lambda values: True
    assert "could not restore" in p.restore() and p.restored is False and "set it back by hand" in p.restore_error
    org.fail_update = None
    assert p.restore().startswith("language restored") and p.restored is True


def test_checkpoint_names_and_references():
    p = passes(PsaOrg())
    p.begin()
    for bad in ("", "a b", "../x", "x" * 61, 5, "-x"):
        with pytest.raises(PassError, match="1-60 characters"):
            p.check_name(bad)
    assert p.reference("a") is None
    p.current.checkpoints[p.check_name("a")] = SimpleNamespace(url="u", text="t")
    with pytest.raises(PassError, match="already exists"):
        p.check_name("a")
    p.next_pass()
    assert p.check_name("a") == "a"  # a name is used once per pass, not once per run
    assert p.reference("a").text == "t" and p.reference("b") is None and p.names(1) == ["a"]


# --- the session: the tools and every way out -----------------------------------------------------

class FakePage:
    url = "https://example.lightning.force.com/lightning/page/home"


class FakeBrowser:
    """The parts of BrowserSession a Salesforce run uses; the page's language follows the user's."""

    def __init__(self, org, shows=None):
        self.sf = org
        self.shows = shows  # the html lang to show whatever the user's language is
        self.org = Org.from_instance_url("https://example.my.salesforce.com")
        self.page = FakePage()
        self.origin = self.org.origin
        self.settle_cap_s = 30
        self.blocked_navigations, self.native_dialogs = [], []
        self.opened = 0
        self.closed = False

    async def start(self):
        pass

    async def close(self):
        self.closed = True

    def info(self):
        return {"name": "chromium", "version": "1", "playwright_version": "1", "mode": "headless",
                "viewport": {"width": 1, "height": 1}}

    async def open_org(self):
        self.opened += 1
        return self.page.url, "Home"

    async def state(self):
        language = self.shows or self.sf.pair.language
        return {"url": self.page.url, "path": "/lightning/page/home", "lang": language, "dialog_open": False,
                "dialogs": [], "forms": 0, "testids": []}

    async def take_toasts(self):
        return []

    def take_settle(self):
        return None

    def redact(self, text):
        return text

    async def read_page(self, cap):
        return f"page text in {(await self.state())['lang']}"

    async def screenshot(self, full_page, path):
        path.write_bytes(b"png")
        return b"png", False


def make_session(tmp_path, org, target="fr:fr_CA", shows=None):
    info = RunInfo(run_id="run", base_url="https://example.my.salesforce.com/lightning/page/home",
                   plugin_version="0", preset="default", model_configured="m", effort_configured="high",
                   run_dir=tmp_path / "run", display_dir="run", role="staff")
    browser = FakeBrowser(org, shows)
    return Session(info=info, texts=load_texts(), limits=Limits(), browser=browser, schema=load_schema(),
                   passes=passes(org, target))


def run(coro):
    return asyncio.run(coro)


def text_of(result):
    return "\n".join(b["text"] for b in result["content"] if b["type"] == "text")


async def two_passes(session):
    await session.start("--role staff --lang fr:fr_CA")
    first = await session.call("checkpoint", {"name": "timecard-empty"})
    second = await session.call("next_pass", {})
    ref = await session.call("checkpoint", {"name": "timecard-empty"})
    none = await session.call("checkpoint", {"name": "only-in-two"})
    return first, second, ref, none


def test_a_run_with_two_passes(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    first, second, ref, none = run(two_passes(session))
    assert "pass 1 of 2 (en_US:en_CA)" in text_of(first) and "reference" not in text_of(first)
    assert "pass 2 of 2" in text_of(second) and "fr:fr_CA" in text_of(second) and "timecard-empty" in text_of(second)
    assert "reference from pass 1" in text_of(ref) and "page text in en_US" in text_of(ref)
    assert "no reference" in text_of(none) and not none.get("is_error")
    again = run(session.call("next_pass", {}))
    assert "already called" in text_of(again)
    assert session.browser.opened == 2  # a fresh frontdoor URL for each pass
    assert (tmp_path / "run" / "screenshots" / "checkpoint-p1-timecard-empty.png").is_file()
    assert (tmp_path / "run" / "checkpoints" / "p2-timecard-empty.txt").is_file()

    # trajectory and outputs say which pass each action belongs to
    events = [json.loads(line) for line in (tmp_path / "run" / "trajectory.jsonl").read_text("utf-8").splitlines()]
    assert [(e["tool"], e["pass"], e["pass_lang"]) for e in events if e["tool"] in ("start_run", "checkpoint", "next_pass")] \
        == [("start_run", 1, "en_US:en_CA"), ("checkpoint", 1, "en_US:en_CA"), ("next_pass", 2, "fr:fr_CA"),
            ("checkpoint", 2, "fr:fr_CA"), ("checkpoint", 2, "fr:fr_CA"), ("next_pass", 2, "fr:fr_CA")]

    finding = {"category": "missing_translation", "severity": "low", "locale": "fr", "fr_url": session.browser.page.url,
               "en_url": None, "element": None, "fr_text": "Save", "en_text": None, "suggested_fix": None,
               "description": "d", "checkpoint": "timecard-empty"}
    assert "recorded" in text_of(run(session.call("report_finding", finding)))
    bad = text_of(run(session.call("report_finding", dict(finding, checkpoint="nope"))))
    assert "not a checkpoint of this pass" in bad and "timecard-empty" in bad
    result = text_of(run(session.call("finish", {"summary": "done"})))
    assert "language restored to de:de_DE" in result and org.pair == Pair("de", "de_DE")
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    f = document["findings"][0]
    assert (f["pass"], f["pass_lang"], f["checkpoint"]) == (2, "fr:fr_CA", "timecard-empty")
    assert document["run"]["language_original"] == "de:de_DE" and document["run"]["language_restored"] is True
    assert [(p["pass"], p["pass_lang"], p["checkpoints"]) for p in document["run"]["passes"]] == [
        (1, "en_US:en_CA", ["timecard-empty"]), (2, "fr:fr_CA", ["timecard-empty", "only-in-two"])]
    report = (tmp_path / "run" / "report.md").read_text("utf-8")
    assert "| Pass 2 | `fr:fr_CA` · 2 checkpoints" in report and "restored" in report
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-empty`" in report


def test_the_tools_are_refused_without_passes(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    session.passes = None
    run(session.start("--role staff"))
    for tool, args in (("checkpoint", {"name": "x"}), ("next_pass", {})):
        result = run(session.call(tool, args))
        assert "no passes" in text_of(result)
    assert org.writes == []


@pytest.mark.parametrize("exit_path", ["finish", "close", "end_passes", "start_error"])
def test_every_exit_restores_the_language(tmp_path, exit_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org, shows="xx" if exit_path == "start_error" else None)
    if exit_path == "start_error":
        with pytest.raises(SetupError, match="not in the pass's language"):
            run(session.start("x"))
        assert org.pair == Pair("en_US", "en_CA")  # switched, so it must be put back
    else:
        run(session.start("x"))
        run(session.call("next_pass", {}))
        assert org.pair == Pair("fr", "fr_CA")
    if exit_path == "finish":
        run(session.call("finish", {"summary": "s"}))
    elif exit_path == "end_passes":
        run(session.end_passes())
    else:
        run(session.close())
    assert org.pair == Pair("de", "de_DE")
    run(session.close())
    assert org.pair == Pair("de", "de_DE") and session.browser.closed


def test_a_language_the_browser_does_not_show_is_reported_by_next_pass(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    session.browser.shows = "en"  # the page stays English after the switch
    result = run(session.call("next_pass", {}))
    assert result.get("is_error") and "not in the pass's language" in text_of(result)
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


def test_a_blocked_week_refuses_next_pass_and_the_run_goes_on(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.timecards = [timecard("a0X000000000009", "Approved")]
    result = run(session.call("next_pass", {}))
    assert "not Saved" in text_of(result) and org.pair == Pair("en_US", "en_CA")
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


def test_a_failed_restore_reaches_the_agent_and_blocks_the_next_run(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.fail_update = lambda values: True
    result = text_of(run(session.call("finish", {"summary": "s"})))
    assert "could not restore" in result and "set it back by hand" in result
    explorer = Explorer()
    explorer.session = session
    run(explorer.close())
    assert explorer.unrestored and "de:de_DE" in explorer.unrestored
    monkeypatch.setattr(server_module, "salesforce", lambda opts: ("https://x.my.salesforce.com/", None, None))
    monkeypatch.setattr(server_module, "passes_for", lambda opts: None)
    refused = run(explorer.start_run("--role staff --lang fr:fr_CA"))
    assert refused.is_error and "could not restore" in refused.content[0].text


def test_a_blocked_start_closes_the_session_and_restores(tmp_path, monkeypatch):
    """A SetupError at the start (here: a blocked week) is an error result, with the language untouched."""
    org = PsaOrg([timecard("a0X000000000001", "Submitted")], language="de", locale="de_DE")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: ("https://example.my.salesforce.com/lightning/page/home",
                                      Org.from_instance_url("https://example.my.salesforce.com"), lambda: ""))
    monkeypatch.setattr(server_module, "passes_for", lambda opts: passes(org, opts.lang))

    async def go():
        explorer = Explorer()

        class Stub(FakeBrowser):
            def __init__(self, *a, **kw):
                super().__init__(org)

        monkeypatch.setattr(server_module, "BrowserSession", Stub)
        return await explorer.start_run("--role staff --lang fr:fr_CA")

    result = run(go())
    assert result.is_error and "not Saved" in result.content[0].text
    assert org.pair == Pair("de", "de_DE") and org.writes == []


def test_a_finding_in_pass_two_does_not_get_pass_one_evidence(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    run(session.start("x"))
    run(session.call("checkpoint", {"name": "home"}))  # a pass 1 screenshot of this very page
    run(session.call("next_pass", {}))
    finding = {"category": "missing_translation", "severity": "low", "locale": "fr", "fr_url": session.browser.page.url,
               "en_url": None, "element": None, "fr_text": "Save", "en_text": None, "suggested_fix": None,
               "description": "d"}
    run(session.call("report_finding", finding))
    assert not any("-p1-" in e for e in session.store.findings[0]["evidence"])
    run(session.call("checkpoint", {"name": "home"}))
    run(session.call("report_finding", dict(finding, fr_text="Cancel")))
    assert "checkpoint-p2-home.png" in " ".join(session.store.findings[1]["evidence"])


def test_an_english_finding_in_pass_two_names_its_pass_one_checkpoint(tmp_path):
    """Run 20261208-105117: in pass 2 the agent saw an English problem at a state it checkpointed only in
    pass 1 (submit-dialog), and report_finding refused the name."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--role staff --lang fr:fr_CA"))
    run(session.call("checkpoint", {"name": "home"}))
    run(session.call("checkpoint", {"name": "submit-dialog"}))
    run(session.call("next_pass", {}))
    run(session.call("checkpoint", {"name": "home"}))
    url = session.browser.page.url
    english = {"category": "plural", "severity": "low", "locale": "en", "fr_url": None, "en_url": url,
               "element": None, "fr_text": None, "en_text": "1 Saved timecards", "suggested_fix": None,
               "description": "d", "checkpoint": "submit-dialog"}
    french = dict(english, locale="fr", fr_url=url, en_url=None, fr_text="1 cartes", en_text=None)
    assert "recorded (finding 1)" in text_of(run(session.call("report_finding", english)))
    assert "recorded (finding 2)" in text_of(run(session.call("report_finding", dict(english, checkpoint="home"))))
    assert "recorded (finding 3)" in text_of(run(session.call("report_finding", dict(english, checkpoint=None))))
    refused = text_of(run(session.call("report_finding", french)))  # a French finding: its own pass only
    assert "'submit-dialog' is not a checkpoint of this pass (checkpoints: home)" in refused, refused
    assert "recorded (finding 4)" in text_of(run(session.call("report_finding", dict(french, checkpoint="home"))))
    run(session.call("finish", {"summary": "done"}))

    findings = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["findings"]
    assert [(f["pass"], f["checkpoint"], f["checkpoint_pass"]) for f in findings] == [
        (2, "submit-dialog", 1), (2, "home", 1), (2, None, None), (2, "home", 2)]
    # the evidence of an English finding is from the English pass: the checkpoint's own screenshot
    assert findings[0]["evidence"][0] == "screenshots/checkpoint-p1-submit-dialog.png"
    assert findings[1]["evidence"][0] == "screenshots/checkpoint-p1-home.png"
    assert all("-p2-" not in e for e in findings[2]["evidence"])
    assert findings[3]["evidence"][0] == "screenshots/checkpoint-p2-home.png"
    report = (tmp_path / "run" / "report.md").read_text("utf-8")
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `submit-dialog` (pass 1)" in report
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `home`\n" in report


def test_in_pass_two_an_english_finding_cannot_name_a_checkpoint_of_pass_two_only(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--role staff --lang fr:fr_CA"))
    run(session.call("next_pass", {}))
    run(session.call("checkpoint", {"name": "only-in-two"}))
    finding = {"category": "plural", "severity": "low", "locale": "en", "fr_url": None,
               "en_url": session.browser.page.url, "element": None, "fr_text": None, "en_text": "x",
               "suggested_fix": None, "description": "d", "checkpoint": "only-in-two"}
    text = text_of(run(session.call("report_finding", finding)))
    assert "is not a checkpoint of pass 1 (a finding with locale en names a checkpoint of the English pass)" \
        " (checkpoints: none)" in text, text


@pytest.mark.parametrize("arguments", [{}, {"agent_type": "certinia-i18n-explorer:explorer",
                                            "agent_transcript_path": "does-not-exist.jsonl"}])
def test_record_agent_restores_the_language_whatever_it_can_read(tmp_path, arguments):
    """The agent stopped without finish: the hook's call is the only signal, even when nothing can be recorded."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    run(session.call("next_pass", {}))
    assert org.pair == Pair("fr", "fr_CA")
    explorer = Explorer()
    explorer.session = session
    run(explorer.record_agent(arguments))
    assert org.pair == Pair("de", "de_DE")
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    assert document["run"]["language_restored"] is True
