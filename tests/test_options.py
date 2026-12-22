"""Parsing the /i18n-explore arguments: --usecase/--role, --lang, the budget and browser options, the presets."""

import pytest

from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.options import PRESETS, DEFAULT_OUTPUT_DIR, DEFAULT_VIEWPORT, OptionsError, parse


def test_a_role_only_uses_defaults():
    opts = parse("--role staff")
    assert (opts.role, opts.base_url, opts.lang, opts.usecase) == ("staff", "", None, None)
    assert opts.limits == Limits()
    assert opts.output_dir == DEFAULT_OUTPUT_DIR
    assert opts.preset == "default"
    assert (opts.headed, opts.viewport) == (False, DEFAULT_VIEWPORT) and DEFAULT_VIEWPORT == (1920, 1080)


def test_the_lang_option():
    assert parse("--role staff --lang fr:fr_CA").lang == "fr:fr_CA"
    assert parse("--role staff --lang fr").lang == "fr:fr_CA"  # the default locale of languages.yaml


@pytest.mark.parametrize("preset", sorted(set(PRESETS) - {"default"}))
def test_each_preset_skill_selects_its_preset(preset):
    assert parse(f"--preset {preset} --role staff --max-tool-calls 5").preset == preset
    assert parse(f"--role staff --preset={preset}").preset == preset


def test_all_options_in_both_spellings():
    opts = parse("--role staff --max-tool-calls 50 --max-screenshots=5 --max-minutes 2.5 --output-dir 'my runs'")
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
    assert parse(f"--role staff --output-dir {value}").output_dir == expected


@pytest.mark.parametrize("arguments", [
    "--role staff --headed",
    "--headed --role staff",
    "--role staff --headed --max-tool-calls 5",
    "--max-tool-calls 5 --role staff --headed",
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
    assert parse(f"--role staff --viewport {value}").viewport == size
    assert parse(f"--viewport={value} --role staff").viewport == size


@pytest.mark.parametrize("arguments, message", [
    ("", "--usecase ID or --role ROLE is missing"),
    ("   ", "--usecase ID or --role ROLE is missing"),
    ("--max-tool-calls 5", "--usecase ID or --role ROLE is missing"),
    ("--lang fr:fr_CA", r"--usecase ID or --role ROLE is missing \(--lang needs one of them\)"),
    ("https://site.example", "unexpected argument 'https://site.example': a run opens Salesforce from the run config"),
    ("--role staff https://site.example", "unexpected argument 'https://site.example'"),
    ("--role ''", "--role must not be empty"),
    ("--role staff --start /lightning/page/home", "unknown option --start"),  # a run always starts on home
    ("--role staff --lang xx:xx_XX", "not in languages.yaml"),
    ("--role staff --lang en_US", "baseline"),
    ("--role staff --lang :fr_CA", "expected <language>"),
    ("--role staff --max-tool-calls", "needs a value"),
    ("--role staff --max-tool-calls ten", "expects a whole number"),
    ("--role staff --max-tool-calls 0", "must be greater than 0"),
    ("--role staff --max-minutes -1", "must be greater than 0"),
    ("--role staff --max-minutes nan", "must be greater than 0"),
    ("--role staff --turns 5", "unknown option --turns"),
    ("--role staff --max-screenshots 1 --max-screenshots 2", "more than once"),
    ("--role staff --output-dir ''", "must not be empty"),
    ("--role staff --headed=yes", "--headed takes no value"),
    ("--role staff --headed --headed", "--headed is given more than once"),
    ("--role staff --viewport 1366", "expects WIDTHxHEIGHT"),
    ("--role staff --viewport 1366x768x2", "expects WIDTHxHEIGHT"),
    ("--role staff --viewport -1366x768", "expects WIDTHxHEIGHT"),
    ("--role staff --viewport 319x768", "between 320x240 and 3840x2160"),
    ("--role staff --viewport 1366x2161", "between 320x240 and 3840x2160"),
    ("--role staff --viewport", "--viewport needs a value"),
    ("--role staff 'unclosed", "cannot parse"),
    ("--role staff --preset fast", "unknown preset 'fast'; presets: default, sonnet-high, opus-low, opus-medium"),
    ("--preset sonnet-high --role staff --preset sonnet-high", "--preset is given more than once"),
])
def test_invalid_arguments(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


def test_the_unknown_option_message_lists_the_options_but_not_the_preset():
    with pytest.raises(OptionsError) as error:
        parse("--role staff --turns 5")
    assert "--headed" in str(error.value) and "--usecase" in str(error.value)
    assert "--preset" not in str(error.value)  # set by the preset skills, not offered to users
