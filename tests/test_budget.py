from pathlib import Path

from certinia_i18n_explorer.budget import Budget, Limits


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_docs_state_the_default_limits():
    readme = (Path(__file__).resolve().parents[1] / "docs" / "getting-started.md").read_text(encoding="utf-8")
    for option, value in Limits().as_dict().items():
        assert f"| `--{option.replace('_', '-')}` | {value:g} |" in readme, option


def test_wrap_up_starts_at_90_percent_of_tool_calls():
    budget = Budget(Limits(max_tool_calls=10), clock=FakeClock())
    budget.tool_calls = 8
    assert budget.wrap_up_limit() is None
    budget.tool_calls = 9
    assert budget.wrap_up_limit() == "tool_calls"
    assert budget.check_exhausted() is None


def test_exhausted_at_100_percent_and_sticky():
    budget = Budget(Limits(max_screenshots=2), clock=FakeClock())
    budget.screenshots = 2
    assert budget.check_exhausted() == "screenshots"
    budget.screenshots = 0
    assert budget.check_exhausted() == "screenshots"


def test_time_limit_uses_the_clock():
    clock = FakeClock()
    budget = Budget(Limits(max_minutes=10), clock=clock)
    clock.now = 8.9 * 60
    assert budget.wrap_up_limit() is None
    clock.now = 9 * 60
    assert budget.wrap_up_limit() == "time"
    clock.now = 10 * 60
    assert budget.check_exhausted() == "time"
    assert budget.snapshot()["minutes"] == 10.0


def test_first_limit_reached_wins():
    budget = Budget(Limits(max_tool_calls=5, max_screenshots=1), clock=FakeClock())
    budget.screenshots = 1
    budget.tool_calls = 5
    assert budget.check_exhausted() == "tool_calls"
