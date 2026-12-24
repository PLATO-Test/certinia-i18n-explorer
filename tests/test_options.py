"""Parsing the /i18n-explore arguments: --usecase, --lang, the budget and browser options, the presets."""

import pytest

from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer import options
from certinia_i18n_explorer.options import PRESETS, DEFAULT_OUTPUT_DIR, DEFAULT_VIEWPORT, OptionsError
from certinia_i18n_explorer.usecases import UseCase

USECASE = UseCase(id="UC-01", title="Title", role="staff", body="Do it.")


def parse(arguments):
    return options.parse(arguments, lambda _id: USECASE)


def test_a_use_case_only_uses_defaults():
    opts = parse("--usecase UC-01")
    assert (opts.role, opts.base_url, opts.lang, opts.usecase) == ("staff", "", None, USECASE)
    assert opts.limits == Limits()
    assert opts.output_dir == DEFAULT_OUTPUT_DIR
    assert opts.preset == "default"
    assert (opts.headed, opts.viewport) == (False, DEFAULT_VIEWPORT) and DEFAULT_VIEWPORT == (1920, 1080)


def test_the_lang_option():
    assert parse("--usecase UC-01 --lang fr:fr_CA").lang == "fr:fr_CA"
    assert parse("--usecase UC-01 --lang fr").lang == "fr:fr_CA"  # the default locale of languages.yaml


@pytest.mark.parametrize("preset", sorted(set(PRESETS) - {"default"}))
def test_each_preset_skill_selects_its_preset(preset):
    assert parse(f"--preset {preset} --usecase UC-01 --max-tool-calls 5").preset == preset
    assert parse(f"--usecase UC-01 --preset={preset}").preset == preset


def test_all_options_in_both_spellings():
    opts = parse("--usecase UC-01 --max-tool-calls 50 --max-screenshots=5 --max-minutes 2.5 --output-dir 'my runs'")
    assert opts.limits == Limits(max_tool_calls=50, max_screenshots=5, max_minutes=2.5)
    assert opts.output_dir == "my runs"


@pytest.mark.parametrize("value, expected", [
    (r"C:\Users\me\runs", r"C:\Users\me\runs"),
    (r'"C:\My Runs\fr"', r"C:\My Runs\fr"),
    (r"'C:\My Runs\fr'", r"C:\My Runs\fr"),
    (r"\\server\share\runs", r"\\server\share\runs"),
    ("C:/Users/me/runs", "C:/Users/me/runs"),
    ("runs#1", "runs#1"),
])
def test_a_windows_path_keeps_its_backslashes(value, expected):
    assert parse(f"--usecase UC-01 --output-dir {value}").output_dir == expected


@pytest.mark.parametrize("arguments", [
    "--usecase UC-01 --headed",
    "--headed --usecase UC-01",
    "--usecase UC-01 --headed --max-tool-calls 5",
    "--max-tool-calls 5 --usecase UC-01 --headed",
])
def test_headed_takes_no_value_and_may_appear_anywhere(arguments):
    opts = parse(arguments)
    assert opts.headed is True and opts.role == "staff"


@pytest.mark.parametrize("value, size", [
    ("1366x768", (1366, 768)),
    ("1366X768", (1366, 768)),
    ("1366×768", (1366, 768)),
    ("320x240", (320, 240)),
    ("3840x2160", (3840, 2160)),
])
def test_viewport_sizes(value, size):
    assert parse(f"--usecase UC-01 --viewport {value}").viewport == size
    assert parse(f"--viewport={value} --usecase UC-01").viewport == size


@pytest.mark.parametrize("arguments, message", [
    ("", "--usecase ID is missing"),
    ("   ", "--usecase ID is missing"),
    ("--max-tool-calls 5", "--usecase ID is missing"),
    ("--lang fr:fr_CA", "--usecase ID is missing"),
    ("--usecase", "--usecase needs a value"),
    ("--usecase UC-01 --usecase UC-01", "--usecase is given more than once"),
    ("--charter UC-01", "unknown option --charter"),
    ("--role staff", "unknown option --role"),
    ("--role=staff", "unknown option --role"),
    ("--usecase UC-01 --role staff", "unknown option --role"),
    ("https://site.example", "unexpected argument 'https://site.example': a run opens Salesforce from the run config"),
    ("--usecase UC-01 https://site.example", "unexpected argument 'https://site.example'"),
    ("--usecase UC-01 --start /lightning/page/home", "unknown option --start"),  # a run always starts on home
    ("--usecase UC-01 --lang xx:xx_XX", "not in languages.yaml"),
    ("--usecase UC-01 --lang en_US", "baseline"),
    ("--usecase UC-01 --lang :fr_CA", "expected <language>"),
    ("--usecase UC-01 --max-tool-calls", "needs a value"),
    ("--usecase UC-01 --max-tool-calls ten", "expects a whole number"),
    ("--usecase UC-01 --max-tool-calls 0", "must be greater than 0"),
    ("--usecase UC-01 --max-minutes -1", "must be greater than 0"),
    ("--usecase UC-01 --max-minutes nan", "must be greater than 0"),
    ("--usecase UC-01 --turns 5", "unknown option --turns"),
    ("--usecase UC-01 --max-screenshots 1 --max-screenshots 2", "more than once"),
    ("--usecase UC-01 --output-dir ''", "must not be empty"),
    ("--usecase UC-01 --headed=yes", "--headed takes no value"),
    ("--usecase UC-01 --headed --headed", "--headed is given more than once"),
    ("--usecase UC-01 --viewport 1366", "expects WIDTHxHEIGHT"),
    ("--usecase UC-01 --viewport 1366x768x2", "expects WIDTHxHEIGHT"),
    ("--usecase UC-01 --viewport -1366x768", "expects WIDTHxHEIGHT"),
    ("--usecase UC-01 --viewport 319x768", "between 320x240 and 3840x2160"),
    ("--usecase UC-01 --viewport 1366x2161", "between 320x240 and 3840x2160"),
    ("--usecase UC-01 --viewport", "--viewport needs a value"),
    ("--usecase UC-01 'unclosed", "cannot parse"),
    ("--usecase UC-01 --preset fast", "unknown preset 'fast'; presets: default, sonnet-high, opus-low, opus-medium"),
    ("--preset sonnet-high --usecase UC-01 --preset sonnet-high", "--preset is given more than once"),
])
def test_invalid_arguments(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


def test_the_unknown_option_message_lists_the_options_but_not_the_preset():
    with pytest.raises(OptionsError) as error:
        parse("--usecase UC-01 --turns 5")
    assert "--headed" in str(error.value) and "--usecase" in str(error.value)
    # set by the preset skills, not offered to users
    assert "--role" not in str(error.value) and "--preset" not in str(error.value)
