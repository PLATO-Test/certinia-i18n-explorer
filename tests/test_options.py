import pytest

from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.options import DEFAULT_OUTPUT_DIR, DEFAULT_VIEWPORT, OptionsError, parse


def test_base_url_only_uses_defaults():
    opts = parse("https://site.example")
    assert opts.base_url == "https://site.example"
    assert opts.limits == Limits()
    assert opts.output_dir == DEFAULT_OUTPUT_DIR
    assert opts.preset == "default"


def test_the_quick_skill_selects_its_preset():
    assert parse("--preset quick https://site.example --max-tool-calls 5").preset == "quick"
    assert parse("https://site.example --preset=default").preset == "default"


@pytest.mark.parametrize("preset", ["quick", "opus-low", "opus-medium"])
def test_each_preset_skill_selects_its_preset(preset):
    assert parse(f"--preset {preset} https://site.example").preset == preset


def test_all_options_in_both_spellings():
    opts = parse("http://localhost:8000/fr/ --max-tool-calls 50 --max-screenshots=5 "
                 "--max-minutes 2.5 --output-dir 'my runs'")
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
    assert parse(f"--role resource --output-dir {value}").output_dir == expected


def test_options_may_come_before_the_url():
    assert parse("--max-tool-calls 3 https://site.example").limits.max_tool_calls == 3


def test_headed_is_off_by_default():
    assert parse("https://site.example").headed is False


@pytest.mark.parametrize("arguments", [
    "https://site.example --headed",
    "--headed https://site.example",
    "https://site.example --headed --max-tool-calls 5",
    "--max-tool-calls 5 https://site.example --headed",
])
def test_headed_takes_no_value_and_may_appear_anywhere(arguments):
    opts = parse(arguments)
    assert opts.headed is True
    assert opts.base_url == "https://site.example"


def test_viewport_defaults_to_full_hd():
    assert parse("https://site.example").viewport == DEFAULT_VIEWPORT == (1920, 1080)


@pytest.mark.parametrize("value, size", [
    ("1366x768", (1366, 768)),
    ("1366X768", (1366, 768)),
    ("1366×768", (1366, 768)),
    ("320x240", (320, 240)),
    ("3840x2160", (3840, 2160)),
])
def test_viewport_sizes(value, size):
    assert parse(f"https://site.example --viewport {value}").viewport == size
    assert parse(f"--viewport={value} https://site.example").viewport == size


def test_headed_does_not_consume_the_url():
    opts = parse("--headed https://site.example --max-screenshots 2")
    assert (opts.base_url, opts.limits.max_screenshots) == ("https://site.example", 2)


@pytest.mark.parametrize("arguments, message", [
    ("", "base URL is missing"),
    ("   ", "base URL is missing"),
    ("site.example", "must start with http:// or https://"),
    ("ftp://site.example", "must start with http:// or https://"),
    ("https://a.example https://b.example", "expected one base URL"),
    ("https://site.example --max-tool-calls", "needs a value"),
    ("https://site.example --max-tool-calls ten", "expects a whole number"),
    ("https://site.example --max-tool-calls 0", "must be greater than 0"),
    ("https://site.example --max-minutes -1", "must be greater than 0"),
    ("https://site.example --max-minutes nan", "must be greater than 0"),
    ("https://site.example --turns 5", "unknown option --turns"),
    ("https://site.example --max-screenshots 1 --max-screenshots 2", "more than once"),
    ("https://site.example --output-dir ''", "must not be empty"),
    ("https://site.example --headed=yes", "--headed takes no value"),
    ("https://site.example --headed --headed", "--headed is given more than once"),
    ("https://site.example --viewport 1366", "expects WIDTHxHEIGHT"),
    ("https://site.example --viewport 1366x768x2", "expects WIDTHxHEIGHT"),
    ("https://site.example --viewport -1366x768", "expects WIDTHxHEIGHT"),
    ("https://site.example --viewport 319x768", "between 320x240 and 3840x2160"),
    ("https://site.example --viewport 1366x2161", "between 320x240 and 3840x2160"),
    ("https://site.example --viewport", "--viewport needs a value"),
    ("https://site.example 'unclosed", "cannot parse"),
    ("https://site.example --preset fast", "unknown preset 'fast'; presets: default, quick, opus-low, opus-medium"),
    ("--preset quick https://site.example --preset quick", "--preset is given more than once"),
])
def test_invalid_arguments(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


def test_the_preset_option_is_not_offered_to_users():
    with pytest.raises(OptionsError) as error:
        parse("https://site.example --turns 5")
    assert "--preset" not in str(error.value)


def test_the_unknown_option_message_lists_headed():
    with pytest.raises(OptionsError) as error:
        parse("https://site.example --turns 5")
    assert "--headed" in str(error.value)
