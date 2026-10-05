import pytest

from i18n_explorer.budget import Limits
from i18n_explorer.options import DEFAULT_OUTPUT_DIR, OptionsError, parse


def test_base_url_only_uses_defaults():
    opts = parse("https://site.example")
    assert opts.base_url == "https://site.example"
    assert opts.limits == Limits()
    assert opts.output_dir == DEFAULT_OUTPUT_DIR
    assert opts.preset == "default"


def test_the_quick_skill_selects_its_preset():
    assert parse("--preset quick https://site.example --max-tool-calls 5").preset == "quick"
    assert parse("https://site.example --preset=default").preset == "default"


def test_all_options_in_both_spellings():
    opts = parse("http://localhost:8000/fr/ --max-tool-calls 50 --max-screenshots=5 "
                 "--max-minutes 2.5 --output-dir 'my runs'")
    assert opts.limits == Limits(max_tool_calls=50, max_screenshots=5, max_minutes=2.5)
    assert opts.output_dir == "my runs"


def test_options_may_come_before_the_url():
    assert parse("--max-tool-calls 3 https://site.example").limits.max_tool_calls == 3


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
    ("https://site.example 'unclosed", "cannot parse"),
    ("https://site.example --preset fast", "unknown preset 'fast'; presets: default, quick"),
    ("--preset quick https://site.example --preset quick", "--preset is given more than once"),
])
def test_invalid_arguments(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


def test_the_preset_option_is_not_offered_to_users():
    with pytest.raises(OptionsError) as error:
        parse("https://site.example --turns 5")
    assert "--preset" not in str(error.value)
